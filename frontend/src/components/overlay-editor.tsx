"use client";

import { useEffect, useRef, useState } from "react";
import { ImagePlus, Pause, Play, Trash2, Upload } from "lucide-react";
import { api, mediaUrl, OVERLAY_ANIMATIONS, type OverlayItem } from "@/lib/api";
import { cn } from "@/lib/utils";

export interface OverlayPlaced {
  uid: number;
  file: string;
  name: string;
  url: string;
  start: number;
  end: number;
  x: number;      // centre X, fraction of frame width
  y: number;      // centre Y, fraction of frame height
  width: number;  // display width, fraction of frame width
  scale: number;
  anim: string;
  opacity: number;
  rotate: number;
}
type Placed = OverlayPlaced;

/** CapCut/Premiere-style image & sticker layer: drop stickers onto the video, drag
 *  them where you want, pick an animation, size & timing — then re-render burns them
 *  in. The preview here plays the ALREADY-captioned video so it's WYSIWYG.
 *  Controlled: the placed stickers live in the parent so the unified layers timeline
 *  and this detail editor share one source of truth. */
export function OverlayEditor({
  projectId,
  videoUrl,
  items,
  setItems,
  selected,
  setSelected,
}: {
  projectId: string;
  videoUrl: string;
  items: OverlayPlaced[];
  setItems: React.Dispatch<React.SetStateAction<OverlayPlaced[]>>;
  selected: number | null;
  setSelected: React.Dispatch<React.SetStateAction<number | null>>;
}) {
  const [lib, setLib] = useState<OverlayItem[]>([]);
  const placed = items;
  const setPlaced = setItems;
  const [time, setTime] = useState(0);
  const [dur, setDur] = useState(0.1);
  const [aspect, setAspect] = useState(9 / 16);
  const [playing, setPlaying] = useState(false);
  const [uploading, setUploading] = useState(false);

  const vRef = useRef<HTMLVideoElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const uidRef = useRef(1);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api.listOverlays(projectId).then((r) => setLib(r.overlays)).catch(() => {});
  }, [projectId]);

  // Keep the scrub time in sync with the preview video.
  useEffect(() => {
    const v = vRef.current;
    if (!v) return;
    const onT = () => setTime(v.currentTime || 0);
    const onPlay = () => setPlaying(true);
    const onPause = () => setPlaying(false);
    v.addEventListener("timeupdate", onT);
    v.addEventListener("play", onPlay);
    v.addEventListener("pause", onPause);
    return () => {
      v.removeEventListener("timeupdate", onT);
      v.removeEventListener("play", onPlay);
      v.removeEventListener("pause", onPause);
    };
  }, []);

  function addOverlay(item: OverlayItem) {
    const uid = Math.max(uidRef.current, ...placed.map((p) => p.uid), 0) + 1;
    uidRef.current = uid + 1;
    const start = Math.min(time, Math.max(0, dur - 0.5));
    setPlaced((cur) => [
      ...cur,
      {
        uid, file: item.id, name: item.name, url: item.url,
        start, end: Math.min(dur, start + 2.5),
        x: 0.5, y: 0.3, width: 0.3, scale: 1, anim: "pop", opacity: 1, rotate: 0,
      },
    ]);
    setSelected(uid);
  }

  // Drag a sticker on the preview → update its centre (x,y) fractions.
  function startDrag(e: React.PointerEvent, uid: number) {
    e.preventDefault();
    e.stopPropagation();
    setSelected(uid);
    const move = (ev: PointerEvent) => {
      const st = stageRef.current;
      if (!st) return;
      const r = st.getBoundingClientRect();
      const x = Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width));
      const y = Math.max(0, Math.min(1, (ev.clientY - r.top) / r.height));
      setPlaced((cur) => cur.map((p) => (p.uid === uid ? { ...p, x, y } : p)));
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  }

  function patch(uid: number, p: Partial<Placed>) {
    setPlaced((cur) => cur.map((o) => (o.uid === uid ? { ...o, ...p } : o)));
  }
  function removeOverlay(uid: number) {
    setPlaced((cur) => cur.filter((p) => p.uid !== uid));
    setSelected((s) => (s === uid ? null : s));
  }

  function seek(t: number) {
    const v = vRef.current;
    if (v) v.currentTime = Math.max(0, Math.min(dur, t));
    setTime(t);
  }
  function togglePlay() {
    const v = vRef.current;
    if (!v) return;
    if (v.paused) v.play().catch(() => {});
    else v.pause();
  }

  async function onUploadFile(f: File | null) {
    if (!f) return;
    setUploading(true);
    try {
      const form = new FormData();
      form.append("file", f);
      const item = await api.uploadOverlay(projectId, form);
      setLib((cur) => [...cur, item]);
    } catch {
      /* ignore */
    } finally {
      setUploading(false);
    }
  }

  const sel = placed.find((p) => p.uid === selected) || null;
  const fmt = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  const visible = placed.filter((p) => time >= p.start - 0.05 && time <= p.end + 0.05);

  return (
    <div className="space-y-3" dir="rtl">
      <div className="flex items-center justify-between">
        <span className="flex items-center gap-1.5 text-sm font-medium text-fg">
          <ImagePlus className="h-4 w-4 text-accent" /> صور ومؤثرات بصرية (Stickers)
        </span>
        <button
          type="button"
          onClick={() => fileRef.current?.click()}
          className="flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs text-fg-muted hover:text-fg"
        >
          <Upload className="h-3 w-3" /> {uploading ? "بيرفع…" : "ارفع صورة"}
        </button>
        <input
          ref={fileRef}
          type="file"
          accept="image/*,.png,.webp,.jpg,.jpeg,.gif"
          className="hidden"
          onChange={(e) => onUploadFile(e.target.files?.[0] ?? null)}
        />
      </div>

      {/* WYSIWYG preview: the captioned video + draggable stickers on top */}
      <div className="mx-auto w-full max-w-[280px]">
        <div
          ref={stageRef}
          className="relative overflow-hidden rounded-lg border border-border bg-black"
          style={{ aspectRatio: String(aspect) }}
        >
          <video
            ref={vRef}
            src={mediaUrl(videoUrl)}
            className="absolute inset-0 h-full w-full object-contain"
            muted
            playsInline
            onLoadedMetadata={(e) => {
              const v = e.currentTarget;
              if (v.videoWidth && v.videoHeight) setAspect(v.videoWidth / v.videoHeight);
              setDur(v.duration || 0.1);
            }}
          />
          {visible.map((p) => (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              key={p.uid}
              src={mediaUrl(p.url)}
              alt={p.name}
              draggable={false}
              onPointerDown={(e) => startDrag(e, p.uid)}
              className={cn(
                "absolute cursor-grab select-none active:cursor-grabbing",
                p.uid === selected ? "outline outline-2 outline-accent" : "",
              )}
              style={{
                left: `${p.x * 100}%`,
                top: `${p.y * 100}%`,
                width: `${p.width * p.scale * 100}%`,
                transform: `translate(-50%, -50%) rotate(${p.rotate}deg)`,
                opacity: p.opacity,
              }}
            />
          ))}
        </div>

        {/* transport + scrubber */}
        <div className="mt-2 flex items-center gap-2">
          <button
            type="button"
            onClick={togglePlay}
            className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-border text-fg-muted hover:text-fg"
          >
            {playing ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
          </button>
          <input
            type="range"
            min={0}
            max={dur}
            step={0.05}
            value={time}
            onChange={(e) => seek(Number(e.target.value))}
            className="flex-1"
          />
          <span className="w-10 text-left text-[10px] text-fg-faint">{fmt(time)}</span>
        </div>
      </div>

      {/* library palette */}
      <div className="flex flex-wrap gap-2">
        {lib.map((item) => (
          <button
            type="button"
            key={item.id}
            onClick={() => addOverlay(item)}
            title={`${item.name} — دوس للإضافة عند الوقت الحالي`}
            className="flex h-12 w-12 items-center justify-center rounded-md border border-border bg-bg-subtle p-1 hover:border-accent/60"
          >
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={mediaUrl(item.url)} alt={item.name} className="max-h-full max-w-full object-contain" />
          </button>
        ))}
        {lib.length === 0 && <span className="text-xs text-fg-faint">لسه المكتبة بتحمّل…</span>}
      </div>

      {/* selected-sticker controls */}
      {sel ? (
        <div className="space-y-2 rounded-md border border-border p-3 text-xs">
          <div className="flex items-center gap-2">
            <span className="font-medium text-fg">{sel.name}</span>
            <button
              type="button"
              onClick={() => removeOverlay(sel.uid)}
              className="mr-auto flex items-center gap-1 text-fg-faint hover:text-red-500"
            >
              <Trash2 className="h-3.5 w-3.5" /> حذف
            </button>
          </div>
          <div className="grid grid-cols-2 gap-x-4 gap-y-2">
            <label className="flex items-center gap-2">
              <span className="w-14 shrink-0 text-fg-muted">الحركة</span>
              <select
                value={sel.anim}
                onChange={(e) => patch(sel.uid, { anim: e.target.value })}
                className="flex-1 rounded border border-border bg-bg px-1.5 py-1 text-fg"
              >
                {OVERLAY_ANIMATIONS.map((a) => (
                  <option key={a.value} value={a.value}>{a.label}</option>
                ))}
              </select>
            </label>
            <label className="flex items-center gap-2">
              <span className="w-14 shrink-0 text-fg-muted">الحجم</span>
              <input
                type="range" min={0.08} max={1} step={0.02} value={sel.width}
                onChange={(e) => patch(sel.uid, { width: Number(e.target.value) })}
                className="flex-1"
              />
            </label>
            <label className="flex items-center gap-2">
              <span className="w-14 shrink-0 text-fg-muted">الشفافية</span>
              <input
                type="range" min={0.1} max={1} step={0.05} value={sel.opacity}
                onChange={(e) => patch(sel.uid, { opacity: Number(e.target.value) })}
                className="flex-1"
              />
            </label>
            <label className="flex items-center gap-2">
              <span className="w-14 shrink-0 text-fg-muted">تدوير</span>
              <input
                type="range" min={-180} max={180} step={5} value={sel.rotate}
                onChange={(e) => patch(sel.uid, { rotate: Number(e.target.value) })}
                className="flex-1"
              />
            </label>
          </div>
          <div className="flex items-center gap-2 pt-1">
            <span className="text-fg-muted">التوقيت:</span>
            <button
              type="button"
              onClick={() => patch(sel.uid, { start: Math.min(time, sel.end - 0.2) })}
              className="rounded border border-border px-2 py-0.5 hover:border-accent"
            >
              بداية = الآن ({sel.start.toFixed(1)}s)
            </button>
            <button
              type="button"
              onClick={() => patch(sel.uid, { end: Math.max(time, sel.start + 0.2) })}
              className="rounded border border-border px-2 py-0.5 hover:border-accent"
            >
              نهاية = الآن ({sel.end.toFixed(1)}s)
            </button>
          </div>
          <p className="text-[11px] text-fg-faint">اسحب الاستيكر على الفيديو عشان تحرّكه.</p>
        </div>
      ) : (
        <p className="text-[11px] leading-relaxed text-fg-faint">
          دوس على أي استيكر عشان يتحط على الفيديو عند الوقت الحالي، بعدين اسحبه لمكانه واختار الحركة.
          حرّك شريط التشغيل عشان تظبط بداية/نهاية ظهوره.
        </p>
      )}
    </div>
  );
}
