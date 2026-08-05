"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Check, Clapperboard, Sparkles, Upload, Wand2 } from "lucide-react";
import {
  api, ApiError, CAPTION_STYLES, VIDEO_EFFECTS, VIDEO_FORMATS, VOICES, mediaUrl,
  type CaptionLine, type Project, type VideoJob, type Timeline,
} from "@/lib/api";
import { SfxTimeline, type SfxPlaced } from "@/components/sfx-timeline";
import { OverlayEditor, type OverlayPlaced } from "@/components/overlay-editor";
import { TimelineLayers } from "@/components/timeline-layers";
import { TimelineEditor } from "@/components/timeline-editor";
import { DirectorPlan } from "@/components/director-plan";

const EMOJIS = ["🔥", "😂", "💡", "✅", "👏", "❤️", "🎯", "⚡", "🙌", "😮", "💪", "👀"];
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Label, Select, Textarea } from "@/components/ui/input";
import { Badge, EmptyState, Spinner } from "@/components/ui/misc";
import { cn } from "@/lib/utils";

type Mode = "script" | "upload";

export function VideoTab({ project }: { project: Project }) {
  const [mode, setMode] = useState<Mode>("script");
  // shared
  const [style, setStyle] = useState("modern_dark");
  const [job, setJob] = useState<VideoJob | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // generate-from-script
  const [script, setScript] = useState("");
  const [voice, setVoice] = useState("ar-EG-ShakirNeural");
  const [formats, setFormats] = useState<string[]>(["9:16"]);
  // caption-my-video
  const [file, setFile] = useState<File | null>(null);
  const [effects, setEffects] = useState<string[]>([]);
  const [reframe, setReframe] = useState(false);
  const [trimSilence, setTrimSilence] = useState(false);
  // Auto-Montage = one-click "make it pro like the reference reel": the backend
  // auto-applies silence-cut + punch-in zoom + bold captions + keyword pops + SFX +
  // a music bed. `music` is a bed toggle that also works on its own.
  const [autoMontage, setAutoMontage] = useState(true);
  const [music, setMusic] = useState(true);
  // AI Director: plan a full creative cut from a one-line goal (auto-montage only).
  const [director, setDirector] = useState(false);
  const [goal, setGoal] = useState("");
  const [orientation, setOrientation] = useState<"auto" | "none" | "cw" | "ccw" | "180">("auto");
  const [quality, setQuality] = useState<"high" | "fast">("high");
  const [lang, setLang] = useState("ar");
  // Local object-URL preview of the picked file (so the user can fix orientation
  // and SEE it upright before committing to a render); revoked on change/unmount.
  const previewUrl = useMemo(() => (file ? URL.createObjectURL(file) : null), [file]);
  useEffect(() => () => { if (previewUrl) URL.revokeObjectURL(previewUrl); }, [previewUrl]);

  // Cache-buster set once per mount → a hard refresh always fetches a fresh video,
  // never a stale (pre-fix) copy the browser cached under the same URL.
  const [cacheBust] = useState(() => Date.now());
  // Caption editor (for uploaded-video jobs): editable lines + emoji + re-render.
  const [editCaps, setEditCaps] = useState<CaptionLine[] | null>(null);
  const [focusLine, setFocusLine] = useState(0);
  const [recapBusy, setRecapBusy] = useState(false);
  const [aiBusy, setAiBusy] = useState(false);
  // Effect-set the AI Director wants applied on re-render (e.g. its smart_zoom).
  // null = keep whatever was chosen at upload.
  const [directorEffects, setDirectorEffects] = useState<string[] | null>(null);
  const resultVideoRef = useRef<HTMLVideoElement | null>(null);
  const [videoDuration, setVideoDuration] = useState(0);
  // Single source of truth for the timeline layers, shared by the unified
  // TimelineLayers view and the SFX / sticker detail panels below.
  const [sfxItems, setSfxItems] = useState<SfxPlaced[]>([]);
  const [overlayItems, setOverlayItems] = useState<OverlayPlaced[]>([]);
  const [overlaySelected, setOverlaySelected] = useState<number | null>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const stop = () => {
    if (pollRef.current) clearInterval(pollRef.current);
    pollRef.current = null;
  };

  useEffect(() => {
    api.listVideoJobs(project.id).then((jobs) => jobs[0] && setJob(jobs[0]));
    return stop;
  }, [project.id]);

  const poll = useCallback(
    (jobId: string) => {
      stop();
      pollRef.current = setInterval(async () => {
        try {
          const updated = await api.getVideoJob(project.id, jobId);
          setJob(updated);
          if (
            updated.status === "completed" ||
            updated.status === "failed" ||
            updated.status === "awaiting_plan_approval"
          ) {
            stop();
            setBusy(false);
          }
        } catch {
          stop();
          setBusy(false);
        }
      }, 2000);
    },
    [project.id],
  );

  function toggleFormat(f: string) {
    setFormats((cur) => (cur.includes(f) ? cur.filter((x) => x !== f) : [...cur, f]));
  }
  function toggleEffect(e: string) {
    setEffects((cur) => (cur.includes(e) ? cur.filter((x) => x !== e) : [...cur, e]));
  }

  async function submitScript(e: React.FormEvent) {
    e.preventDefault();
    if (!script.trim() || formats.length === 0) return;
    setError(null);
    setBusy(true);
    try {
      const created = await api.createVideoJob(project.id, {
        script,
        clean_script: true,
        voice_id: voice,
        language: voice.startsWith("en") ? "en" : "ar",
        captions: { enabled: true, words_per_phrase: 3, style },
        formats,
        fps: 20,
      });
      setJob(created);
      poll(created.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to submit render");
      setBusy(false);
    }
  }

  async function submitUpload(e: React.FormEvent) {
    e.preventDefault();
    if (!file) return;
    setError(null);
    setBusy(true);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("style", style);
      form.append("words_per_phrase", "3");
      form.append("language", lang);
      form.append("effects", effects.join(","));
      form.append("reframe", String(reframe));
      form.append("trim_silence", String(trimSilence));
      form.append("orientation", orientation);
      form.append("quality", quality);
      form.append("auto_montage", String(autoMontage));
      form.append("director", String(autoMontage && director));
      form.append("goal", goal);
      // The music toggle only surfaces under Auto-Montage, so gate it on that.
      form.append("music", String(autoMontage && music));
      const created = await api.uploadVideoForCaptions(project.id, form);
      setJob(created);
      poll(created.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Upload failed");
      setBusy(false);
    }
  }

  // Load the job's caption lines into the editor once it completes (upload flow).
  // Guarded setState-during-render (React's "adjust state when a prop changes"
  // pattern) keyed on the job id, so the user's local edits aren't clobbered.
  const isUploadJob = (job?.recipe as { mode?: string })?.mode === "caption_upload";
  const [loadedCapsFor, setLoadedCapsFor] = useState<string | null>(null);
  if (job?.status === "completed" && isUploadJob && job.captions && job.id !== loadedCapsFor) {
    setLoadedCapsFor(job.id);
    setEditCaps(job.captions.map((c) => ({ ...c })));
  }

  function setLineText(i: number, text: string) {
    setEditCaps((cur) => cur && cur.map((c, idx) => (idx === i ? { ...c, text } : c)));
  }
  function addEmoji(emoji: string) {
    setEditCaps((cur) =>
      cur && cur.map((c, idx) => (idx === focusLine ? { ...c, text: `${c.text} ${emoji}`.trim() } : c)),
    );
  }
  // AI Director: ask the backend LLM to auto-plan sticker overlays, then drop them
  // onto the timeline layers for the user to tweak before re-rendering.
  async function runAutodirect() {
    if (!job) return;
    setError(null);
    setAiBusy(true);
    try {
      const res = await api.autodirect(project.id, job.id);
      const base = Math.max(0, ...overlayItems.map((p) => p.uid), 0);
      const mapped: OverlayPlaced[] = res.overlays.map((o, i) => ({
        uid: base + i + 1,
        file: o.file, name: o.name, url: o.url,
        start: o.start, end: o.end, x: o.x, y: o.y,
        width: o.width, scale: o.scale, anim: o.anim, opacity: o.opacity, rotate: o.rotate,
      }));
      // The Director may also ask for smart zoom (punch-in on emphasis). Remember it
      // so the next re-render actually applies it, not just the stickers.
      const smart = (res.effects || []).includes("smart");
      setDirectorEffects(smart ? ["smart"] : null);
      if (mapped.length === 0 && !smart) {
        setError("المخرج الذكي مالقاش اقتراحات دلوقتي — جرّب تاني أو ضيف الستيكرز يدويًا.");
      } else {
        if (mapped.length > 0) {
          setOverlayItems((cur) => [...cur, ...mapped]);
          setOverlaySelected(mapped[0].uid);
        }
        if (smart) {
          setError(
            mapped.length > 0
              ? `المخرج ضاف ${mapped.length} ستيكر + زوم ذكي 🎬 — دوس "أعد الرندر" علشان يتطبّقوا.`
              : 'المخرج اقترح زوم ذكي 🎬 — دوس "أعد الرندر" علشان يتطبّق.',
          );
        }
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "AI Director failed");
    } finally {
      setAiBusy(false);
    }
  }
  async function submitRecaption() {
    if (!job || !editCaps) return;
    setError(null);
    setRecapBusy(true);
    setBusy(true);
    try {
      const sfxCues = sfxItems.map((p) => ({ file: p.file, start: p.start, volume: p.volume }));
      const overlayCues = overlayItems.map((p) => ({
        file: p.file, start: p.start, end: p.end, x: p.x, y: p.y,
        width: p.width, scale: p.scale, anim: p.anim, opacity: p.opacity, rotate: p.rotate,
      }));
      const created = await api.recaptionVideo(
        project.id, job.id, editCaps, sfxCues, overlayCues,
        directorEffects ?? undefined,
      );
      setJob(created);
      setEditCaps(null);
      poll(created.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Re-render failed");
      setBusy(false);
    } finally {
      setRecapBusy(false);
    }
  }

  // Export the human editor's EDITED timeline (the single source of truth) → a new
  // lossless render (framing/grade/music/b-roll/FX all preserved).
  async function renderTimeline(tl: Timeline) {
    if (!job) return;
    setError(null);
    setBusy(true);
    try {
      const created = await api.renderTimeline(project.id, job.id, tl);
      setJob(created);
      setEditCaps(null);
      poll(created.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Export failed");
      setBusy(false);
    }
  }

  const rendering = job?.status === "pending" || job?.status === "running" || busy;
  // The persisted editable montage timeline (present on auto-montage + timeline-render
  // jobs). When set, we show the full NLE instead of the basic caption editor.
  const timeline = (job?.recipe as { timeline?: Timeline })?.timeline;

  return (
    <div className="grid gap-5 lg:grid-cols-[380px_1fr]">
      <Card className="h-fit p-5">
        {/* mode switch */}
        <div className="mb-4 grid grid-cols-2 gap-1 rounded-lg bg-surface-2 p-1">
          {([
            { key: "script", label: "From script", icon: Wand2 },
            { key: "upload", label: "Caption my video", icon: Upload },
          ] as const).map((m) => (
            <button
              key={m.key}
              type="button"
              onClick={() => { setMode(m.key); setError(null); }}
              className={cn(
                "flex items-center justify-center gap-1.5 rounded-md px-2 py-1.5 text-xs font-medium transition-colors",
                mode === m.key ? "bg-accent text-white" : "text-fg-muted hover:text-fg",
              )}
            >
              <m.icon className="h-3.5 w-3.5" /> {m.label}
            </button>
          ))}
        </div>

        {mode === "script" ? (
          <form onSubmit={submitScript} className="space-y-4">
            <div className="space-y-1.5">
              <Label>Script</Label>
              <Textarea
                value={script}
                onChange={(e) => setScript(e.target.value)}
                placeholder="اكتب سكريبت الفيديو هنا… (Hook, body, CTA). الـ AI هيستخرج الكلام المنطوق ويعمله voiceover + captions + باك جراوند متغير."
                className="min-h-[140px]"
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label>Voice</Label>
                <Select options={VOICES} value={voice} onChange={(e) => setVoice(e.target.value)} />
              </div>
              <div className="space-y-1.5">
                <Label>Caption style</Label>
                <Select options={CAPTION_STYLES} value={style} onChange={(e) => setStyle(e.target.value)} />
              </div>
            </div>
            <div className="space-y-1.5">
              <Label>Output formats</Label>
              <div className="flex flex-wrap gap-2">
                {VIDEO_FORMATS.map((f) => (
                  <button
                    type="button"
                    key={f.value}
                    onClick={() => toggleFormat(f.value)}
                    className={cn(
                      "rounded-md border px-2.5 py-1 text-xs transition-colors",
                      formats.includes(f.value)
                        ? "border-accent bg-accent-soft text-accent"
                        : "border-border text-fg-muted hover:text-fg",
                    )}
                  >
                    {f.value}
                  </button>
                ))}
              </div>
            </div>
            <Button type="submit" className="w-full" loading={rendering} disabled={!script.trim() || formats.length === 0}>
              <Wand2 className="h-4 w-4" /> Generate video
            </Button>
            {error && <p className="rounded-md bg-bad/10 px-3 py-2 text-xs text-bad">{error}</p>}
            <p className="text-[11px] leading-relaxed text-fg-faint">
              Pipeline: script → AI voiceover (edge-tts) → Whisper captions → changing Pexels b-roll → rendered per format.
              100% free & local.
            </p>
          </form>
        ) : (
          <form onSubmit={submitUpload} className="space-y-4">
            <div className="space-y-1.5">
              <Label>Your video</Label>
              <label
                className={cn(
                  "flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border border-dashed px-4 py-8 text-center transition-colors",
                  file ? "border-accent bg-accent-soft" : "border-border hover:border-accent/60",
                )}
              >
                <Upload className={cn("h-6 w-6", file ? "text-accent" : "text-fg-faint")} />
                <span className="text-xs text-fg-muted">
                  {file ? file.name : "Click to choose a video (mp4 / mov / webm)"}
                </span>
                <input
                  type="file"
                  accept="video/mp4,video/quicktime,video/webm,.mp4,.mov,.webm,.m4v,.avi,.mkv"
                  className="hidden"
                  onChange={(e) => {
                    setFile(e.target.files?.[0] ?? null);
                    setOrientation("auto");
                  }}
                />
              </label>
            </div>
            {previewUrl && (
              <div className="space-y-2">
                <Label>الاتجاه (Orientation) — ظبّطه قبل الرندر</Label>
                <div className="flex h-56 items-center justify-center overflow-hidden rounded-lg border border-border bg-black">
                  <video
                    key={previewUrl}
                    src={previewUrl}
                    muted
                    loop
                    playsInline
                    controls={false}
                    className="transition-transform duration-200"
                    style={
                      orientation === "cw" || orientation === "ccw"
                        ? { transform: `rotate(${orientation === "cw" ? 90 : -90}deg)`, maxWidth: "224px", maxHeight: "none" }
                        : { transform: `rotate(${orientation === "180" ? 180 : 0}deg)`, maxHeight: "100%", maxWidth: "100%" }
                    }
                    onMouseEnter={(e) => e.currentTarget.play().catch(() => {})}
                    onMouseLeave={(e) => e.currentTarget.pause()}
                  />
                </div>
                <div className="flex flex-wrap gap-2">
                  {[
                    { v: "auto", label: "أوتوماتيك" },
                    { v: "none", label: "بدون تدوير" },
                    { v: "ccw", label: "⟲ يسار 90°" },
                    { v: "cw", label: "⟳ يمين 90°" },
                    { v: "180", label: "↻ 180°" },
                  ].map((o) => (
                    <button
                      type="button"
                      key={o.v}
                      onClick={() => setOrientation(o.v as typeof orientation)}
                      className={cn(
                        "rounded-md border px-2.5 py-1 text-xs transition-colors",
                        orientation === o.v
                          ? "border-accent bg-accent-soft text-accent"
                          : "border-border text-fg-muted hover:text-fg",
                      )}
                    >
                      {o.label}
                    </button>
                  ))}
                </div>
                <p className="text-[11px] leading-relaxed text-fg-faint">
                  {orientation === "auto"
                    ? "هيتظبط الاتجاه أوتوماتيك عند الرندر لو الفيديو مقلوب (بيكتشف وش المتكلم). لو حابب تتحكم بنفسك اختار اتجاه من فوق وشوف المعاينة."
                    : "المعاينة بتوريك الاتجاه النهائي. مرّر الماوس فوق الفيديو عشان يشتغل."}
                </p>
              </div>
            )}
            {/* ── Auto-Montage: the headline one-click "make it pro" option ── */}
            <div
              className={cn(
                "rounded-xl border-2 p-3.5 transition-colors",
                autoMontage ? "border-accent bg-accent-soft" : "border-border hover:border-fg-faint",
              )}
            >
              <button
                type="button"
                onClick={() => setAutoMontage((v) => !v)}
                className="flex w-full items-start gap-3 text-right"
              >
                <span
                  className={cn(
                    "mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-md border",
                    autoMontage ? "border-accent bg-accent text-white" : "border-fg-faint",
                  )}
                >
                  {autoMontage ? <Check className="h-4 w-4" /> : <Wand2 className="h-4 w-4" />}
                </span>
                <span className="space-y-0.5">
                  <span className="flex items-center gap-1.5 text-sm font-semibold text-fg">
                    <Wand2 className="h-4 w-4 text-accent" /> مونتاج احترافي أوتوماتيك (Auto-Montage)
                  </span>
                  <span className="block text-[11px] leading-relaxed text-fg-muted">
                    ارفع أي فيديو ويطلع جاهز زي الريلز المحترفة — قص السكتات + زوم على اللحظات المهمة +
                    كابشن أصفر عريض + كلمات مفتاحية بتطلع بأنميشن + مؤثرات صوتية + موسيقى خلفية. كله لوحده،
                    من غير أي تعديل يدوي.
                  </span>
                </span>
              </button>
              {autoMontage && (
                <>
                <button
                  type="button"
                  onClick={() => setMusic((v) => !v)}
                  className="mt-3 flex w-full items-center gap-2.5 rounded-lg border border-border bg-bg/40 p-2.5 text-right"
                >
                  <span
                    className={cn(
                      "flex h-5 w-5 shrink-0 items-center justify-center rounded border",
                      music ? "border-accent bg-accent text-white" : "border-fg-faint",
                    )}
                  >
                    {music && <Check className="h-3.5 w-3.5" />}
                  </span>
                  <span className="text-[12px] font-medium text-fg">
                    🎵 موسيقى خلفية هادية (بتنخفض تلقائيًا وقت الكلام)
                  </span>
                </button>
                <button
                  type="button"
                  onClick={() => setDirector((v) => !v)}
                  className="mt-3 flex w-full items-center gap-2.5 rounded-lg border border-border bg-bg/40 p-2.5 text-right"
                >
                  <span
                    className={cn(
                      "flex h-5 w-5 shrink-0 items-center justify-center rounded border",
                      director ? "border-accent bg-accent text-white" : "border-fg-faint",
                    )}
                  >
                    {director && <Check className="h-3.5 w-3.5" />}
                  </span>
                  <span className="text-[12px] font-medium text-fg">
                    🎬 المخرج الذكي — يقصّ ويعمل ريل قصير من هدف بسطر واحد (يوريك الخطة قبل الرندر)
                  </span>
                </button>
                {director && (
                  <input
                    type="text"
                    value={goal}
                    onChange={(e) => setGoal(e.target.value)}
                    placeholder="هدفك في سطر: مثلاً «برومو لكورس الكيمياء للطلبة»"
                    className="mt-2 w-full rounded-lg border border-border bg-bg/40 p-2.5 text-right text-[12px] text-fg placeholder:text-fg-faint"
                  />
                )}
                </>
              )}
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label>Caption style{autoMontage ? " (أوتوماتيك)" : ""}</Label>
                <Select options={CAPTION_STYLES} value={style} onChange={(e) => setStyle(e.target.value)} />
              </div>
              <div className="space-y-1.5">
                <Label>Spoken language</Label>
                <Select
                  options={[{ value: "ar", label: "العربية" }, { value: "en", label: "English" }]}
                  value={lang}
                  onChange={(e) => setLang(e.target.value)}
                />
              </div>
            </div>
            <button
              type="button"
              onClick={() => setReframe((v) => !v)}
              className={cn(
                "flex w-full items-start gap-3 rounded-lg border p-3 text-left transition-colors",
                reframe
                  ? "border-accent bg-accent-soft"
                  : "border-border hover:border-fg-faint",
              )}
            >
              <span
                className={cn(
                  "mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded border",
                  reframe ? "border-accent bg-accent text-white" : "border-fg-faint",
                )}
              >
                {reframe && <Check className="h-3.5 w-3.5" />}
              </span>
              <span className="space-y-0.5">
                <span className="block text-sm font-medium text-fg">
                  قص عمودي 9:16 + تتبّع الوش (Auto-reframe)
                </span>
                <span className="block text-[11px] leading-relaxed text-fg-muted">
                  حوّل الفيديو الأفقي لعمودي يتابع وش المتكلم — ويظبط الاتجاه لو الفيديو مقلوب.
                </span>
              </span>
            </button>
            <button
              type="button"
              onClick={() => setTrimSilence((v) => !v)}
              className={cn(
                "flex w-full items-start gap-3 rounded-lg border p-3 text-left transition-colors",
                trimSilence ? "border-accent bg-accent-soft" : "border-border hover:border-fg-faint",
              )}
            >
              <span
                className={cn(
                  "mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded border",
                  trimSilence ? "border-accent bg-accent text-white" : "border-fg-faint",
                )}
              >
                {trimSilence && <Check className="h-3.5 w-3.5" />}
              </span>
              <span className="space-y-0.5">
                <span className="block text-sm font-medium text-fg">قص الصمت الأوتوماتيك (Silence cut) ✂️</span>
                <span className="block text-[11px] leading-relaxed text-fg-muted">
                  يشيل السكتات والفراغات الطويلة تلقائيًا فيبقى الإيقاع أسرع وأكثر احترافية — الكابشن يتظبط لوحده على التوقيت الجديد.
                </span>
              </span>
            </button>
            <div className="space-y-1.5">
              <Label>Effects</Label>
              <div className="flex flex-wrap gap-2">
                {VIDEO_EFFECTS.map((fx) => (
                  <button
                    type="button"
                    key={fx.value}
                    onClick={() => toggleEffect(fx.value)}
                    className={cn(
                      "rounded-md border px-2.5 py-1 text-xs transition-colors",
                      effects.includes(fx.value)
                        ? "border-accent bg-accent-soft text-accent"
                        : "border-border text-fg-muted hover:text-fg",
                    )}
                  >
                    <Sparkles className="mr-1 inline h-3 w-3" />{fx.label}
                  </button>
                ))}
              </div>
            </div>
            <div className="space-y-1.5">
              <Label>جودة التصدير (Quality)</Label>
              <div className="flex gap-2">
                {([
                  { v: "high", label: "🎬 جودة عالية", hint: "أنقى صورة، دقة أصلية" },
                  { v: "fast", label: "⚡ أسرع", hint: "أخف وأسرع رندر" },
                ] as const).map((q) => (
                  <button
                    type="button"
                    key={q.v}
                    onClick={() => setQuality(q.v)}
                    className={cn(
                      "flex-1 rounded-lg border px-3 py-2 text-center transition-colors",
                      quality === q.v
                        ? "border-accent bg-accent-soft"
                        : "border-border hover:border-fg-faint",
                    )}
                  >
                    <span className="block text-sm font-medium text-fg">{q.label}</span>
                    <span className="block text-[11px] text-fg-muted">{q.hint}</span>
                  </button>
                ))}
              </div>
            </div>
            <Button type="submit" className="w-full" loading={rendering} disabled={!file}>
              <Upload className="h-4 w-4" /> Caption my video
            </Button>
            {error && <p className="rounded-md bg-bad/10 px-3 py-2 text-xs text-bad">{error}</p>}
            <p className="text-[11px] leading-relaxed text-fg-faint">
              Pipeline: your video → Whisper transcribes its own audio → animated captions + effects burned on, keeping
              the original voice. 100% free & local. Arabic captions are auto-shaped RTL.
            </p>
          </form>
        )}
      </Card>

      <div>
        {rendering && (
          <Card className="mb-4 p-5">
            <div className="mb-3 flex items-center gap-3">
              <Spinner className="h-5 w-5 text-accent" />
              <div className="flex-1">
                <p className="text-sm font-medium">{job?.stage || "Working…"}</p>
                <p className="text-xs text-fg-muted">
                  {mode === "script"
                    ? `Script → voiceover → captions → ${formats.join(", ")}`
                    : "Your video → transcribe → captions + effects"}
                </p>
              </div>
              <span className="text-sm font-semibold tabular-nums text-accent">
                {Math.round(job?.progress ?? 0)}%
              </span>
            </div>
            <div className="h-2 w-full overflow-hidden rounded-full bg-surface-2">
              <div
                className="h-full rounded-full bg-accent transition-all duration-500 ease-out"
                style={{ width: `${Math.max(4, Math.round(job?.progress ?? 0))}%` }}
              />
            </div>
          </Card>
        )}

        {job?.status === "awaiting_plan_approval" && (
          <DirectorPlan
            projectId={project.id}
            job={job}
            onUpdate={(j) => {
              setJob(j);
              poll(j.id);
            }}
          />
        )}
        {job?.status === "failed" && (
          <p className="mb-4 rounded-md bg-bad/10 px-3 py-2 text-sm text-bad">Render failed: {job.error}</p>
        )}

        {job?.status === "completed" && job.outputs && job.outputs.length > 0 ? (
          <div className="space-y-4 animate-in">
            {job.voiceover_text && (
              <Card className="p-4">
                <p className="mb-1 text-xs font-medium text-fg-muted">Transcript</p>
                <p className="text-sm text-fg">{job.voiceover_text}</p>
              </Card>
            )}

            {/* ── Full timeline NLE: the human editor tweaks every element the engine
                placed, previews live, and exports a lossless re-render. ── */}
            {timeline && job.outputs[0] && (
              <Card className="p-4">
                <div className="mb-3 flex items-center justify-between">
                  <p className="text-sm font-semibold text-fg">🎬 محرر المونتاج — عدّل أي حاجة بإيدك</p>
                  <a href={mediaUrl(job.outputs[0].url)} download className="text-xs text-fg-muted hover:text-accent">
                    تحميل النسخة الحالية
                  </a>
                </div>
                <TimelineEditor
                  key={job.id}
                  projectId={project.id}
                  videoUrl={`${mediaUrl(job.outputs[0].url)}?cb=${cacheBust}`}
                  timeline={timeline}
                  onRender={renderTimeline}
                  rendering={rendering}
                />
              </Card>
            )}

            {!timeline && (
            <>
            <div className="grid gap-4 sm:grid-cols-2">
              {job.outputs.map((o) => (
                <Card key={o.format} className="overflow-hidden">
                  <div className="flex items-center justify-between border-b border-border px-4 py-2">
                    <Badge tone="accent">{o.format}</Badge>
                    <a href={mediaUrl(o.url)} download className="text-xs text-fg-muted hover:text-accent">
                      Download
                    </a>
                  </div>
                  <video
                    key={`${o.url}-${cacheBust}`}
                    ref={isUploadJob ? resultVideoRef : undefined}
                    onLoadedMetadata={(e) =>
                      isUploadJob && setVideoDuration(e.currentTarget.duration || 0)
                    }
                    src={`${mediaUrl(o.url)}?cb=${cacheBust}`}
                    controls
                    playsInline
                    preload="metadata"
                    controlsList="nodownload"
                    className="w-full bg-black"
                    style={{ maxHeight: 420 }}
                  >
                    <a href={mediaUrl(o.url)}>Open video</a>
                  </video>
                </Card>
              ))}
            </div>

            {isUploadJob && editCaps && editCaps.length > 0 && (
              <Card className="p-4">
                <div className="mb-3 flex items-center justify-between gap-2">
                  <p className="text-sm font-medium text-fg">✏️ عدّل الكابشن + الصوت + الصور</p>
                  <div className="flex items-center gap-2">
                    <Button size="sm" variant="secondary" onClick={runAutodirect} disabled={aiBusy || recapBusy}>
                      {aiBusy ? <Spinner /> : "🎬 المخرج الذكي"}
                    </Button>
                    <Button size="sm" onClick={submitRecaption} disabled={recapBusy}>
                      {recapBusy ? <Spinner /> : "أعد الرندر بالتعديلات"}
                    </Button>
                  </div>
                </div>
                <div className="mb-3 flex flex-wrap gap-1">
                  {EMOJIS.map((e) => (
                    <button
                      key={e}
                      type="button"
                      onClick={() => addEmoji(e)}
                      className="rounded-md bg-surface-2 px-2 py-1 text-base hover:bg-accent/20"
                      title="أضف للسطر المحدد"
                    >
                      {e}
                    </button>
                  ))}
                </div>
                <div className="max-h-72 space-y-1.5 overflow-y-auto pr-1">
                  {editCaps.map((c, i) => (
                    <div key={i} className="flex items-center gap-2">
                      <span className="w-12 shrink-0 text-right text-[10px] tabular-nums text-fg-muted">
                        {c.start.toFixed(1)}s
                      </span>
                      <input
                        dir="rtl"
                        value={c.text}
                        onFocus={() => setFocusLine(i)}
                        onChange={(ev) => setLineText(i, ev.target.value)}
                        className="w-full rounded-md border border-border bg-surface-2 px-2 py-1 text-sm text-fg outline-none focus:border-accent"
                      />
                    </div>
                  ))}
                </div>
                <p className="mt-2 text-[11px] text-fg-muted">
                  صلّح أي كلمة غلط أو دوس إيموجي عشان يتضاف للسطر اللي واقف عليه، وبعدين «أعد الرندر».
                </p>

                <div className="my-4 border-t border-border" />
                <TimelineLayers
                  duration={videoDuration}
                  videoRef={resultVideoRef}
                  captions={editCaps}
                  overlays={overlayItems}
                  setOverlays={setOverlayItems}
                  overlaySelected={overlaySelected}
                  setOverlaySelected={setOverlaySelected}
                  sfx={sfxItems}
                  setSfx={setSfxItems}
                />

                <div className="my-4 border-t border-border" />
                <SfxTimeline
                  projectId={project.id}
                  duration={videoDuration}
                  videoRef={resultVideoRef}
                  items={sfxItems}
                  setItems={setSfxItems}
                />

                <div className="my-4 border-t border-border" />
                {job.outputs[0]?.url && (
                  <OverlayEditor
                    projectId={project.id}
                    videoUrl={job.outputs[0].url}
                    items={overlayItems}
                    setItems={setOverlayItems}
                    selected={overlaySelected}
                    setSelected={setOverlaySelected}
                  />
                )}
              </Card>
            )}
            </>
            )}
          </div>
        ) : (
          !rendering && (
            <EmptyState
              icon={<Clapperboard className="h-8 w-8" />}
              title="No video yet"
              hint="Generate a video from a script, or upload your own clip to auto-caption it with effects."
            />
          )
        )}
      </div>
    </div>
  );
}
