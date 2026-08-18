// Typed API client for the AI Marketing OS backend.
// Reads the JWT from localStorage and attaches it; surfaces the backend's
// structured { error: { code, message } } envelope as thrown ApiError.

// Default to a RELATIVE base ("/api/v1") so the app always calls its own origin,
// which the Next.js proxy forwards to the backend. This is correct in dev, in the
// production single-origin build, and behind the public tunnel — and it can never
// try to reach an absolute "localhost:8000" from someone else's browser. A real
// NEXT_PUBLIC_API_URL still overrides it when explicitly set.
const RAW_BASE = process.env.NEXT_PUBLIC_API_URL || "/api/v1";
// Guard against a broken build-time value. On Windows, running `next build` under
// Git Bash (MSYS2) rewrites a leading "/api/v1" into a filesystem path like
// "C:/Program Files/Git/api/v1" — which would make EVERY fetch throw a network
// error. Accept only a same-origin relative base or a real http(s):// URL;
// anything else (a mangled path) falls back to the correct relative default.
const BASE =
  RAW_BASE.startsWith("/") || /^https?:\/\//i.test(RAW_BASE) ? RAW_BASE : "/api/v1";
// Origin of the backend (strip the /api/v1 suffix) — used to resolve /media URLs.
export const API_ORIGIN = BASE.replace(/\/api\/v\d+\/?$/, "");
export const mediaUrl = (path: string) => (path.startsWith("http") ? path : `${API_ORIGIN}${path}`);

export class ApiError extends Error {
  code: string;
  status: number;
  constructor(message: string, code = "error", status = 0) {
    super(message);
    this.code = code;
    this.status = status;
  }
}

const TOKEN_KEY = "aimos_access";
const REFRESH_KEY = "aimos_refresh";

export const tokenStore = {
  get: () => (typeof window === "undefined" ? null : localStorage.getItem(TOKEN_KEY)),
  getRefresh: () => (typeof window === "undefined" ? null : localStorage.getItem(REFRESH_KEY)),
  set: (access: string, refresh: string) => {
    localStorage.setItem(TOKEN_KEY, access);
    localStorage.setItem(REFRESH_KEY, refresh);
  },
  clear: () => {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(REFRESH_KEY);
  },
};

// Access tokens expire after 60 min. When one expires the backend replies 401;
// we transparently exchange the stored refresh token for a fresh pair (once) and
// retry the original request, so the app doesn't silently break after an hour.
let refreshInFlight: Promise<boolean> | null = null;

async function refreshTokens(): Promise<boolean> {
  const refresh_token = tokenStore.getRefresh();
  if (!refresh_token) return false;
  // De-dupe concurrent 401s so we only hit /auth/refresh once.
  if (!refreshInFlight) {
    refreshInFlight = (async () => {
      try {
        const res = await fetch(`${BASE}/auth/refresh`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ refresh_token }),
        });
        if (!res.ok) return false;
        const pair = await res.json();
        if (!pair?.access_token || !pair?.refresh_token) return false;
        tokenStore.set(pair.access_token, pair.refresh_token);
        return true;
      } catch {
        return false;
      } finally {
        refreshInFlight = null;
      }
    })();
  }
  return refreshInFlight;
}

async function request<T>(path: string, options: RequestInit = {}, _retried = false): Promise<T> {
  const headers = new Headers(options.headers);
  if (!(options.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const token = tokenStore.get();
  if (token) headers.set("Authorization", `Bearer ${token}`);

  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, { ...options, headers });
  } catch {
    throw new ApiError("تعذّر الوصول للسيرفر. حدّث الصفحة (Ctrl+Shift+R) وحاول تاني.", "network");
  }

  // Expired/invalid access token — try to refresh once, then replay the request.
  if (res.status === 401 && !_retried && path !== "/auth/refresh" && tokenStore.getRefresh()) {
    if (await refreshTokens()) return request<T>(path, options, true);
    tokenStore.clear();
    if (typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
      window.location.href = "/login";
    }
  }

  if (res.status === 204) return undefined as T;

  const text = await res.text();
  const data = text ? JSON.parse(text) : null;

  if (!res.ok) {
    const msg = data?.error?.message || data?.detail || `Request failed (${res.status})`;
    const code = data?.error?.code || "error";
    throw new ApiError(typeof msg === "string" ? msg : JSON.stringify(msg), code, res.status);
  }
  return data as T;
}

// ---------- Types ----------
export interface AuthResult {
  user: { id: string; email: string; full_name: string };
  workspace_id: string;
  tokens: { access_token: string; refresh_token: string; token_type: string };
}

export interface Project {
  id: string;
  name: string;
  website_url: string | null;
  description: string;
  industry: string | null;
  country: string | null;
  target_audience: string | null;
  competitors: string[];
}

export interface CrawlRun {
  id: string;
  project_id: string;
  root_url: string;
  status: "pending" | "running" | "completed" | "failed";
  error: string | null;
  max_pages: number;
  pages_crawled: number;
  overall_score: number | null;
  report?: AnalysisReport | null;
}

export interface AnalysisIssue {
  severity: string;
  category: string;
  title: string;
  detail: string;
  count: number;
}

export interface AnalysisReport {
  root_url: string;
  pages_crawled: number;
  overall_score: number;
  grade: string;
  scores: Record<string, number>;
  stats: Record<string, number | string>;
  issues: AnalysisIssue[];
  pages: Record<string, unknown>[];
  broken_links: { url: string; status: number; found_on: string }[];
}

export interface KeywordCluster {
  id: string;
  topic: string;
  intent: string;
  keywords: string[];
  suggested_title: string | null;
  priority: number;
}

export interface ProviderHealth {
  default: string;
  fallback: string | null;
  providers: { name: string; available: boolean }[];
}

export interface ContentResult {
  content: string;
  provider: string;
  model: string;
  total_tokens: number | null;
}

export interface VideoOutput {
  format: string;
  url: string;
  path: string;
}

export interface VideoJob {
  id: string;
  project_id: string;
  status: "pending" | "running" | "completed" | "failed" | "awaiting_plan_approval" | "planned";
  progress: number;
  stage: string | null;
  error: string | null;
  recipe: Record<string, unknown>;
  voiceover_text: string | null;
  outputs: VideoOutput[] | null;
  audio_url: string | null;
  captions: CaptionLine[] | null;
}

export interface CaptionLine {
  text: string;
  start: number;
  end: number;
}

export interface SfxItem {
  id: string;
  name: string;
  url: string;
  duration: number;
  builtin: boolean;
}

export interface SfxCue {
  file: string;
  start: number;
  volume: number;
}

export interface OverlayItem {
  id: string;
  name: string;
  url: string;
  builtin: boolean;
}

/** One animated image/sticker on the timeline. x/y/width are fractions of the
 *  frame (0..1) so a placement survives any output size. */
export interface OverlayCue {
  file: string;
  start: number;
  end: number;
  x: number;
  y: number;
  width: number;
  scale: number;
  anim: string;
  opacity: number;
  rotate: number;
}

/** One overlay the AI Director suggests — an OverlayCue enriched with the sticker's
 *  display name/url + a short reason, ready to drop onto the timeline. */
export interface AutodirectOverlay extends OverlayCue {
  name: string;
  url: string;
  reason?: string;
}

export const OVERLAY_ANIMATIONS = [
  { value: "pop", label: "بوب (تكبير)" },
  { value: "fade", label: "ظهور تدريجي" },
  { value: "slide-up", label: "طلوع من تحت" },
  { value: "slide-down", label: "نزول من فوق" },
  { value: "slide-left", label: "دخول من اليمين" },
  { value: "slide-right", label: "دخول من الشمال" },
  { value: "bounce", label: "نطّة" },
  { value: "shake", label: "اهتزاز" },
  { value: "none", label: "بدون حركة" },
] as const;

// ── Editable montage TIMELINE — the single source of truth the engine fills and the
//    human editor tweaks. POST render-timeline renders it losslessly. ──
export type TrackKind = "video" | "caption" | "graphic" | "sfx" | "music" | "broll";
export type GraphicType =
  | "keyword" | "sticker" | "lower_third" | "callout" | "arrow" | "circle" | "chip";

export interface TimelineFx {
  progress_bar?: boolean;
  progress_color?: string;
  glitch_beats?: number[];
  shake_beats?: number[];
  blur_cuts?: number[];
}
export interface TimelineBase {
  source_video?: string;
  duration?: number;
  punch_in?: number;
  grade?: boolean;
  effects?: string[];
  reframe?: boolean;
  orientation?: string;
  quality?: string;
  caption_style?: string;
  fx?: TimelineFx;
}
/** One slice of the ORIGINAL source file mapped onto a slice of the OUTPUT (cut)
 *  timeline — the video track's cut list. `out_start`/`out_end` are always recomputed
 *  from clip order server-side; `reason` is the AI Director's one-line "why this bit
 *  stayed in" note, shown as the clip's label. */
export interface VideoClip {
  src: string;
  src_start: number;
  src_end: number;
  out_start: number;
  out_end: number;
  reason?: string;
}
export interface CaptionClip { start: number; end: number; text: string }
export interface GraphicClip {
  gtype: GraphicType;
  start: number; end: number;
  x: number; y: number; width: number; scale: number;
  anim: string; opacity: number; rotate: number;
  text?: string; palette?: string; accent?: string; subtitle?: string;
  tail?: string; direction?: string; file?: string; path?: string;
}
export interface SfxClip { start: number; volume: number; file?: string; path?: string }
export interface MusicClip { mood: string; gain_db: number; enabled: boolean; path?: string }
export interface BrollClip { start: number; end: number; path: string }
export type TimelineClip = VideoClip | CaptionClip | GraphicClip | SfxClip | MusicClip | BrollClip;
export interface TimelineTrack { kind: TrackKind; clips: TimelineClip[] }
export interface Timeline {
  version: number;
  duration: number;
  base: TimelineBase;
  tracks: TimelineTrack[];
}

export interface VideoRecipe {
  script: string;
  clean_script: boolean;
  voice_id: string;
  language: string;
  captions: { enabled: boolean; words_per_phrase: number; style: string };
  formats: string[];
  fps: number;
}

// ---------- Video sources — understand once, plan a full montage + several reels ----------
/** One uploaded source video, understood ONCE. `status` only ever moves
 * pending → running → ready | failed; while `running`, `stage` is the free-text
 * Egyptian-Arabic step the pipeline is on (too granular/technical to show verbatim —
 * the UI maps `progress` onto a friendlier 4-phase ladder instead). */
export interface VideoSource {
  id: string;
  project_id: string;
  status: "pending" | "running" | "ready" | "failed";
  stage: string | null;
  progress: number;
  error: string | null;
  duration: number;
  goal: string;
  layers_ok: Record<string, boolean>;
}

/** One planned (or already-rendered) output for a source — the full montage or one
 * reel. Fresh off the plan its `status` is `"planned"` and `recipe.timeline` is the
 * render-free-previewable cut; `POST /jobs/{id}/render` flips it onto the normal
 * VideoJob lifecycle (pending → running → completed/failed). */
export interface SourceOutput extends VideoJob {
  kind: "full" | "reel" | "manual";
  title: string | null;
  hook_text: string | null;
  plan_reason: string | null;
}

// Backend stores `timeline.base.source_video` (and each video-track clip's `src`) as a
// RAW on-disk path — e.g. "storage/uploads/xxx.mp4", or "storage\\uploads\\xxx.mp4" on
// Windows — never a URL, unlike rendered job outputs which the server already converts
// via its own `_media_url()`. The static /media mount serves everything under the
// server's storage_dir at that prefix, so mirror that conversion here: normalize
// slashes, drop everything up to and including the "storage/" segment (the default —
// and in this codebase, the only — storage_dir name), and rebuild the /media/... URL.
export function sourceVideoUrl(rawPath: string): string {
  const norm = (rawPath || "").replace(/\\/g, "/");
  const marker = "storage/";
  const i = norm.indexOf(marker);
  const rel = i >= 0 ? norm.slice(i + marker.length) : norm.replace(/^\/+/, "");
  return mediaUrl(`/media/${rel}`);
}

export interface SocialPost {
  id: string;
  platform: string;
  topic: string | null;
  hook: string | null;
  caption: string;
  hashtags: string[];
  cta: string | null;
  image_prompt: string | null;
  status: string;
}

// ---------- Continuous SEO/GEO engine (autopilot) ----------
export interface SeoEngineConfig {
  id: string;
  project_id: string;
  enabled: boolean;
  interval_hours: number;
  target_url: string | null;
  max_pages: number;
  keywords: string[];
  geo_queries: string[];
  auto_content: boolean;
  status: string;
  last_run_at: string | null;
  next_run_at: string | null;
  last_run_id: string | null;
}

export interface KeywordRank {
  keyword: string;
  score: number;
  page: string | null;
  signals?: Record<string, unknown>;
  reason: string;
}

export interface ContentTask {
  url: string;
  issue: string;
  action: string;
  new_title?: string;
  new_meta?: string;
  additions?: string[];
  priority?: number;
}

export interface GeoResultItem {
  query: string;
  mentioned: boolean;
  competitors: string[];
  answer_excerpt: string;
  answered: boolean;
}

export interface SeoEngineReport {
  target: string;
  audit: {
    overall_score: number | null;
    grade: string | null;
    scores: Record<string, number>;
    stats: Record<string, number | string>;
    issues: AnalysisIssue[];
    pages_crawled: number | null;
    broken_links: { url: string; status: number; found_on: string }[];
  };
  keyword_ranks: KeywordRank[];
  content_tasks: ContentTask[];
  link_suggestions: Record<string, unknown>;
  geo: {
    geo_score: number | null;
    mentioned: number;
    total: number;
    results: GeoResultItem[];
    competitor_hits: Record<string, number>;
    engine: string;
  };
  deltas: {
    first_run: boolean;
    overall_delta?: number | null;
    geo_delta?: number | null;
    keyword_deltas?: { keyword: string; delta: number }[];
  };
}

export interface SeoEngineRun {
  id: string;
  project_id: string;
  trigger: string;
  status: "pending" | "running" | "completed" | "failed";
  progress: number;
  stage: string | null;
  error: string | null;
  overall_score: number | null;
  geo_score: number | null;
  report?: SeoEngineReport | null;
  created_at: string;
}

export interface SeoEngineRunSummary {
  id: string;
  trigger: string;
  status: "pending" | "running" | "completed" | "failed";
  progress: number;
  stage: string | null;
  overall_score: number | null;
  geo_score: number | null;
  created_at: string;
}

export interface SeoEngineTrends {
  points: { at: string; overall_score: number | null; geo_score: number | null }[];
  keyword_series: Record<string, { at: string; score: number }[]>;
  latest: SeoEngineRun | null;
}

export interface CompetitorResult {
  provider: string | null;
  fetched: {
    competitor: string;
    reachable?: boolean;
    title?: string | null;
    meta_description?: string | null;
    word_count?: number;
    schema_types?: string[];
    error?: unknown;
  }[];
  analysis: {
    competitors?: { name: string; positioning: string; content_focus: string; strength: string }[];
    opportunities?: string[];
    recommended_actions?: { action: string; why: string; priority: number }[];
    summary?: string;
  };
}

// ---------- Endpoints ----------
export const api = {
  // auth
  register: (body: { email: string; password: string; full_name?: string }) =>
    request<AuthResult>("/auth/register", { method: "POST", body: JSON.stringify(body) }),
  login: (body: { email: string; password: string }) =>
    request<AuthResult>("/auth/login", { method: "POST", body: JSON.stringify(body) }),
  me: () => request<{ id: string; email: string; full_name: string }>("/auth/me"),

  // system
  providersHealth: () => request<ProviderHealth>("/providers/health"),

  // projects
  listProjects: () => request<Project[]>("/projects"),
  getProject: (id: string) => request<Project>(`/projects/${id}`),
  createProject: (body: Partial<Project>) =>
    request<Project>("/projects", { method: "POST", body: JSON.stringify(body) }),
  deleteProject: (id: string) => request<void>(`/projects/${id}`, { method: "DELETE" }),

  // website analyzer
  startAnalysis: (projectId: string, body: { url?: string; max_pages?: number }) =>
    request<CrawlRun>(`/projects/${projectId}/analyze`, { method: "POST", body: JSON.stringify(body) }),
  listAnalyses: (projectId: string) => request<CrawlRun[]>(`/projects/${projectId}/analyze`),
  getAnalysis: (projectId: string, crawlId: string) =>
    request<CrawlRun>(`/projects/${projectId}/analyze/${crawlId}`),
  exportUrl: (projectId: string, crawlId: string, format: string) =>
    `${BASE}/projects/${projectId}/analyze/${crawlId}/export?format=${format}`,

  // seo
  researchKeywords: (projectId: string, body: { seeds?: string[]; count?: number }) =>
    request<KeywordCluster[]>(`/projects/${projectId}/seo/keywords`, { method: "POST", body: JSON.stringify(body) }),
  listKeywords: (projectId: string) => request<KeywordCluster[]>(`/projects/${projectId}/seo/keywords`),

  // content
  generateContent: (
    projectId: string,
    body: { content_type: string; topic: string; tone: string; language?: string; extra_instructions?: string },
  ) => request<ContentResult>(`/projects/${projectId}/content`, { method: "POST", body: JSON.stringify(body) }),

  // video
  createVideoJob: (projectId: string, recipe: VideoRecipe) =>
    request<VideoJob>(`/projects/${projectId}/video/jobs`, { method: "POST", body: JSON.stringify(recipe) }),
  // Upload a real clip (e.g. a teacher's video) → auto captions + effects burned on.
  uploadVideoForCaptions: (projectId: string, form: FormData) =>
    request<VideoJob>(`/projects/${projectId}/video/upload`, { method: "POST", body: form }),
  listVideoJobs: (projectId: string) => request<VideoJob[]>(`/projects/${projectId}/video/jobs`),
  getVideoJob: (projectId: string, jobId: string) =>
    request<VideoJob>(`/projects/${projectId}/video/jobs/${jobId}`),
  recaptionVideo: (
    projectId: string,
    jobId: string,
    captions: CaptionLine[],
    sfx: SfxCue[] = [],
    overlays: OverlayCue[] = [],
    effects?: string[],
  ) =>
    request<VideoJob>(`/projects/${projectId}/video/jobs/${jobId}/recaption`, {
      method: "POST",
      body: JSON.stringify({ captions, sfx, overlays, ...(effects ? { effects } : {}) }),
    }),
  listSfx: (projectId: string) => request<{ sfx: SfxItem[] }>(`/projects/${projectId}/video/sfx`),
  uploadSfx: (projectId: string, form: FormData) =>
    request<SfxItem>(`/projects/${projectId}/video/sfx`, { method: "POST", body: form }),
  listOverlays: (projectId: string) =>
    request<{ overlays: OverlayItem[] }>(`/projects/${projectId}/video/overlays`),
  uploadOverlay: (projectId: string, form: FormData) =>
    request<OverlayItem>(`/projects/${projectId}/video/overlays`, { method: "POST", body: form }),
  // AI Director: the LLM reads the transcript and suggests sticker overlays (+ smart
  // zoom) placed on the timeline for the user to tweak, then re-render.
  autodirect: (projectId: string, jobId: string) =>
    request<{ overlays: AutodirectOverlay[]; effects: string[] }>(
      `/projects/${projectId}/video/jobs/${jobId}/autodirect`,
      { method: "POST" },
    ),
  // Render the human editor's EDITED timeline (single source of truth) into the final
  // video — keeps framing/grade/music/b-roll/FX, only the user's changes differ.
  renderTimeline: (projectId: string, jobId: string, timeline: Timeline) =>
    request<VideoJob>(`/projects/${projectId}/video/jobs/${jobId}/render-timeline`, {
      method: "POST",
      body: JSON.stringify({ timeline }),
    }),
  // AI Director: approve (→ render the creative cut) or regenerate (→ fresh plan) the
  // Director's proposed plan while a job is `awaiting_plan_approval`.
  approvePlan: (
    projectId: string,
    jobId: string,
    body: { length_hint?: number | null; regenerate?: boolean } = {},
  ) =>
    request<VideoJob>(`/projects/${projectId}/video/jobs/${jobId}/approve-plan`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  // video sources: upload once → understand once → plan a full montage + several
  // reels, all render-free until the user picks which ones to actually render.
  createSource: (projectId: string, form: FormData) =>
    request<VideoSource>(`/projects/${projectId}/video/sources`, { method: "POST", body: form }),
  getSource: (projectId: string, sourceId: string) =>
    request<VideoSource>(`/projects/${projectId}/video/sources/${sourceId}`),
  listOutputs: (projectId: string, sourceId: string) =>
    request<SourceOutput[]>(`/projects/${projectId}/video/sources/${sourceId}/outputs`),
  renderOutput: (projectId: string, jobId: string) =>
    request<VideoJob>(`/projects/${projectId}/video/jobs/${jobId}/render`, { method: "POST" }),

  // continuous SEO/GEO engine (autopilot)
  getSeoEngineConfig: (projectId: string) =>
    request<SeoEngineConfig>(`/projects/${projectId}/seo-engine/config`),
  updateSeoEngineConfig: (projectId: string, body: Partial<SeoEngineConfig>) =>
    request<SeoEngineConfig>(`/projects/${projectId}/seo-engine/config`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  runSeoEngine: (projectId: string) =>
    request<SeoEngineRun>(`/projects/${projectId}/seo-engine/run`, { method: "POST" }),
  listSeoEngineRuns: (projectId: string) =>
    request<SeoEngineRunSummary[]>(`/projects/${projectId}/seo-engine/runs`),
  getSeoEngineRun: (projectId: string, runId: string) =>
    request<SeoEngineRun>(`/projects/${projectId}/seo-engine/runs/${runId}`),
  seoEngineTrends: (projectId: string) =>
    request<SeoEngineTrends>(`/projects/${projectId}/seo-engine/trends`),

  // social
  generateSocial: (
    projectId: string,
    body: { platform: string; topic: string; tone: string; count?: number; language?: string },
  ) => request<SocialPost[]>(`/projects/${projectId}/social/generate`, { method: "POST", body: JSON.stringify(body) }),
  listSocialPosts: (projectId: string) => request<SocialPost[]>(`/projects/${projectId}/social/posts`),

  // competitors
  analyzeCompetitors: (projectId: string, body: { fetch_sites?: boolean; competitors?: string[] }) =>
    request<CompetitorResult>(`/projects/${projectId}/competitors/analyze`, { method: "POST", body: JSON.stringify(body) }),
};

export const PLATFORMS = [
  { value: "instagram", label: "Instagram" },
  { value: "tiktok", label: "TikTok" },
  { value: "facebook", label: "Facebook" },
  { value: "linkedin", label: "LinkedIn" },
  { value: "x", label: "X (Twitter)" },
  { value: "threads", label: "Threads" },
];

export const CONTENT_TYPES = [
  { value: "article", label: "Blog Article" },
  { value: "landing_page", label: "Landing Page" },
  { value: "product_description", label: "Product Description" },
  { value: "faq", label: "FAQ" },
  { value: "newsletter", label: "Newsletter" },
  { value: "email", label: "Marketing Email" },
  { value: "ad_copy", label: "Ad Copy" },
  { value: "social_post", label: "Social Post" },
];

export const TONES = [
  { value: "professional", label: "Professional" },
  { value: "casual", label: "Casual" },
  { value: "friendly", label: "Friendly" },
  { value: "bold", label: "Bold" },
  { value: "luxury", label: "Luxury" },
  { value: "egyptian_arabic", label: "Egyptian Arabic 🇪🇬" },
];

export const VOICES = [
  { value: "ar-EG-ShakirNeural", label: "شاكر — Egyptian (m)" },
  { value: "ar-EG-SalmaNeural", label: "سلمى — Egyptian (f)" },
  { value: "ar-SA-HamedNeural", label: "حامد — Saudi (m)" },
  { value: "ar-SA-ZariyahNeural", label: "زارية — Saudi (f)" },
  { value: "en-US-GuyNeural", label: "Guy — US English (m)" },
  { value: "en-US-JennyNeural", label: "Jenny — US English (f)" },
];

export const VIDEO_FORMATS = [
  { value: "9:16", label: "9:16 · Reels/TikTok/Shorts" },
  { value: "1:1", label: "1:1 · Square feed" },
  { value: "16:9", label: "16:9 · YouTube" },
  { value: "4:5", label: "4:5 · Portrait feed" },
];

export const CAPTION_STYLES = [
  { value: "modern_dark", label: "Modern Dark" },
  { value: "bold_yellow", label: "Bold Yellow" },
  { value: "clean_white", label: "Clean White" },
];

// Effects applied when captioning an uploaded video.
export const VIDEO_EFFECTS = [
  { value: "smart", label: "Smart zoom (punch on emphasis)" },
  { value: "zoom", label: "Slow zoom (Ken Burns)" },
];
