"use client";

import { useEffect, useRef, useState } from "react";
import { Music, Play, Plus, Trash2, Upload, Volume2 } from "lucide-react";
import { api, mediaUrl, type SfxItem } from "@/lib/api";
import { cn } from "@/lib/utils";

export interface SfxPlaced {
  uid: number;
  file: string;
  name: string;
  start: number;
  volume: number;
  duration: number;
}

/** A CapCut-style sound-effects track: drag clips from the library onto a timeline,
 *  move them, tune volume, then re-render mixes them into the video's audio.
 *  Controlled: the placed clips live in the parent so the unified layers timeline
 *  and this detail editor share one source of truth. */
export function SfxTimeline({
  projectId,
  duration,
  videoRef,
  items,
  setItems,
}: {
  projectId: string;
  duration: number;
  videoRef: React.RefObject<HTMLVideoElement | null>;
  items: SfxPlaced[];
  setItems: React.Dispatch<React.SetStateAction<SfxPlaced[]>>;
}) {
  const [lib, setLib] = useState<SfxItem[]>([]);
  const placed = items;
  const setPlaced = setItems;
  const [selected, setSelected] = useState<number | null>(null);
  const [playhead, setPlayhead] = useState(0);
  const [uploading, setUploading] = useState(false);
  const [dragOver, setDragOver] = useState(false);

  const trackRef = useRef<HTMLDivElement>(null);
  const uidRef = useRef(1);
  const previewRef = useRef<HTMLAudioElement | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const total = Math.max(0.1, duration || 0.1);

  useEffect(() => {
    api.listSfx(projectId).then((r) => setLib(r.sfx)).catch(() => {});
  }, [projectId]);

  // Live playhead from the preview <video>.
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    const on = () => setPlayhead(v.currentTime || 0);
    v.addEventListener("timeupdate", on);
    return () => v.removeEventListener("timeupdate", on);
  }, [videoRef]);

  function preview(item: SfxItem) {
    try {
      previewRef.current?.pause();
    } catch {
      /* ignore */
    }
    const a = new Audio(mediaUrl(item.url));
    a.volume = 0.9;
    previewRef.current = a;
    a.play().catch(() => {});
  }

  function addCue(item: SfxItem, start: number) {
    const s = Math.max(0, Math.min(total, start));
    const uid = Math.max(uidRef.current, ...placed.map((p) => p.uid), 0) + 1;
    uidRef.current = uid + 1;
    setPlaced((cur) => [
      ...cur,
      { uid, file: item.id, name: item.name, start: s, volume: 1, duration: item.duration || 0.4 },
    ]);
    setSelected(uid);
  }

  function timeFromClientX(clientX: number): number {
    const el = trackRef.current;
    if (!el) return 0;
    const r = el.getBoundingClientRect();
    const frac = (clientX - r.left) / r.width;
    return Math.max(0, Math.min(1, frac)) * total;
  }

  function onDrop(e: React.DragEvent) {
    e.preventDefault();
    setDragOver(false);
    const id = e.dataTransfer.getData("text/sfx");
    const item = lib.find((x) => x.id === id);
    if (item) addCue(item, timeFromClientX(e.clientX));
  }

  // Drag a placed clip along the track.
  function startMove(e: React.PointerEvent, uid: number) {
    e.stopPropagation();
    setSelected(uid);
    const move = (ev: PointerEvent) => {
      const t = timeFromClientX(ev.clientX);
      setPlaced((cur) => cur.map((p) => (p.uid === uid ? { ...p, start: t } : p)));
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  }

  // Click empty track → seek the video (and drop the playhead there).
  function seekTo(e: React.PointerEvent) {
    if (e.target !== trackRef.current) return;
    const t = timeFromClientX(e.clientX);
    setPlayhead(t);
    if (videoRef.current) videoRef.current.currentTime = t;
  }

  function removeCue(uid: number) {
    setPlaced((cur) => cur.filter((p) => p.uid !== uid));
    setSelected((s) => (s === uid ? null : s));
  }

  function setVolume(uid: number, volume: number) {
    setPlaced((cur) => cur.map((p) => (p.uid === uid ? { ...p, volume } : p)));
  }

  async function onUploadFile(f: File | null) {
    if (!f) return;
    setUploading(true);
    try {
      const form = new FormData();
      form.append("file", f);
      const item = await api.uploadSfx(projectId, form);
      setLib((cur) => [...cur, item]);
    } catch {
      /* ignore */
    } finally {
      setUploading(false);
    }
  }

  const sel = placed.find((p) => p.uid === selected) || null;
  const fmt = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

  return (
    <div className="space-y-3" dir="rtl">
      <div className="flex items-center justify-between">
        <span className="flex items-center gap-1.5 text-sm font-medium text-fg">
          <Music className="h-4 w-4 text-accent" /> مؤثرات صوتية (Sound FX)
        </span>
        <button
          type="button"
          onClick={() => fileRef.current?.click()}
          className="flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs text-fg-muted hover:text-fg"
        >
          <Upload className="h-3 w-3" /> {uploading ? "بيرفع…" : "ارفع صوت"}
        </button>
        <input
          ref={fileRef}
          type="file"
          accept="audio/*,.wav,.mp3,.m4a,.aac,.ogg"
          className="hidden"
          onChange={(e) => onUploadFile(e.target.files?.[0] ?? null)}
        />
      </div>

      {/* library palette */}
      <div className="flex flex-wrap gap-2">
        {lib.map((item) => (
          <div
            key={item.id}
            draggable
            onDragStart={(e) => e.dataTransfer.setData("text/sfx", item.id)}
            className="group flex cursor-grab items-center gap-1 rounded-md border border-border bg-bg-subtle px-2 py-1 text-xs text-fg-muted active:cursor-grabbing hover:border-accent/60"
            title="اسحبني على الشريط، أو دوس + للإضافة عند المؤشر"
          >
            <button type="button" onClick={() => preview(item)} className="text-fg-faint hover:text-accent">
              <Play className="h-3 w-3" />
            </button>
            <span className="max-w-[120px] truncate">{item.name}</span>
            <button
              type="button"
              onClick={() => addCue(item, playhead)}
              className="text-fg-faint hover:text-accent"
              title="أضف عند مؤشر التشغيل"
            >
              <Plus className="h-3.5 w-3.5" />
            </button>
          </div>
        ))}
        {lib.length === 0 && <span className="text-xs text-fg-faint">لسه المكتبة بتحمّل…</span>}
      </div>

      {/* timeline track */}
      <div
        ref={trackRef}
        onDragOver={(e) => {
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={onDrop}
        onPointerDown={seekTo}
        className={cn(
          "relative h-16 w-full overflow-hidden rounded-lg border bg-bg-subtle",
          dragOver ? "border-accent bg-accent-soft" : "border-border",
        )}
      >
        {/* ruler ticks */}
        {[0, 0.25, 0.5, 0.75, 1].map((f) => (
          <div
            key={f}
            className="absolute top-0 bottom-0 border-l border-border/50"
            style={{ left: `${f * 100}%` }}
          >
            <span className="absolute top-0.5 px-1 text-[9px] text-fg-faint">{fmt(f * total)}</span>
          </div>
        ))}

        {/* playhead */}
        <div
          className="pointer-events-none absolute top-0 bottom-0 z-20 w-0.5 bg-accent"
          style={{ left: `${(playhead / total) * 100}%` }}
        />

        {/* placed clips */}
        {placed.map((p) => (
          <div
            key={p.uid}
            onPointerDown={(e) => startMove(e, p.uid)}
            className={cn(
              "absolute bottom-1 top-6 z-10 flex cursor-grab items-center gap-1 rounded px-1.5 text-[10px] text-white active:cursor-grabbing",
              p.uid === selected ? "ring-2 ring-white" : "",
            )}
            style={{
              left: `${(p.start / total) * 100}%`,
              width: `max(44px, ${(p.duration / total) * 100}%)`,
              background: p.uid === selected ? "var(--accent, #6366f1)" : "rgba(99,102,241,0.75)",
            }}
            title={`${p.name} @ ${p.start.toFixed(1)}s`}
          >
            <span className="truncate">{p.name}</span>
            <button
              type="button"
              onPointerDown={(e) => e.stopPropagation()}
              onClick={() => removeCue(p.uid)}
              className="ml-auto shrink-0 opacity-80 hover:opacity-100"
            >
              <Trash2 className="h-3 w-3" />
            </button>
          </div>
        ))}
      </div>

      {/* selected-clip controls */}
      {sel ? (
        <div className="flex items-center gap-3 rounded-md border border-border px-3 py-2 text-xs">
          <span className="font-medium text-fg">{sel.name}</span>
          <span className="text-fg-faint">@ {sel.start.toFixed(1)}s</span>
          <span className="ml-auto flex items-center gap-2">
            <Volume2 className="h-3.5 w-3.5 text-fg-muted" />
            <input
              type="range"
              min={0}
              max={3}
              step={0.1}
              value={sel.volume}
              onChange={(e) => setVolume(sel.uid, Number(e.target.value))}
              className="w-28"
            />
            <span className="w-8 text-fg-muted">{Math.round(sel.volume * 100)}%</span>
          </span>
        </div>
      ) : (
        <p className="text-[11px] leading-relaxed text-fg-faint">
          اسحب أي مؤثر على الشريط، أو دوس <Plus className="inline h-3 w-3" /> عشان يتحط عند مؤشر التشغيل.
          اسحب المؤثر على الشريط لتحريكه، ودوس عليه عشان تتحكم في مستوى صوته.
        </p>
      )}
    </div>
  );
}
