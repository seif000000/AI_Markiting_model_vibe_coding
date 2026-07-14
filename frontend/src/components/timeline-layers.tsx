"use client";

import { useEffect, useRef, useState } from "react";
import { Captions, ImagePlus, Music } from "lucide-react";
import { cn } from "@/lib/utils";
import type { CaptionLine } from "@/lib/api";
import type { OverlayPlaced } from "@/components/overlay-editor";
import type { SfxPlaced } from "@/components/sfx-timeline";

/** One horizontal lane (label gutter + track) with the shared playhead drawn on it.
 *  Hoisted to module scope so it isn't re-created every render. */
function Lane({
  icon, label, playhead, total, children,
}: {
  icon: React.ReactNode;
  label: string;
  playhead: number;
  total: number;
  children: React.ReactNode;
}) {
  return (
    <div className="flex items-stretch gap-2">
      <div className="flex w-20 shrink-0 items-center gap-1 text-[11px] text-fg-muted">
        {icon} {label}
      </div>
      <div className="relative h-9 flex-1 overflow-hidden rounded-md border border-border bg-bg-subtle">
        {children}
        <div
          className="pointer-events-none absolute inset-y-0 z-20 w-0.5 bg-accent"
          style={{ right: `${(playhead / total) * 100}%` }}
        />
      </div>
    </div>
  );
}

/** The unified, CapCut/Premiere-style multi-layer timeline: captions, stickers and
 *  sound-FX stacked as lanes on ONE time axis with a shared playhead. Sticker and SFX
 *  clips can be dragged (and stickers resized) in time here; the panels below handle
 *  the per-clip detail (position, animation, volume). Single source of truth lives in
 *  the parent, so this and the panels never diverge. */
export function TimelineLayers({
  duration,
  videoRef,
  captions,
  overlays,
  setOverlays,
  overlaySelected,
  setOverlaySelected,
  sfx,
  setSfx,
}: {
  duration: number;
  videoRef: React.RefObject<HTMLVideoElement | null>;
  captions: CaptionLine[];
  overlays: OverlayPlaced[];
  setOverlays: React.Dispatch<React.SetStateAction<OverlayPlaced[]>>;
  overlaySelected: number | null;
  setOverlaySelected: React.Dispatch<React.SetStateAction<number | null>>;
  sfx: SfxPlaced[];
  setSfx: React.Dispatch<React.SetStateAction<SfxPlaced[]>>;
}) {
  const [playhead, setPlayhead] = useState(0);
  const areaRef = useRef<HTMLDivElement>(null);
  const total = Math.max(0.1, duration || 0.1);

  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    const on = () => setPlayhead(v.currentTime || 0);
    v.addEventListener("timeupdate", on);
    return () => v.removeEventListener("timeupdate", on);
  }, [videoRef]);

  function timeFromX(clientX: number): number {
    const el = areaRef.current;
    if (!el) return 0;
    const r = el.getBoundingClientRect();
    return Math.max(0, Math.min(1, (clientX - r.left) / r.width)) * total;
  }

  function seek(clientX: number) {
    const t = timeFromX(clientX);
    setPlayhead(t);
    if (videoRef.current) videoRef.current.currentTime = t;
  }

  // Generic time-drag: `apply(t)` gets the pointer's time on every move.
  function drag(e: React.PointerEvent, apply: (t: number) => void) {
    e.preventDefault();
    e.stopPropagation();
    const move = (ev: PointerEvent) => apply(timeFromX(ev.clientX));
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  }

  function moveOverlay(uid: number, t: number) {
    setOverlays((cur) =>
      cur.map((p) => {
        if (p.uid !== uid) return p;
        const len = p.end - p.start;
        const start = Math.max(0, Math.min(total - len, t - len / 2));
        return { ...p, start, end: start + len };
      }),
    );
  }
  function resizeOverlay(uid: number, edge: "start" | "end", t: number) {
    setOverlays((cur) =>
      cur.map((p) => {
        if (p.uid !== uid) return p;
        if (edge === "start") return { ...p, start: Math.max(0, Math.min(p.end - 0.2, t)) };
        return { ...p, end: Math.min(total, Math.max(p.start + 0.2, t)) };
      }),
    );
  }
  function moveSfx(uid: number, t: number) {
    setSfx((cur) => cur.map((p) => (p.uid === uid ? { ...p, start: Math.max(0, Math.min(total, t)) } : p)));
  }

  const fmt = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  const pct = (t: number) => `${(t / total) * 100}%`;

  return (
    <div className="space-y-2" dir="rtl">
      <div className="flex items-center justify-between text-sm font-medium text-fg">
        <span>🎞️ الطبقات (Timeline)</span>
        <span className="text-[11px] tabular-nums text-fg-faint">{fmt(playhead)} / {fmt(total)}</span>
      </div>

      {/* ruler / scrubber (click to seek) */}
      <div className="flex items-stretch gap-2">
        <div className="w-20 shrink-0" />
        <div
          ref={areaRef}
          onPointerDown={(e) => seek(e.clientX)}
          className="relative h-5 flex-1 cursor-pointer rounded-md border border-border bg-bg"
        >
          {[0, 0.25, 0.5, 0.75, 1].map((f) => (
            <span
              key={f}
              className="absolute top-0.5 -translate-x-1/2 text-[9px] text-fg-faint"
              style={{ right: `${f * 100}%` }}
            >
              {fmt(f * total)}
            </span>
          ))}
          <div
            className="pointer-events-none absolute inset-y-0 z-20 w-0.5 bg-accent"
            style={{ right: pct(playhead) }}
          />
        </div>
      </div>

      {/* lanes share the ruler's horizontal geometry (same 5rem label gutter) */}
      <Lane icon={<Captions className="h-3 w-3" />} label="كابشن" playhead={playhead} total={total}>
        {captions.map((c, i) => (
          <button
            key={i}
            type="button"
            onPointerDown={() => { if (videoRef.current) videoRef.current.currentTime = c.start; setPlayhead(c.start); }}
            title={c.text}
            className="absolute bottom-1 top-1 rounded bg-slate-500/70 px-1 text-[9px] text-white"
            style={{ right: pct(c.start), width: `max(10px, ${((c.end - c.start) / total) * 100}%)` }}
          >
            <span className="block truncate">{c.text}</span>
          </button>
        ))}
      </Lane>

      <Lane icon={<ImagePlus className="h-3 w-3" />} label="ستيكرز" playhead={playhead} total={total}>
        {overlays.map((p) => (
          <div
            key={p.uid}
            onPointerDown={(e) => { setOverlaySelected(p.uid); drag(e, (t) => moveOverlay(p.uid, t)); }}
            title={`${p.name} — اسحب للتحريك`}
            className={cn(
              "group absolute bottom-1 top-1 flex cursor-grab items-center rounded px-1 text-[9px] text-white active:cursor-grabbing",
              p.uid === overlaySelected ? "bg-accent ring-2 ring-white" : "bg-indigo-500/75",
            )}
            style={{ right: pct(p.start), width: `max(16px, ${((p.end - p.start) / total) * 100}%)` }}
          >
            {/* resize handles (RTL: right handle = start edge, left handle = end edge) */}
            <span
              onPointerDown={(e) => drag(e, (t) => resizeOverlay(p.uid, "start", t))}
              className="absolute right-0 top-0 h-full w-1.5 cursor-ew-resize bg-white/50 opacity-0 group-hover:opacity-100"
            />
            <span
              onPointerDown={(e) => drag(e, (t) => resizeOverlay(p.uid, "end", t))}
              className="absolute left-0 top-0 h-full w-1.5 cursor-ew-resize bg-white/50 opacity-0 group-hover:opacity-100"
            />
            <span className="pointer-events-none block truncate">{p.name}</span>
          </div>
        ))}
      </Lane>

      <Lane icon={<Music className="h-3 w-3" />} label="صوت" playhead={playhead} total={total}>
        {sfx.map((p) => (
          <div
            key={p.uid}
            onPointerDown={(e) => drag(e, (t) => moveSfx(p.uid, t))}
            title={`${p.name} — اسحب للتحريك`}
            className="absolute bottom-1 top-1 flex cursor-grab items-center rounded bg-emerald-500/75 px-1 text-[9px] text-white active:cursor-grabbing"
            style={{ right: pct(p.start), width: `max(16px, ${(Math.max(0.3, p.duration) / total) * 100}%)` }}
          >
            <span className="pointer-events-none block truncate">{p.name}</span>
          </div>
        ))}
      </Lane>

      <p className="text-[11px] leading-relaxed text-fg-faint">
        دوس على المسطرة عشان تنقل مؤشر التشغيل. اسحب الستيكر أو الصوت على خط الزمن عشان تغيّر وقته،
        واسحب حواف الستيكر عشان تطوّل/تقصّر ظهوره.
      </p>
    </div>
  );
}
