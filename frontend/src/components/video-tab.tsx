"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Clapperboard, Sparkles, Upload, Wand2 } from "lucide-react";
import {
  api, ApiError, CAPTION_STYLES, VIDEO_EFFECTS, VIDEO_FORMATS, VOICES, mediaUrl,
  type Project, type VideoJob,
} from "@/lib/api";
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
  const [lang, setLang] = useState("ar");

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
      const created = await api.uploadVideoForCaptions(project.id, form);
      setJob(created);
      poll(created.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Upload failed");
      setBusy(false);
    }
  }

  const rendering = job?.status === "pending" || job?.status === "running" || busy;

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
                  onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                />
              </label>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label>Caption style</Label>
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
              hint="Generate a video from a script, or upload your own clip to auto-caption it with effects."
            />
          )
        )}
      </div>
    </div>
  );
}
