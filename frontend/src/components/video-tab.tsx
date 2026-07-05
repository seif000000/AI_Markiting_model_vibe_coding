"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Clapperboard, Film, Wand2 } from "lucide-react";
import {
  api, ApiError, CAPTION_STYLES, VIDEO_FORMATS, VOICES, mediaUrl,
  type Project, type VideoJob,
} from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Label, Select, Textarea } from "@/components/ui/input";
import { Badge, EmptyState, Spinner } from "@/components/ui/misc";
import { cn } from "@/lib/utils";

export function VideoTab({ project }: { project: Project }) {
  const [script, setScript] = useState("");
  const [voice, setVoice] = useState("ar-EG-ShakirNeural");
  const [style, setStyle] = useState("modern_dark");
  const [formats, setFormats] = useState<string[]>(["9:16"]);
  const [job, setJob] = useState<VideoJob | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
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
          if (updated.status === "completed" || updated.status === "failed") {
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

  async function submit(e: React.FormEvent) {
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

  const rendering = job?.status === "pending" || job?.status === "running" || busy;

  return (
    <div className="grid gap-5 lg:grid-cols-[380px_1fr]">
      <Card className="h-fit p-5">
        <form onSubmit={submit} className="space-y-4">
          <div className="space-y-1.5">
            <Label>Script</Label>
            <Textarea
              value={script}
              onChange={(e) => setScript(e.target.value)}
              placeholder="اكتب سكريبت الفيديو هنا… (Hook, body, CTA). الـ AI هيستخرج الكلام المنطوق ويعمله voiceover + captions."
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
            Pipeline: script → AI voiceover (edge-tts) → Whisper captions → rendered per format. Needs the media deps
            installed in the backend (moviepy / whisper / edge-tts).
          </p>
        </form>
      </Card>

      <div>
        {rendering && (
          <Card className="mb-4 p-5">
            <div className="mb-3 flex items-center gap-3">
              <Spinner className="h-5 w-5 text-accent" />
              <div className="flex-1">
                <p className="text-sm font-medium">
                  {job?.stage || "Rendering your video…"}
                </p>
                <p className="text-xs text-fg-muted">
                  Script → voiceover → captions → {formats.join(", ")}
                </p>
              </div>
              <span className="text-sm font-semibold tabular-nums text-accent">
                {Math.round(job?.progress ?? 0)}%
              </span>
            </div>
            {/* progress track */}
            <div className="h-2 w-full overflow-hidden rounded-full bg-surface-2">
              <div
                className="h-full rounded-full bg-accent transition-all duration-500 ease-out"
                style={{ width: `${Math.max(4, Math.round(job?.progress ?? 0))}%` }}
              />
            </div>
            {/* stage checklist */}
            <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-fg-faint">
              {["Script", "Voiceover", "Captions", "Render"].map((label, i) => {
                const thresholds = [20, 45, 60, 100];
                const done = (job?.progress ?? 0) >= thresholds[i];
                return (
                  <span key={label} className={done ? "text-accent" : ""}>
                    {done ? "✓" : "○"} {label}
                  </span>
                );
              })}
            </div>
          </Card>
        )}

        {job?.status === "failed" && (
          <p className="mb-4 rounded-md bg-bad/10 px-3 py-2 text-sm text-bad">Render failed: {job.error}</p>
        )}

        {job?.status === "completed" && job.outputs && job.outputs.length > 0 ? (
          <div className="space-y-4 animate-in">
            {job.voiceover_text && (
              <Card className="p-4">
                <p className="mb-1 text-xs font-medium text-fg-muted">Extracted voiceover</p>
                <p className="text-sm text-fg">{job.voiceover_text}</p>
              </Card>
            )}
            <div className="grid gap-4 sm:grid-cols-2">
              {job.outputs.map((o) => (
                <Card key={o.format} className="overflow-hidden">
                  <div className="flex items-center justify-between border-b border-border px-4 py-2">
                    <Badge tone="accent">{o.format}</Badge>
                    <a href={mediaUrl(o.url)} download className="text-xs text-fg-muted hover:text-accent">
                      Download
                    </a>
                  </div>
                  <video src={mediaUrl(o.url)} controls className="w-full bg-black" style={{ maxHeight: 420 }} />
                </Card>
              ))}
            </div>
          </div>
        ) : (
          !rendering && (
            <EmptyState
              icon={<Clapperboard className="h-8 w-8" />}
              title="No video yet"
              hint="Write a script, pick a voice and formats, and the Video agent renders captioned videos for each platform."
            />
          )
        )}
      </div>
    </div>
  );
}
