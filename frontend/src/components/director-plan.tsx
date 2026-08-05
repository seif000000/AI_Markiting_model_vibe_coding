"use client";

import { useState } from "react";

import { api, ApiError, mediaUrl, type VideoJob } from "@/lib/api";

interface DirectorPreview {
  outline: { segment_id: number; start: number; end: number; text: string }[];
  target_seconds: number | null;
  reasoning: string;
  thumbnails: string[];
}

const LENGTHS: { label: string; value: number | null }[] = [
  { label: "30s", value: 30 },
  { label: "60s", value: 60 },
  { label: "90s", value: 90 },
  { label: "الأصلي", value: null },
];

function fmt(t: number): string {
  const m = Math.floor(t / 60);
  const s = Math.floor(t % 60);
  return `${m}:${s.toString().padStart(2, "0")}`;
}

/**
 * The AI Director's proposed plan, shown for a quick approve/nudge BEFORE the full
 * render — the outline it will cut to, its reasoning, and a thumbnail strip. Approve
 * renders the creative cut; Regenerate asks for a fresh take (optionally a new length).
 */
export function DirectorPlan({
  projectId,
  job,
  onUpdate,
}: {
  projectId: string;
  job: VideoJob;
  onUpdate: (job: VideoJob) => void;
}) {
  const preview = (job.recipe as { plan_preview?: DirectorPreview }).plan_preview;
  const [length, setLength] = useState<number | null>(preview?.target_seconds ?? null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function act(regenerate: boolean) {
    setBusy(true);
    setError(null);
    try {
      const updated = await api.approvePlan(projectId, job.id, { length_hint: length, regenerate });
      onUpdate(updated);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "تعذّر إرسال القرار للسيرفر");
      setBusy(false);
    }
  }

  if (!preview) return null;

  return (
    <div className="rounded-xl border border-accent/40 bg-bg-subtle/60 p-4 space-y-4">
      <div className="flex items-center gap-2">
        <span className="text-lg">🎬</span>
        <h3 className="text-sm font-semibold text-fg">المخرج الذكي جهّز القصّة — راجعها قبل الرندر</h3>
      </div>

      {preview.reasoning ? (
        <p className="text-xs leading-relaxed text-fg-muted">{preview.reasoning}</p>
      ) : null}

      {preview.thumbnails.length > 0 ? (
        <div className="flex gap-2 overflow-x-auto pb-1">
          {preview.thumbnails.map((t, i) => (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              key={i}
              src={mediaUrl(t)}
              alt={`مشهد ${i + 1}`}
              className="h-24 w-auto flex-none rounded-md border border-border object-cover"
            />
          ))}
        </div>
      ) : null}

      <ol className="space-y-1">
        {preview.outline.map((o, i) => (
          <li key={o.segment_id} className="flex gap-2 text-xs text-fg">
            <span className="text-accent font-mono flex-none">
              {i === 0 ? "هوك" : `${i + 1}.`}
            </span>
            <span className="text-fg-muted font-mono flex-none">
              {fmt(o.start)}–{fmt(o.end)}
            </span>
            <span className="truncate">{o.text}</span>
          </li>
        ))}
      </ol>

      <div className="flex items-center gap-2">
        <span className="text-xs text-fg-muted">الطول:</span>
        {LENGTHS.map((l) => (
          <button
            key={l.label}
            type="button"
            onClick={() => setLength(l.value)}
            className={`rounded-md px-2 py-1 text-xs border ${
              length === l.value
                ? "border-accent bg-accent/20 text-fg"
                : "border-border text-fg-muted hover:text-fg"
            }`}
          >
            {l.label}
          </button>
        ))}
      </div>

      {error ? <p className="text-xs text-red-400">{error}</p> : null}

      <div className="flex gap-2">
        <button
          type="button"
          disabled={busy}
          onClick={() => act(false)}
          className="rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-bg disabled:opacity-50"
        >
          {busy ? "…" : "اعتمد وارندر 🎬"}
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => act(true)}
          className="rounded-lg border border-border px-4 py-2 text-sm text-fg-muted hover:text-fg disabled:opacity-50"
        >
          خطّة تانية 🔁
        </button>
      </div>
    </div>
  );
}
