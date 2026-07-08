// Typed API client for the AI Marketing OS backend.
// Reads the JWT from localStorage and attaches it; surfaces the backend's
// structured { error: { code, message } } envelope as thrown ApiError.

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000/api/v1";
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
    throw new ApiError("Can't reach the server. Is the backend running on :8000?", "network");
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
  status: "pending" | "running" | "completed" | "failed";
  progress: number;
  stage: string | null;
  error: string | null;
  recipe: Record<string, unknown>;
  voiceover_text: string | null;
  outputs: VideoOutput[] | null;
  audio_url: string | null;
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
  { value: "zoom", label: "Slow zoom (Ken Burns)" },
];
