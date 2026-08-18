"use client";

/**
 * TimelineEditor — a Premiere/DaVinci-style multi-track NLE for the montage.
 *
 * The auto-montage engine writes its whole plan to `job.recipe.timeline` (the single
 * source of truth). This editor LOADS that timeline, shows EVERY element the engine
 * placed on editable tracks, previews the result in real time in the browser, and on
 * "Export" sends the edited timeline back to render losslessly.
 *
 * Realtime preview is a strong APPROXIMATION (industry standard for web NLEs): the base
 * <video> gets CSS transform (punch-in) + filter (grade); captions / keyword pops /
 * stickers are drawn as synced DOM layers positioned by fraction; a progress bar tracks
 * playback. The exported render is the exact ffmpeg output. Layer sizes use container
 * units (cqw/cqh) so they scale with the preview stage with no JS measurement.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Play, Pause, Scissors, Trash2, Undo2, Redo2, Type, Sticker,
  Music as MusicIcon, Film, Captions as CaptionsIcon, Sparkles, Download,
} from "lucide-react";
import {
  api, sourceVideoUrl, type Timeline, type TimelineBase, type TrackKind,
  type SfxItem, type OverlayItem,
} from "@/lib/api";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

// ── builtin sticker id → emoji glyph (for the live preview; export uses the PNG) ──
const EMOJI: Record<string, string> = {
  like: "👍", love: "❤️", fire: "🔥", bell: "🔔", hundred: "💯", money: "💰",
  eyes: "👀", mindblown: "🤯", warning: "⚠️", idea: "💡", muscle: "💪", target: "🎯",
  gift: "🎁", laugh: "😂", think: "🤔", ok: "👌", clock: "⏰", heart_eyes: "😍",
  cry: "😭", pray: "🙏", sad: "😞", check: "✅", clap: "👏",
};
// A sticker's `file` may be a bare id ("fire") or a library filename ("fire.png",
// "ar_like.png"); map either to its glyph for the live preview.
const emojiFor = (f?: string) => EMOJI[(f || "").replace(/\.png$/, "").replace(/^ar_/, "")] || "⭐";
// keyword palette → [text, outline]
const PALETTE: Record<string, [string, string]> = {
  yellow: ["#FACC15", "#141414"], white: ["#F5F5F5", "#111"],
  red: ["#EF4444", "#141414"], green: ["#10B981", "#0C0C0C"],
};
const ACCENT: Record<string, string> = {
  yellow: "#FACC15", white: "#F5F5F5", red: "#EF4444", green: "#10B981",
  blue: "#3884FF", cyan: "#22D3EE",
};

export type Clip = {
  _uid: number;
  start?: number; end?: number;
  text?: string; gtype?: string; palette?: string; accent?: string; subtitle?: string;
  tail?: string; direction?: string; file?: string; path?: string;
  x?: number; y?: number; width?: number; scale?: number; anim?: string;
  opacity?: number; rotate?: number;
  volume?: number; mood?: string; gain_db?: number; enabled?: boolean;
  // video track (the cut list): a slice of the ORIGINAL source mapped onto a slice of
  // the OUTPUT timeline. `reason` is the AI Director's one-line "why this stayed" note.
  src?: string; src_start?: number; src_end?: number; out_start?: number; out_end?: number;
  reason?: string;
};
type Tracks = Record<TrackKind, Clip[]>;
type Snapshot = { base: TimelineBase; tracks: Tracks; duration: number };

const KINDS: TrackKind[] = ["video", "caption", "graphic", "sfx", "music", "broll"];
const hex = (c?: string) => (c ? c.replace(/^0x/i, "#") : "#FACC15");
const fmt = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
let UID = 1;

function toTracks(tl: Timeline): Tracks {
  const out: Tracks = { video: [], caption: [], graphic: [], sfx: [], music: [], broll: [] };
  for (const t of tl.tracks || []) {
    if (!out[t.kind]) continue;
    out[t.kind] = (t.clips || []).map((c) => ({ ...(c as object), _uid: UID++ } as Clip));
  }
  return out;
}
function toTimeline(base: TimelineBase, tracks: Tracks, duration: number): Timeline {
  return {
    version: 1, duration, base,
    tracks: KINDS.map((k) => ({
      kind: k,
      clips: tracks[k].map(({ _uid, ...rest }) => { void _uid; return rest; }),
    })) as Timeline["tracks"],
  };
}

const TRACK_META: Record<TrackKind, { label: string; icon: React.ReactNode; color: string }> = {
  video: { label: "فيديو", icon: <Film className="h-3.5 w-3.5" />, color: "bg-sky-600/80" },
  caption: { label: "كابشن", icon: <CaptionsIcon className="h-3.5 w-3.5" />, color: "bg-slate-500/80" },
  graphic: { label: "جرافيك", icon: <Sparkles className="h-3.5 w-3.5" />, color: "bg-indigo-500/80" },
  sfx: { label: "مؤثرات", icon: <Sparkles className="h-3.5 w-3.5" />, color: "bg-emerald-500/80" },
  music: { label: "موسيقى", icon: <MusicIcon className="h-3.5 w-3.5" />, color: "bg-fuchsia-500/80" },
  broll: { label: "لقطات", icon: <Film className="h-3.5 w-3.5" />, color: "bg-amber-500/80" },
};

/** One SOURCE-time slice of the cut — the minimal shape `useVideoTrackPlayback` needs.
 *  Loose/optional fields so it structurally accepts both this file's internal `Clip`
 *  (all-optional) and `api.ts`'s `VideoClip` (all-required) without casting. */
export interface VideoTrackClip {
  src?: string;
  src_start?: number;
  src_end?: number;
  out_start?: number;
  out_end?: number;
  reason?: string;
}

/** Seek-jumps a `<video>` mounted on the ORIGINAL, uncut source across a `video` track's
 *  cut list, so it plays back as if it were the edited montage — with ZERO server-side
 *  rendering. On every `timeupdate`, once playback reaches the active clip's `src_end`
 *  it jumps straight to the next clip's `src_start` (skipping whatever was cut); on the
 *  LAST clip it pauses instead of jumping past the end. `now` tracks the equivalent
 *  position on the OUTPUT (cut) timeline — what captions/graphics/the ruler are timed
 *  against, NOT the raw (source-time) `video.currentTime` — and `seek(outT)` jumps to an
 *  output-time position (e.g. a ruler click), translating it back to source time.
 *
 *  Manual scrubbing that lands inside a removed (cut-out) gap snaps forward to the next
 *  kept clip's start — the gap doesn't exist on the cut timeline, so there is nothing
 *  sensible to resume from inside it. A clip shorter than one frame can never reach the
 *  UI (the server's `_norm_video` enforces a 0.15s floor), but the boundary check is a
 *  plain `>=` comparison with no recursion, so a degenerate zero-length clip would just
 *  be skipped in one step rather than looped on. */
export function useVideoTrackPlayback(
  videoRef: React.RefObject<HTMLVideoElement | null>,
  clips: VideoTrackClip[],
) {
  const idxRef = useRef(0);
  const [now, setNow] = useState(0);

  const locate = useCallback((t: number): number => {
    const cur = clips[idxRef.current];
    if (cur && t >= (cur.src_start ?? 0) - 0.05 && t < (cur.src_end ?? 0) + 0.05) return idxRef.current;
    return clips.findIndex((c) => t >= (c.src_start ?? 0) - 0.05 && t < (c.src_end ?? 0) + 0.05);
  }, [clips]);

  const onSourceTime = useCallback((t: number) => {
    if (!clips.length) return;
    const v = videoRef.current;
    const active = clips[idxRef.current];
    if (active && t >= (active.src_end ?? 0) - 0.02) {
      const nxt = clips[idxRef.current + 1];
      if (nxt && v) { idxRef.current += 1; v.currentTime = nxt.src_start ?? 0; }
      else v?.pause();
      return;
    }
    const found = locate(t);
    if (found !== -1) {
      idxRef.current = found;
      const c = clips[found];
      setNow((c.out_start ?? 0) + Math.max(0, t - (c.src_start ?? 0)));
      return;
    }
    if (v) {
      const next = clips.findIndex((c) => (c.src_start ?? 0) >= t);
      const idx = next === -1 ? clips.length - 1 : next;
      idxRef.current = idx;
      v.currentTime = clips[idx].src_start ?? 0;
    }
  }, [clips, locate, videoRef]);

  // (Re)start at the first clip whenever the clip list itself changes (mount, or the
  // human edits the video track) — but don't fight a scrub already inside it.
  useEffect(() => {
    idxRef.current = 0;
    const v = videoRef.current;
    if (!v || !clips.length) return;
    const first = clips[0];
    if (v.currentTime < (first.src_start ?? 0) || v.currentTime >= (first.src_end ?? 0)) {
      v.currentTime = first.src_start ?? 0;
    }
    setNow(first.out_start ?? 0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clips]);

  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    const onTimeUpdate = () => onSourceTime(v.currentTime || 0);
    v.addEventListener("timeupdate", onTimeUpdate);
    return () => v.removeEventListener("timeupdate", onTimeUpdate);
  }, [videoRef, onSourceTime]);

  const seek = useCallback((outT: number) => {
    const v = videoRef.current;
    if (!v || !clips.length) return;
    let i = clips.findIndex((c) => outT < (c.out_end ?? 0));
    if (i === -1) i = clips.length - 1;
    const c = clips[i];
    idxRef.current = i;
    v.currentTime = (c.src_start ?? 0) + Math.max(0, outT - (c.out_start ?? 0));
    setNow(outT);
  }, [clips, videoRef]);

  return { now, seek, onSourceTime };
}

/** The animated caption bubble drawn over the preview — its own component so the
 *  render-free output-card preview (`video-outputs.tsx`) draws the EXACT same layer
 *  instead of a second, drifting copy. */
export function CaptionBubble({ text }: { text: string }) {
  return (
    <div
      className="pointer-events-none absolute left-1/2 -translate-x-1/2 animate-[pop_0.18s_ease-out]"
      style={{ bottom: "9cqh", maxWidth: "88%" }}
    >
      <span
        className="inline-block rounded-md px-[2.2cqw] py-[1cqh] text-center font-extrabold leading-tight"
        style={{
          background: "rgba(12,12,12,0.86)", color: "#FACC15",
          fontSize: "5.4cqh", boxShadow: "0 0 0 0.4cqh #FACC15 inset",
          fontFamily: "Tahoma, sans-serif",
        }}
      >
        {text}
      </span>
    </div>
  );
}

export function TimelineEditor({
  projectId, videoUrl, timeline, onRender, rendering,
}: {
  projectId: string;
  videoUrl: string;
  timeline: Timeline;
  onRender: (tl: Timeline) => void;
  rendering: boolean;
}) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const stageRef = useRef<HTMLDivElement | null>(null);
  const laneRef = useRef<HTMLDivElement | null>(null);

  const [base, setBase] = useState<TimelineBase>(timeline.base || {});
  const [tracks, setTracks] = useState<Tracks>(() => toTracks(timeline));
  const [duration, setDuration] = useState(timeline.duration || 0);
  const [sel, setSel] = useState<{ kind: TrackKind; uid: number } | null>(null);
  const [playing, setPlaying] = useState(false);

  const total = Math.max(0.1, duration || 0.1);

  // The video track, or (legacy timelines with none) a synthetic whole-file clip 1:1
  // with the output — mirrors the server's own `timeline.video_clips()` fallback, so
  // playback for a pre-this-feature job is byte-for-byte the same as before. This is
  // ONLY for driving playback/preview — never fed back into `tracks.video`/export.
  const videoClips = useMemo<Clip[]>(() => (
    tracks.video.length > 0
      ? tracks.video
      : base.source_video
        ? [{ _uid: -1, src: base.source_video, src_start: 0, src_end: total, out_start: 0, out_end: total }]
        : []
  ), [tracks.video, base.source_video, total]);

  // Only switch the preview's <video src> to the RAW original source when a REAL
  // (non-synthetic) video track exists — i.e. a source-pipeline job with actual cuts.
  // A legacy job (empty video track) keeps using the `videoUrl` prop exactly as before
  // (the already-rendered file), so nothing about its preview changes.
  const activeSrc = tracks.video.length > 0 && tracks.video[0].src
    ? sourceVideoUrl(tracks.video[0].src)
    : videoUrl;

  const { now, seek, onSourceTime } = useVideoTrackPlayback(videoRef, videoClips);

  // Undo/redo kept in STATE (not refs) so the toolbar buttons' disabled state stays in
  // sync — reading a ref during render doesn't re-render. The parent remounts this editor
  // via `key={job.id}` when a new render lands, so no prop-sync effect is needed.
  const [hist, setHist] = useState<Snapshot[]>([]);
  const [redoStack, setRedoStack] = useState<Snapshot[]>([]);

  // library (for adding new stickers / sfx)
  const [sfxLib, setSfxLib] = useState<SfxItem[]>([]);
  const [ovLib, setOvLib] = useState<OverlayItem[]>([]);
  useEffect(() => {
    api.listSfx(projectId).then((r) => setSfxLib(r.sfx)).catch(() => {});
    api.listOverlays(projectId).then((r) => setOvLib(r.overlays)).catch(() => {});
  }, [projectId]);

  // ── history ──────────────────────────────────────────────────────────────
  const snap = useCallback((): Snapshot => ({
    base: JSON.parse(JSON.stringify(base)),
    tracks: JSON.parse(JSON.stringify(tracks)),
    duration,
  }), [base, tracks, duration]);
  const pushHistory = useCallback(() => {
    setHist((h) => [...h, snap()].slice(-60));
    setRedoStack([]);
  }, [snap]);
  const restore = (s: Snapshot) => { setBase(s.base); setTracks(s.tracks); setDuration(s.duration); };
  const undo = () => {
    if (!hist.length) return;
    const s = hist[hist.length - 1];
    setRedoStack((r) => [...r, snap()]);
    setHist((h) => h.slice(0, -1));
    restore(s);
  };
  const redo = () => {
    if (!redoStack.length) return;
    const s = redoStack[redoStack.length - 1];
    setHist((h) => [...h, snap()]);
    setRedoStack((r) => r.slice(0, -1));
    restore(s);
  };

  // ── clip mutation helpers ──────────────────────────────────────────────────
  const patchClip = (kind: TrackKind, uid: number, p: Partial<Clip>) =>
    setTracks((cur) => ({ ...cur, [kind]: cur[kind].map((c) => (c._uid === uid ? { ...c, ...p } : c)) }));
  const removeClip = (kind: TrackKind, uid: number) => {
    pushHistory();
    setTracks((cur) => ({ ...cur, [kind]: cur[kind].filter((c) => c._uid !== uid) }));
    setSel(null);
  };
  const addClip = (kind: TrackKind, clip: Omit<Clip, "_uid">) => {
    pushHistory();
    const c = { ...clip, _uid: UID++ };
    setTracks((cur) => ({ ...cur, [kind]: [...cur[kind], c] }));
    setSel({ kind, uid: c._uid });
  };
  const splitSelected = () => {
    if (!sel) return;
    const clip = tracks[sel.kind].find((c) => c._uid === sel.uid);
    if (!clip || clip.start == null || clip.end == null) return;
    if (now <= clip.start + 0.15 || now >= clip.end - 0.15) return;
    pushHistory();
    const left = { ...clip, end: round(now) };
    const right = { ...clip, _uid: UID++, start: round(now) };
    setTracks((cur) => ({
      ...cur,
      [sel.kind]: cur[sel.kind].flatMap((c) => (c._uid === sel.uid ? [left, right] : [c])),
    }));
  };

  // ── playback clock (rAF while playing → smooth playhead + preview) ──────────
  // The seek-jump itself (crossing a video clip's src_end → next clip's src_start) and
  // the base `now` (mapped onto OUTPUT time) are `useVideoTrackPlayback`'s job via its
  // own `timeupdate` listener; this effect just adds smoother ~30fps updates while
  // playing (rAF fires far more often than `timeupdate`) and tracks play/pause state.
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    let raf = 0;
    let last = -1;
    const tick = () => {
      const t = v.currentTime || 0;
      if (Math.abs(t - last) > 0.03) { last = t; onSourceTime(t); }  // ~30fps, avoids over-rendering
      raf = requestAnimationFrame(tick);
    };
    const onPlay = () => { setPlaying(true); raf = requestAnimationFrame(tick); };
    const onPause = () => { setPlaying(false); cancelAnimationFrame(raf); onSourceTime(v.currentTime || 0); };
    const onMeta = () => { if (!duration && v.duration) setDuration(v.duration); };
    v.addEventListener("play", onPlay);
    v.addEventListener("pause", onPause);
    v.addEventListener("loadedmetadata", onMeta);
    return () => {
      cancelAnimationFrame(raf);
      v.removeEventListener("play", onPlay);
      v.removeEventListener("pause", onPause);
      v.removeEventListener("loadedmetadata", onMeta);
    };
  }, [duration, onSourceTime]);

  const togglePlay = () => { const v = videoRef.current; if (!v) return; if (v.paused) v.play().catch(() => {}); else v.pause(); };

  // keyboard: space = play/pause, Delete = remove selected, Ctrl+Z = undo/redo. A ref
  // holds the latest handler so the listener attaches ONCE, not every render/frame.
  const keyHandler = useRef<(e: KeyboardEvent) => void>(() => {});
  // Refresh the handler (fresh closures over sel/undo/…) in an effect — NOT during render.
  useEffect(() => {
    keyHandler.current = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA") return;
      if (e.code === "Space") { e.preventDefault(); togglePlay(); }
      else if (e.code === "Delete" && sel) { e.preventDefault(); removeClip(sel.kind, sel.uid); }
      else if ((e.ctrlKey || e.metaKey) && e.code === "KeyZ") { e.preventDefault(); if (e.shiftKey) redo(); else undo(); }
    };
  });
  useEffect(() => {
    const on = (e: KeyboardEvent) => keyHandler.current(e);
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);

  // ── timeline drag (move / trim) ────────────────────────────────────────────
  const timeFromX = (clientX: number) => {
    const el = laneRef.current;
    if (!el) return 0;
    const r = el.getBoundingClientRect();
    return Math.max(0, Math.min(1, (clientX - r.left) / r.width)) * total;
  };
  const drag = (e: React.PointerEvent, onMove: (t: number) => void) => {
    e.preventDefault(); e.stopPropagation();
    pushHistory();
    const move = (ev: PointerEvent) => onMove(timeFromX(ev.clientX));
    const up = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  };
  const moveClip = (kind: TrackKind, uid: number, t: number) =>
    setTracks((cur) => ({
      ...cur,
      [kind]: cur[kind].map((c) => {
        if (c._uid !== uid) return c;
        if (c.start == null) return c;
        if (c.end == null) return { ...c, start: round(clamp(t, 0, total)) }; // point clip (sfx)
        const len = c.end - c.start;
        const start = clamp(t - len / 2, 0, total - len);
        return { ...c, start: round(start), end: round(start + len) };
      }),
    }));
  const resizeClip = (kind: TrackKind, uid: number, edge: "start" | "end", t: number) =>
    setTracks((cur) => ({
      ...cur,
      [kind]: cur[kind].map((c) => {
        if (c._uid !== uid || c.start == null || c.end == null) return c;
        if (edge === "start") return { ...c, start: round(clamp(t, 0, c.end - 0.2)) };
        return { ...c, end: round(clamp(t, c.start + 0.2, total)) };
      }),
    }));

  const selectedClip = sel ? tracks[sel.kind].find((c) => c._uid === sel.uid) || null : null;

  const doExport = () => onRender(toTimeline(base, tracks, total));

  // ── active preview layers at `now` ─────────────────────────────────────────
  const activeGraphics = tracks.graphic.filter((c) => now >= (c.start ?? 0) && now <= (c.end ?? 0));
  const activeCaption = tracks.caption.find((c) => now >= (c.start ?? 0) && now <= (c.end ?? 0));
  const punch = base.punch_in && base.punch_in > 1 ? base.punch_in : 1;
  const gradeFilter = base.grade ? "contrast(1.08) saturate(1.17) brightness(1.02)" : undefined;
  const fxShake = (base.fx?.shake_beats || []).some((t) => Math.abs(now - t) < 0.12);
  const fxGlitch = (base.fx?.glitch_beats || []).some((t) => Math.abs(now - t) < 0.09);
  const fxBlur = (base.fx?.blur_cuts || []).some((t) => Math.abs(now - t) < 0.1);

  return (
    <div className="space-y-3" dir="rtl">
      {/* toolbar */}
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="secondary" onClick={togglePlay}>
          {playing ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
          {playing ? "إيقاف" : "تشغيل"}
        </Button>
        <span className="text-[11px] tabular-nums text-fg-muted">{fmt(now)} / {fmt(total)}</span>
        <div className="mx-1 h-5 w-px bg-border" />
        <ToolBtn icon={<Type className="h-3.5 w-3.5" />} label="كلمة" onClick={() =>
          addClip("graphic", { gtype: "keyword", text: "كلمة", palette: "yellow", start: round(now), end: round(now + 1.6), x: 0.5, y: 0.3, width: 0.5, scale: 1, anim: "pop", opacity: 1, rotate: 0 })} />
        <ToolBtn icon={<CaptionsIcon className="h-3.5 w-3.5" />} label="كابشن" onClick={() =>
          addClip("caption", { text: "سطر جديد", start: round(now), end: round(now + 1.8) })} />
        <ToolBtn icon={<Sticker className="h-3.5 w-3.5" />} label="ستيكر" onClick={() =>
          addClip("graphic", { gtype: "sticker", file: "fire", start: round(now), end: round(now + 1.5), x: 0.8, y: 0.25, width: 0.16, scale: 1, anim: "pop", opacity: 1, rotate: 0 })} />
        <div className="mx-1 h-5 w-px bg-border" />
        <ToolBtn icon={<Scissors className="h-3.5 w-3.5" />} label="قص" onClick={splitSelected} disabled={!selectedClip || selectedClip.start == null || selectedClip.end == null} />
        <ToolBtn icon={<Trash2 className="h-3.5 w-3.5" />} label="حذف" onClick={() => sel && removeClip(sel.kind, sel.uid)} disabled={!sel} />
        <ToolBtn icon={<Undo2 className="h-3.5 w-3.5" />} label="تراجع" onClick={undo} disabled={!hist.length} />
        <ToolBtn icon={<Redo2 className="h-3.5 w-3.5" />} label="إعادة" onClick={redo} disabled={!redoStack.length} />
        <div className="ml-auto">
          <Button size="sm" onClick={doExport} loading={rendering}>
            <Download className="h-4 w-4" /> تصدير الفيديو
          </Button>
        </div>
      </div>

      <div className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_260px]">
        {/* ── preview stage ── */}
        <div className="flex items-start justify-center">
          <div
            ref={stageRef}
            className={cn("relative overflow-hidden rounded-xl bg-black", fxShake && "animate-[nudge_0.12s_linear]")}
            style={{ containerType: "size", aspectRatio: "9 / 16", height: "min(62vh, 560px)" }}
            onClick={() => setSel(null)}
          >
            <video
              ref={videoRef}
              src={activeSrc}
              playsInline
              preload="metadata"
              className="absolute inset-0 h-full w-full object-cover"
              style={{
                transform: `scale(${punch})`,
                transformOrigin: "50% 42%",
                filter: [gradeFilter, fxBlur ? "blur(4px)" : "", fxGlitch ? "saturate(2) hue-rotate(12deg)" : ""].filter(Boolean).join(" ") || undefined,
              }}
            />
            {fxGlitch && <div className="pointer-events-none absolute inset-0 mix-blend-screen" style={{ background: "linear-gradient(90deg, rgba(255,0,0,.25), transparent 8%, transparent 92%, rgba(0,200,255,.25))" }} />}

            {/* graphics layers */}
            {activeGraphics.map((c) => (
              <PreviewGraphic key={c._uid} c={c} />
            ))}

            {/* caption */}
            {activeCaption?.text && <CaptionBubble key={activeCaption._uid} text={activeCaption.text} />}

            {/* progress bar */}
            {base.fx?.progress_bar && (
              <div className="pointer-events-none absolute inset-x-0 bottom-0 h-[1cqh] bg-black/30">
                <div className="h-full" style={{ width: `${(now / total) * 100}%`, background: hex(base.fx.progress_color) }} />
              </div>
            )}

            {/* b-roll indicator */}
            {tracks.broll.some((c) => now >= (c.start ?? 0) && now <= (c.end ?? 0)) && (
              <div className="pointer-events-none absolute right-[3cqw] top-[3cqh] rounded bg-amber-500/85 px-[1.6cqw] py-[0.6cqh] text-[2.6cqh] font-bold text-black">
                🎬 لقطة
              </div>
            )}
          </div>
        </div>

        {/* ── inspector ── */}
        <Inspector
          clip={selectedClip}
          kind={sel?.kind ?? null}
          base={base}
          sfxLib={sfxLib}
          ovLib={ovLib}
          onBase={(p) => { pushHistory(); setBase((b) => ({ ...b, ...p })); }}
          onBaseFx={(p) => { pushHistory(); setBase((b) => ({ ...b, fx: { ...(b.fx || {}), ...p } })); }}
          onPatch={(p) => sel && patchClip(sel.kind, sel.uid, p)}
          onBeginEdit={pushHistory}
          onDelete={() => sel && removeClip(sel.kind, sel.uid)}
        />
      </div>

      {/* ── tracks ── */}
      <div className="rounded-lg border border-border bg-bg-subtle p-2" dir="ltr">
        {/* ruler */}
        <div className="mb-1 flex items-stretch gap-2">
          <div className="w-16 shrink-0" />
          <div
            ref={laneRef}
            className="relative h-5 flex-1 cursor-pointer rounded bg-bg"
            onPointerDown={(e) => seek(timeFromX(e.clientX))}
          >
            {[0, 0.25, 0.5, 0.75, 1].map((f) => (
              <span key={f} className="absolute top-0.5 -translate-x-1/2 text-[9px] text-fg-faint" style={{ left: `${f * 100}%` }}>
                {fmt(f * total)}
              </span>
            ))}
            <div className="pointer-events-none absolute inset-y-0 z-20 w-0.5 bg-accent" style={{ left: `${(now / total) * 100}%` }} />
          </div>
        </div>

        {KINDS.map((kind) => (
          <Lane key={kind} label={TRACK_META[kind].label} icon={TRACK_META[kind].icon} now={now} total={total}>
            {tracks[kind].map((c) => {
              // The video track is the cut list: its clips are positioned by OUTPUT
              // offset (out_start/out_end), not start/end, and — unlike every other
              // track — aren't drag-move/resize-able here (re-cutting is a bigger,
              // separate feature); a click just selects it so the inspector can show
              // where in the ORIGINAL file it came from.
              const isVideo = kind === "video";
              const cStart = isVideo ? (c.out_start ?? 0) : (c.start ?? 0);
              const cEnd = isVideo ? c.out_end : c.end;
              const isPoint = !isVideo && cEnd == null;
              const startPct = (cStart / total) * 100;
              const widthPct = isPoint ? 0 : Math.max(1.2, (((cEnd ?? 0) - cStart) / total) * 100);
              const selected = sel?.kind === kind && sel.uid === c._uid;
              return (
                <div
                  key={c._uid}
                  onPointerDown={(e) => {
                    setSel({ kind, uid: c._uid });
                    if (isVideo) e.stopPropagation();
                    else drag(e, (t) => moveClip(kind, c._uid, t));
                  }}
                  title={clipLabel(kind, c)}
                  className={cn(
                    "group absolute bottom-1 top-1 flex items-center rounded px-1 text-[9px] text-white",
                    isVideo ? "cursor-pointer" : "cursor-grab active:cursor-grabbing",
                    TRACK_META[kind].color, selected && "ring-2 ring-white",
                  )}
                  style={isPoint
                    ? { left: `calc(${startPct}% - 7px)`, width: 14 }
                    : { left: `${startPct}%`, width: `${widthPct}%` }}
                >
                  {!isPoint && !isVideo && (
                    <>
                      <span onPointerDown={(e) => { e.stopPropagation(); setSel({ kind, uid: c._uid }); drag(e, (t) => resizeClip(kind, c._uid, "start", t)); }}
                        className="absolute left-0 top-0 h-full w-1.5 cursor-ew-resize bg-white/50 opacity-0 group-hover:opacity-100" />
                      <span onPointerDown={(e) => { e.stopPropagation(); setSel({ kind, uid: c._uid }); drag(e, (t) => resizeClip(kind, c._uid, "end", t)); }}
                        className="absolute right-0 top-0 h-full w-1.5 cursor-ew-resize bg-white/50 opacity-0 group-hover:opacity-100" />
                    </>
                  )}
                  <span className="pointer-events-none block truncate">{clipLabel(kind, c)}</span>
                </div>
              );
            })}
          </Lane>
        ))}
      </div>

      <p className="text-[11px] leading-relaxed text-fg-faint" dir="rtl">
        اسحب أي عنصر على خط الزمن لتغيير وقته، واسحب حوافه لتطويله/تقصيره. اختر عنصر عشان تعدّل خصائصه من اللوحة على الشمال.
        المعاينة تقريبية — الصوت والمؤثرات الكاملة بتظهر في «تصدير الفيديو». (مسافة = تشغيل/إيقاف، Delete = حذف، Ctrl+Z = تراجع)
      </p>

      <style>{`
        @keyframes pop { 0%{transform:translate(-50%,0) scale(.6);opacity:0} 60%{transform:translate(-50%,0) scale(1.08)} 100%{transform:translate(-50%,0) scale(1);opacity:1} }
        @keyframes gpop { 0%{transform:scale(.4);opacity:0} 60%{transform:scale(1.12)} 100%{transform:scale(1);opacity:1} }
        @keyframes nudge { 0%{transform:translate(0,0)} 25%{transform:translate(1.2%, -0.8%)} 50%{transform:translate(-1%, 0.6%)} 75%{transform:translate(0.6%, 0.8%)} 100%{transform:translate(0,0)} }
      `}</style>
    </div>
  );
}

// ── preview graphic (keyword / sticker / motion GFX) ── exported so the render-free
// output-card preview (`video-outputs.tsx`) draws graphics with the SAME component;
// `_uid` is dropped from the prop type since a raw `GraphicClip` off the wire (no
// editor `_uid` tag yet) is a valid caller too. ──
export function PreviewGraphic({ c }: { c: Omit<Clip, "_uid"> }) {
  const style: React.CSSProperties = {
    position: "absolute",
    left: `${(c.x ?? 0.5) * 100}%`,
    top: `${(c.y ?? 0.3) * 100}%`,
    transform: `translate(-50%,-50%) rotate(${c.rotate ?? 0}deg) scale(${c.scale ?? 1})`,
    opacity: c.opacity ?? 1,
    animation: "gpop 0.2s ease-out",
    pointerEvents: "none",
    whiteSpace: "nowrap",
  };
  if (c.gtype === "sticker") {
    return <div style={{ ...style, fontSize: `${(c.width ?? 0.16) * 100}cqw` }}>{emojiFor(c.file)}</div>;
  }
  if (c.gtype === "keyword") {
    const [tc, oc] = PALETTE[c.palette || "yellow"] || PALETTE.yellow;
    return (
      <div style={{
        ...style, color: tc, fontFamily: "Tahoma, sans-serif", fontWeight: 900,
        fontSize: `${6 * (c.scale ?? 1)}cqh`,
        WebkitTextStroke: `0.5cqh ${oc}`, textShadow: `0.3cqh 0.3cqh 0 ${oc}`,
      }}>{c.text || "كلمة"}</div>
    );
  }
  const acc = ACCENT[c.accent || "yellow"] || ACCENT.yellow;
  if (c.gtype === "lower_third") {
    return (
      <div style={{ ...style, background: "rgba(15,17,20,.9)", borderRight: `0.8cqh solid ${acc}`, borderRadius: "1.4cqh", padding: "1.4cqh 2.4cqh" }}>
        <div style={{ color: acc, fontWeight: 800, fontSize: "3.4cqh", fontFamily: "Tahoma" }}>{c.text || "اسم"}</div>
        {c.subtitle && <div style={{ color: "#e2e5e9", fontSize: "2.4cqh", fontFamily: "Tahoma" }}>{c.subtitle}</div>}
      </div>
    );
  }
  if (c.gtype === "callout") {
    return <div style={{ ...style, background: acc, color: "#111", fontWeight: 800, fontSize: "3.2cqh", borderRadius: "1.6cqh", padding: "1cqh 2cqh", fontFamily: "Tahoma" }}>{c.text || "هنا"}</div>;
  }
  if (c.gtype === "circle") {
    return <div style={{ ...style, width: `${(c.width ?? 0.4) * 100}cqw`, height: `${(c.width ?? 0.4) * 100}cqw`, border: `0.7cqh solid ${acc}`, borderRadius: "50%" }} />;
  }
  if (c.gtype === "arrow") {
    const rot = { right: 0, up: -90, left: 180, down: 90 }[c.direction || "right"] ?? 0;
    return <div style={{ ...style, color: acc, fontSize: `${(c.width ?? 0.2) * 100}cqw`, transform: `${style.transform} rotate(${rot}deg)` }}>➜</div>;
  }
  if (c.gtype === "chip") {
    return <div style={{ ...style, background: acc, color: "#111", fontWeight: 800, fontSize: "2.6cqh", borderRadius: "999px", padding: "0.6cqh 1.8cqh", fontFamily: "Tahoma" }}>{c.text || "١/٣"}</div>;
  }
  return null;
}

// ── one timeline lane ──
function Lane({ label, icon, now, total, children }: {
  label: string; icon: React.ReactNode; now: number; total: number; children: React.ReactNode;
}) {
  return (
    <div className="mt-1 flex items-stretch gap-2">
      <div className="flex w-16 shrink-0 items-center gap-1 text-[10px] text-fg-muted">{icon}{label}</div>
      <div className="relative h-8 flex-1 overflow-hidden rounded border border-border bg-bg">
        {children}
        <div className="pointer-events-none absolute inset-y-0 z-20 w-0.5 bg-accent/80" style={{ left: `${(now / total) * 100}%` }} />
      </div>
    </div>
  );
}

function ToolBtn({ icon, label, onClick, disabled }: { icon: React.ReactNode; label: string; onClick: () => void; disabled?: boolean }) {
  return (
    <button type="button" onClick={onClick} disabled={disabled}
      className={cn("flex items-center gap-1 rounded-md border border-border px-2 py-1 text-[11px] transition-colors",
        disabled ? "text-fg-faint opacity-50" : "text-fg-muted hover:border-accent hover:text-fg")}>
      {icon}{label}
    </button>
  );
}

// ── inspector (per-clip + global look) ──
function Inspector({
  clip, kind, base, sfxLib, ovLib, onBase, onBaseFx, onPatch, onBeginEdit, onDelete,
}: {
  clip: Clip | null; kind: TrackKind | null; base: TimelineBase;
  sfxLib: SfxItem[]; ovLib: OverlayItem[];
  onBase: (p: Partial<TimelineBase>) => void;
  onBaseFx: (p: Partial<NonNullable<TimelineBase["fx"]>>) => void;
  onPatch: (p: Partial<Clip>) => void;
  onBeginEdit: () => void;
  onDelete: () => void;
}) {
  const num = (v: number | undefined, d = 0) => (v == null ? d : v);
  return (
    <div className="space-y-3 rounded-lg border border-border bg-surface-2 p-3 text-sm" dir="rtl">
      {!clip ? (
        <>
          <p className="text-xs font-semibold text-fg">🎬 المظهر العام</p>
          <Toggle label="تدرّج لوني سينمائي" checked={!!base.grade} onChange={(v) => onBase({ grade: v })} />
          <Toggle label="شريط تقدّم" checked={!!base.fx?.progress_bar} onChange={(v) => onBaseFx({ progress_bar: v })} />
          <Field label={`زوم أساسي (${num(base.punch_in, 1).toFixed(2)}×)`}>
            <input type="range" min={1} max={2} step={0.05} value={num(base.punch_in, 1)}
              onPointerDown={onBeginEdit} onChange={(e) => onBase({ punch_in: parseFloat(e.target.value) })} className="w-full" />
          </Field>
          <p className="pt-1 text-[11px] leading-relaxed text-fg-faint">اختر أي عنصر من خط الزمن عشان تعدّل خصائصه هنا.</p>
        </>
      ) : (
        <>
          <div className="flex items-center justify-between">
            <p className="text-xs font-semibold text-fg">{inspectorTitle(kind, clip)}</p>
            <button onClick={onDelete} className="text-bad hover:opacity-80"><Trash2 className="h-4 w-4" /></button>
          </div>

          {kind === "video" && (
            <>
              <div className="grid grid-cols-2 gap-2">
                <Field label="بداية المصدر (ث)">
                  <p className="w-full rounded-md border border-border bg-bg px-2 py-1 text-sm tabular-nums text-fg-muted">
                    {num(clip.src_start).toFixed(2)}
                  </p>
                </Field>
                <Field label="نهاية المصدر (ث)">
                  <p className="w-full rounded-md border border-border bg-bg px-2 py-1 text-sm tabular-nums text-fg-muted">
                    {num(clip.src_end).toFixed(2)}
                  </p>
                </Field>
              </div>
              <p className="text-[11px] leading-relaxed text-fg-faint">
                {clip.reason || "جزء من الفيديو الأصلي — احذفه لو مش عايزه في القصة."}
              </p>
            </>
          )}

          {(clip.text != null || kind === "caption" || clip.gtype === "keyword" || clip.gtype === "lower_third" || clip.gtype === "callout" || clip.gtype === "chip") && (
            <Field label="النص">
              <textarea dir="rtl" value={clip.text ?? ""} onFocus={onBeginEdit}
                onChange={(e) => onPatch({ text: e.target.value })}
                className="min-h-[52px] w-full rounded-md border border-border bg-bg px-2 py-1 text-sm outline-none focus:border-accent" />
            </Field>
          )}
          {clip.gtype === "lower_third" && (
            <Field label="سطر تحت الاسم">
              <input dir="rtl" value={clip.subtitle ?? ""} onFocus={onBeginEdit} onChange={(e) => onPatch({ subtitle: e.target.value })}
                className="w-full rounded-md border border-border bg-bg px-2 py-1 text-sm outline-none focus:border-accent" />
            </Field>
          )}
          {clip.gtype === "keyword" && (
            <Field label="اللون">
              <div className="flex gap-1.5">
                {Object.keys(PALETTE).map((p) => (
                  <button key={p} onClick={() => { onBeginEdit(); onPatch({ palette: p }); }}
                    className={cn("h-6 w-6 rounded-full border-2", clip.palette === p ? "border-accent" : "border-transparent")}
                    style={{ background: PALETTE[p][0] }} />
                ))}
              </div>
            </Field>
          )}
          {clip.gtype === "sticker" && (
            <Field label="الإيموجي">
              <div className="flex max-h-24 flex-wrap gap-1 overflow-y-auto">
                {Object.keys(EMOJI).map((id) => (
                  <button key={id} type="button" onClick={() => { onBeginEdit(); onPatch({ file: id, path: undefined }); }}
                    className={cn("rounded px-1 text-lg hover:bg-accent/20", clip.file === id && "bg-accent/30")}>
                    {EMOJI[id]}
                  </button>
                ))}
                {ovLib.filter((o) => !o.builtin).map((o) => (
                  <button key={o.id} type="button" title={o.name} onClick={() => { onBeginEdit(); onPatch({ file: o.id, path: undefined }); }}
                    className={cn("rounded px-1 text-lg hover:bg-accent/20", clip.file === o.id && "bg-accent/30")}>
                    🖼️
                  </button>
                ))}
              </div>
            </Field>
          )}
          {kind === "sfx" && (
            <>
              <Field label="ملف الصوت">
                <select value={clip.file ?? ""} onChange={(e) => { onBeginEdit(); onPatch({ file: e.target.value, path: undefined }); }}
                  className="w-full rounded-md border border-border bg-bg px-2 py-1 text-sm">
                  {sfxLib.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                </select>
              </Field>
              <Field label={`مستوى الصوت (${num(clip.volume, 1).toFixed(1)})`}>
                <input type="range" min={0} max={4} step={0.1} value={num(clip.volume, 1)}
                  onPointerDown={onBeginEdit} onChange={(e) => onPatch({ volume: parseFloat(e.target.value) })} className="w-full" />
              </Field>
            </>
          )}
          {kind === "music" && (
            <>
              <Toggle label="موسيقى مفعّلة" checked={clip.enabled !== false} onChange={(v) => { onBeginEdit(); onPatch({ enabled: v }); }} />
              <Field label="المزاج">
                <select value={clip.mood ?? "calm"} onChange={(e) => { onBeginEdit(); onPatch({ mood: e.target.value }); }}
                  className="w-full rounded-md border border-border bg-bg px-2 py-1 text-sm">
                  {["calm", "neutral", "upbeat"].map((m) => <option key={m} value={m}>{m}</option>)}
                </select>
              </Field>
              <Field label={`مستوى الموسيقى (${num(clip.gain_db, -19)} dB)`}>
                <input type="range" min={-40} max={0} step={1} value={num(clip.gain_db, -19)}
                  onPointerDown={onBeginEdit} onChange={(e) => onPatch({ gain_db: parseFloat(e.target.value) })} className="w-full" />
              </Field>
            </>
          )}
          {clip.gtype && ["keyword", "sticker", "lower_third", "callout", "arrow", "circle", "chip"].includes(clip.gtype) && (
            <>
              <div className="grid grid-cols-2 gap-2">
                <Field label={`أفقي ${Math.round(num(clip.x, 0.5) * 100)}%`}>
                  <input type="range" min={0} max={1} step={0.02} value={num(clip.x, 0.5)}
                    onPointerDown={onBeginEdit} onChange={(e) => onPatch({ x: parseFloat(e.target.value) })} className="w-full" />
                </Field>
                <Field label={`رأسي ${Math.round(num(clip.y, 0.3) * 100)}%`}>
                  <input type="range" min={0} max={1} step={0.02} value={num(clip.y, 0.3)}
                    onPointerDown={onBeginEdit} onChange={(e) => onPatch({ y: parseFloat(e.target.value) })} className="w-full" />
                </Field>
              </div>
              <Field label={`الحجم ${num(clip.scale, 1).toFixed(2)}×`}>
                <input type="range" min={0.4} max={3} step={0.05} value={num(clip.scale, 1)}
                  onPointerDown={onBeginEdit} onChange={(e) => onPatch({ scale: parseFloat(e.target.value) })} className="w-full" />
              </Field>
            </>
          )}
          {clip.start != null && (
            <div className="grid grid-cols-2 gap-2">
              <Field label="البداية (ث)">
                <input type="number" step={0.1} value={num(clip.start).toFixed(2)} onFocus={onBeginEdit}
                  onChange={(e) => onPatch({ start: parseFloat(e.target.value) || 0 })}
                  className="w-full rounded-md border border-border bg-bg px-2 py-1 text-sm" />
              </Field>
              {clip.end != null && (
                <Field label="النهاية (ث)">
                  <input type="number" step={0.1} value={num(clip.end).toFixed(2)} onFocus={onBeginEdit}
                    onChange={(e) => onPatch({ end: parseFloat(e.target.value) || 0 })}
                    className="w-full rounded-md border border-border bg-bg px-2 py-1 text-sm" />
                </Field>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block space-y-1">
      <span className="text-[11px] text-fg-muted">{label}</span>
      {children}
    </label>
  );
}
function Toggle({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <button type="button" onClick={() => onChange(!checked)} className="flex w-full items-center justify-between rounded-md border border-border bg-bg px-2 py-1.5 text-xs">
      <span className="text-fg">{label}</span>
      <span className={cn("h-4 w-8 rounded-full p-0.5 transition-colors", checked ? "bg-accent" : "bg-surface-2")}>
        <span className={cn("block h-3 w-3 rounded-full bg-white transition-transform", checked && "translate-x-4")} />
      </span>
    </button>
  );
}

// ── helpers ──
const clamp = (v: number, lo: number, hi: number) => (v < lo ? lo : v > hi ? hi : v);
const round = (v: number) => Math.round(v * 100) / 100;
function inspectorTitle(kind: TrackKind | null, c: Clip): string {
  if (kind === "video") return "🎬 قصة الفيديو";
  if (kind === "caption") return "✏️ كابشن";
  if (kind === "sfx") return "🔊 مؤثر صوتي";
  if (kind === "music") return "🎵 موسيقى";
  if (kind === "broll") return "🎬 لقطة خارجية";
  const t: Record<string, string> = { keyword: "🔤 كلمة مفتاحية", sticker: "😀 ستيكر", lower_third: "🏷️ اسم/لقب", callout: "💬 كول-آوت", arrow: "➜ سهم", circle: "⭕ دائرة", chip: "🔖 شريحة" };
  return t[c.gtype || ""] || "عنصر";
}
function clipLabel(kind: TrackKind, c: Clip): string {
  if (kind === "video") return c.reason || "لقطة";
  if (kind === "caption") return c.text || "كابشن";
  if (kind === "graphic") return c.gtype === "sticker" ? emojiFor(c.file) : (c.text || c.gtype || "جرافيك");
  if (kind === "sfx") return c.file || "صوت";
  if (kind === "music") return `موسيقى ${c.mood || ""}`;
  if (kind === "broll") return "لقطة";
  return "";
}
