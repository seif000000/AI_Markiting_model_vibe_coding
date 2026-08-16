"use client";

/**
 * VideoOutputs — the source's results grid: the full montage first, then every reel
 * the AI Director planned. Every card is previewable with ZERO server-side rendering:
 * its <video> mounts the ORIGINAL uploaded source and seek-jumps across the video
 * track's cut list (`useVideoTrackPlayback`, timeline-editor.tsx) exactly like the
 * full NLE preview does — captions/graphics drawn as the same DOM layers
 * (`CaptionBubble`/`PreviewGraphic`) so a card looks identical to the real editor.
 *
 * Each card owns its own render + poll lifecycle locally (no callback back to the
 * parent beyond `onOpen`): "رندر وحمّل" flips ONLY that job from `planned` to
 * `pending` and polls it to completion, independent of its siblings.
 */
import { useEffect, useRef, useState } from "react";
import { Download, Film, Pause, Pencil, Play } from "lucide-react";
import {
  api, ApiError, mediaUrl, sourceVideoUrl,
  type CaptionClip, type GraphicClip, type SourceOutput, type Timeline,
  type VideoClip, type VideoJob, type VideoSource,
} from "@/lib/api";
import { CaptionBubble, PreviewGraphic, useVideoTrackPlayback } from "@/components/timeline-editor";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Badge, Spinner } from "@/components/ui/misc";

function mergeJob(cur: SourceOutput, fresh: VideoJob): SourceOutput {
  return { ...cur, ...fresh };
}

function fmtDur(s: number): string {
  const m = Math.floor(s / 60);
  const sec = Math.floor(s % 60);
  return `${m}:${sec.toString().padStart(2, "0")}`;
}

export function VideoOutputs({
  projectId, source, outputs, onOpen,
}: {
  projectId: string;
  source: VideoSource;
  outputs: SourceOutput[];
  onOpen: (output: SourceOutput) => void;
}) {
  if (outputs.length === 0) return null;
  return (
    <div dir="rtl" className="space-y-3 animate-in">
      <p className="text-sm font-semibold text-fg">
        🎬 المونتاج الكامل + {Math.max(0, outputs.length - 1)} ريل جاهزين تتفرج عليهم من غير رندر
        {source.goal && <span className="font-normal text-fg-muted"> — هدفك: «{source.goal}»</span>}
      </p>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {outputs.map((o) => (
          <OutputCard key={o.id} projectId={projectId} output={o} onOpen={onOpen} />
        ))}
      </div>
    </div>
  );
}

function OutputCard({
  projectId, output, onOpen,
}: {
  projectId: string;
  output: SourceOutput;
  onOpen: (output: SourceOutput) => void;
}) {
  const [job, setJob] = useState<SourceOutput>(output);
  // If the parent hands us a genuinely different output (a new `id` — a full outputs
  // refetch), resync from it; a same-id prop update is just React re-rendering, and our
  // own render-poll below (see startRender) is already the source of truth past that.
  // Guarded setState-DURING-render (React's documented "adjust state when a prop
  // changes" pattern), not an effect, so this never cascades an extra render.
  const [syncedId, setSyncedId] = useState(output.id);
  if (output.id !== syncedId) {
    setSyncedId(output.id);
    setJob(output);
  }
  const [error, setError] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => () => { if (pollRef.current) clearInterval(pollRef.current); }, []);

  const timeline = (job.recipe as { timeline?: Timeline } | undefined)?.timeline;
  const videoClips: VideoClip[] =
    (timeline?.tracks.find((t) => t.kind === "video")?.clips as VideoClip[] | undefined) || [];
  const captionClips =
    (timeline?.tracks.find((t) => t.kind === "caption")?.clips as CaptionClip[] | undefined) || [];
  const graphicClips =
    (timeline?.tracks.find((t) => t.kind === "graphic")?.clips as GraphicClip[] | undefined) || [];
  const total = timeline?.duration || videoClips[videoClips.length - 1]?.out_end || 0;
  const srcUrl = videoClips[0]?.src ? sourceVideoUrl(videoClips[0].src) : null;

  const { now } = useVideoTrackPlayback(videoRef, videoClips);

  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    const onPlay = () => setPlaying(true);
    const onPause = () => setPlaying(false);
    v.addEventListener("play", onPlay);
    v.addEventListener("pause", onPause);
    return () => {
      v.removeEventListener("play", onPlay);
      v.removeEventListener("pause", onPause);
    };
  }, []);

  function togglePreview() {
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) v.play().catch(() => {});
    else v.pause();
  }

  function stopPoll() {
    if (pollRef.current) clearInterval(pollRef.current);
    pollRef.current = null;
  }

  async function startRender() {
    setError(null);
    try {
      const updated = await api.renderOutput(projectId, job.id);
      setJob((cur) => mergeJob(cur, updated));
      stopPoll();
      pollRef.current = setInterval(async () => {
        try {
          const j = await api.getVideoJob(projectId, job.id);
          setJob((cur) => mergeJob(cur, j));
          if (j.status === "completed" || j.status === "failed") stopPoll();
        } catch {
          stopPoll();
        }
      }, 2000);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "تعذّر بدء الرندر");
    }
  }

  const rendering = job.status === "pending" || job.status === "running";
  const activeCaption = captionClips.find((c) => now >= c.start && now <= c.end);
  const activeGraphics = graphicClips.filter((c) => now >= c.start && now <= c.end);

  return (
    <Card className="overflow-hidden">
      <div className="flex items-center justify-between gap-2 border-b border-border px-3 py-2">
        <div className="flex min-w-0 items-center gap-1.5">
          <Badge tone={job.kind === "full" ? "accent" : "default"}>
            {job.kind === "full" ? "المونتاج الكامل" : "ريل"}
          </Badge>
          <span className="truncate text-xs font-medium text-fg">{job.title}</span>
        </div>
        {total > 0 && <span className="shrink-0 text-[11px] tabular-nums text-fg-muted">{fmtDur(total)}</span>}
      </div>

      <div
        className="relative w-full cursor-pointer overflow-hidden bg-black"
        style={{ containerType: "size", aspectRatio: "9 / 16" }}
        onClick={togglePreview}
      >
        {srcUrl ? (
          <video
            ref={videoRef}
            src={srcUrl}
            playsInline
            preload="metadata"
            className="absolute inset-0 h-full w-full object-cover"
          />
        ) : (
          <div className="flex h-full items-center justify-center text-fg-faint">
            <Film className="h-8 w-8" />
          </div>
        )}

        {activeGraphics.map((c, i) => (
          <PreviewGraphic key={i} c={c} />
        ))}
        {activeCaption?.text && <CaptionBubble text={activeCaption.text} />}

        {!playing && srcUrl && (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-black/15">
            <span className="rounded-full bg-black/50 p-3">
              <Play className="h-6 w-6 text-white" />
            </span>
          </div>
        )}
      </div>

      <div className="space-y-2 p-3">
        {job.hook_text && <p className="text-xs font-medium leading-relaxed text-fg">«{job.hook_text}»</p>}
        {job.plan_reason && <p className="text-[11px] leading-relaxed text-fg-muted">{job.plan_reason}</p>}
        {error && <p className="text-[11px] text-bad">{error}</p>}

        {rendering && (
          <div className="flex items-center gap-2 text-[11px] text-fg-muted">
            <Spinner className="h-3 w-3 text-accent" /> {job.stage || "بيرندر…"} {Math.round(job.progress)}%
          </div>
        )}

        <div className="flex gap-1.5">
          <Button size="sm" variant="secondary" className="flex-1" onClick={togglePreview} disabled={!srcUrl}>
            {playing ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />} معاينة
          </Button>
          <Button size="sm" variant="secondary" className="flex-1" onClick={() => onOpen(job)} disabled={rendering}>
            <Pencil className="h-3.5 w-3.5" /> افتح في المحرر
          </Button>
          {job.status === "completed" && job.outputs?.[0] ? (
            <a
              href={mediaUrl(job.outputs[0].url)}
              download
              className="flex flex-1 items-center justify-center gap-1.5 rounded-md bg-accent px-3 text-xs font-medium text-accent-fg hover:brightness-110"
            >
              <Download className="h-3.5 w-3.5" /> تحميل
            </a>
          ) : (
            <Button size="sm" className="flex-1" onClick={startRender} loading={rendering} disabled={rendering}>
              رندر وحمّل
            </Button>
          )}
        </div>
      </div>
    </Card>
  );
}
