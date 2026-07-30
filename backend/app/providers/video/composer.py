"""MoviePy composition adapter.

Migrated and generalized from the prototype's build_video_with_captions. Assembles
a background + timed caption overlays + audio into a video at any target size, so
one voiceover renders into many platform formats. MoviePy/FFmpeg are imported
lazily and FFmpeg is bound at call time (Windows-friendly, from the prototype).
"""
from __future__ import annotations

import os
from typing import Callable, List, Optional, Tuple

from app.core.errors import ConfigurationError, ProviderError
from app.core.logging import get_logger
from app.modules.video.captioning import group_into_phrases
from app.providers.video.captions import render_caption

logger = get_logger(__name__)

# Cap the caption render frame-rate. Source clips are often 60fps, but MoviePy
# composites every frame in Python (CPU) before encoding, so 60fps costs 2.5x the
# work of 24fps for no visible gain on talking-head footage. Override via env.
_CAPTION_MAX_FPS = int(os.getenv("CAPTION_MAX_FPS", "30"))

# Resolved once: which H.264 encoder this machine has. Prefers NVIDIA GPU
# (h264_nvenc) when ffmpeg supports it — a multi-minute CPU encode becomes seconds —
# and falls back to libx264 (CPU) so the app stays portable to GPU-less machines.
_CODEC: Optional[str] = None

# Quality tiers. "high" is the default for the caption flow (the user asked for the
# best-looking final render); "fast" trades a bit of quality for speed. The knob is
# the CQ/CRF (lower = better/bigger) + encoder preset (slower = better). nvenc AQ
# (spatial/temporal) spends bits where the eye notices — faces, edges, motion.
_QUALITY_NVENC = {
    "high": ["-preset", "p7", "-rc", "vbr", "-cq", "19", "-b:v", "0",
             "-spatial-aq", "1", "-temporal-aq", "1", "-bf", "3"],
    "fast": ["-preset", "p4", "-rc", "vbr", "-cq", "23", "-b:v", "0"],
}
_QUALITY_X264 = {
    "high": ["-preset", "slow", "-crf", "18"],
    "fast": ["-preset", "medium", "-crf", "23"],
}


def _detect_codec() -> str:
    """'h264_nvenc' if this ffmpeg has the NVIDIA encoder, else 'libx264'. Cached.
    Set VIDEO_ENCODER=cpu to force libx264 regardless of GPU."""
    global _CODEC
    if _CODEC is not None:
        return _CODEC
    codec = "libx264"
    if os.getenv("VIDEO_ENCODER", "auto").lower() != "cpu":
        try:
            import subprocess

            exe = os.environ.get("FFMPEG_BINARY", "ffmpeg")
            out = subprocess.run(
                [exe, "-hide_banner", "-encoders"],
                capture_output=True, text=True, timeout=15,
            ).stdout
            if "h264_nvenc" in out:
                codec = "h264_nvenc"
        except Exception:  # noqa: BLE001
            pass
    logger.info("Video encoder: %s (%s)", codec, "GPU" if codec == "h264_nvenc" else "CPU")
    _CODEC = codec
    return codec


def _pick_encoder(quality: str = "fast") -> Tuple[str, List[str]]:
    """Return (codec, extra_ffmpeg_params) for the requested quality tier
    ('high'|'fast'). Call AFTER _bind_ffmpeg so FFMPEG_BINARY is set."""
    q = "high" if str(quality).lower() == "high" else "fast"
    codec = _detect_codec()
    params = (_QUALITY_NVENC if codec == "h264_nvenc" else _QUALITY_X264)[q]
    return codec, list(params)


def _make_logger(on_progress: Optional[Callable[[float], None]]):
    """A proglog logger that reports the render's frame progress as a 0..1 fraction,
    so the UI's progress bar can move during the (slow, CPU-bound) encode."""
    if on_progress is None:
        return "bar"
    try:
        from proglog import ProgressBarLogger

        class _CB(ProgressBarLogger):
            def bars_callback(self, bar, attr, value, old_value=None):
                # write_videofile drives TWO bars: audio chunks then video frames.
                # Only track the video frame bar ('t'/'frame') — otherwise the audio
                # bar races to 100% first and the % visibly jumps backward.
                if attr == "index" and (bar in ("t", "frame") or str(bar).startswith("t")):
                    total = (self.bars.get(bar) or {}).get("total") or 0
                    if total:
                        try:
                            on_progress(min(1.0, value / total))
                        except Exception:  # noqa: BLE001
                            pass

        return _CB()
    except Exception:  # noqa: BLE001
        return "bar"


def _bind_ffmpeg() -> None:
    """Expose a bundled/imageio ffmpeg to MoviePy + Whisper (from the prototype)."""
    # Prefer an ffmpeg.exe next to the old prototype, else imageio-ffmpeg.
    candidates = []
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.abspath(os.path.join(here, "..", "..", ".."))  # backend/
    candidates.append(os.path.join(root, "ffmpeg.exe"))
    for c in candidates:
        if os.path.exists(c):
            os.environ.setdefault("FFMPEG_BINARY", c)
            os.environ["PATH"] = os.path.dirname(c) + os.pathsep + os.environ.get("PATH", "")
            return
    try:
        import imageio_ffmpeg
        os.environ.setdefault("FFMPEG_BINARY", imageio_ffmpeg.get_ffmpeg_exe())
    except Exception:  # noqa: BLE001
        pass  # MoviePy may still find a system ffmpeg


class MoviePyComposer:
    name = "moviepy"

    _VIDEO_EXT = (".mp4", ".mov", ".webm", ".m4v")

    def _cover(self, clip, width: int, height: int):
        """Scale a clip to fully cover (width,height), then centre-crop."""
        scale = max(width / clip.w, height / clip.h)
        clip = clip.resized((round(clip.w * scale), round(clip.h * scale)))
        return clip.cropped(x_center=clip.w / 2, y_center=clip.h / 2, width=width, height=height)

    def _build_background_sequence(self, paths: List[str], width: int, height: int, duration: float):
        """Chain b-roll clips/photos to cover `duration`, cover-fitted to the frame."""
        from moviepy import ColorClip, CompositeVideoClip, ImageClip, VideoFileClip

        usable = [p for p in paths if p and os.path.exists(p)]
        if not usable:
            return ColorClip(size=(width, height), color=(15, 23, 42), duration=duration)

        slice_len = max(1.0, duration / len(usable))
        segments = []
        t = 0.0
        for i, path in enumerate(usable):
            seg_len = min(slice_len, duration - t) if i < len(usable) - 1 else max(0.5, duration - t)
            if seg_len <= 0:
                break
            try:
                if path.lower().endswith(self._VIDEO_EXT):
                    raw = VideoFileClip(path, audio=False)
                    src = raw.subclipped(0, min(seg_len, raw.duration)) if raw.duration > seg_len else raw
                    seg = self._cover(src, width, height).with_duration(seg_len)
                else:
                    # Photo — slow Ken Burns zoom for life.
                    img = self._cover(ImageClip(path), width, height).with_duration(seg_len)
                    seg = img.resized(lambda tt: 1 + 0.03 * tt)
                segments.append(seg.with_start(t))
                t += seg_len
            except Exception as exc:  # noqa: BLE001 — one bad clip shouldn't kill the render
                logger.warning("background clip failed (%s): %s", path, exc)
                continue

        if not segments:
            return ColorClip(size=(width, height), color=(15, 23, 42), duration=duration)
        return CompositeVideoClip(segments, size=(width, height)).with_duration(duration)

    @staticmethod
    def extract_audio(video_path: str, audio_out: str) -> str:
        """Pull the audio track out of an uploaded video so Whisper can transcribe it."""
        _bind_ffmpeg()
        try:
            from moviepy import VideoFileClip
        except ImportError as exc:
            raise ConfigurationError("moviepy is not installed. Run: pip install moviepy") from exc
        clip = VideoFileClip(video_path)
        try:
            if clip.audio is None:
                raise ProviderError("The uploaded video has no audio track to caption.")
            os.makedirs(os.path.dirname(audio_out) or ".", exist_ok=True)
            clip.audio.write_audiofile(audio_out, logger=None)
        finally:
            clip.close()
        return audio_out

    def caption_video(
        self,
        source_path: str,
        words: List[dict],
        output_path: str,
        *,
        caption_style: str = "modern_dark",
        words_per_phrase: int = 3,
        effects: Optional[List[str]] = None,
        fps: Optional[int] = None,
        max_width: int = 1080,
        on_progress: Optional[Callable[[float], None]] = None,
        phrases: Optional[List[dict]] = None,
        reframe: bool = False,
        reframe_size: Optional[Tuple[int, int]] = None,
        orientation: str = "auto",
        quality: str = "high",
        punch_in: float = 1.0,
        grade: bool = False,
        fx: Optional[dict] = None,
    ) -> str:
        """Burn animated captions (+ optional effects) onto an EXISTING video,
        keeping its own audio. Powers the 'upload a teacher's clip' flow.

        effects: any of {"zoom", "smart"} — "zoom" is a slow cinematic push-in;
        "smart" punches in on the audio's emphasis beats (see reframe.py). When
        `reframe` is set, a landscape clip is auto-cropped to a vertical 9:16 window
        that follows the speaker's face (`reframe_size` overrides the 1080x1920
        default). Captions are always applied when `words`/`phrases` is non-empty;
        `phrases` (edited captions) override the auto-segmented ones verbatim.
        """
        _bind_ffmpeg()
        effects = effects or []

        # FAST PATH: burn captions via ffmpeg's subtitles filter (renders in C,
        # encodes on the GPU) instead of MoviePy compositing every frame in Python.
        # Supports 'zoom'/'smart' effects and face-tracked 9:16 reframe, all inside
        # the same single pass. Any other/unknown effect (or a failure) falls back
        # to the proven MoviePy path below (which ignores reframe/smart).
        _FFMPEG_EFFECTS = {"zoom", "smart"}
        if ((words or phrases) and set(effects) <= _FFMPEG_EFFECTS
                and os.getenv("CAPTION_ENGINE", "ffmpeg").lower() != "moviepy"):
            try:
                return self._caption_via_ffmpeg(
                    source_path, words, output_path, phrases=phrases,
                    caption_style=caption_style, words_per_phrase=words_per_phrase,
                    effects=effects, fps=fps, max_width=max_width, on_progress=on_progress,
                    reframe=reframe, reframe_size=reframe_size, orientation=orientation,
                    quality=quality, punch_in=punch_in, grade=grade, fx=fx,
                )
            except Exception as exc:  # noqa: BLE001 — fall back to the proven path
                logger.warning("ffmpeg caption path failed (%s); using MoviePy fallback", exc)

        try:
            from moviepy import CompositeVideoClip, ImageClip, VideoFileClip  # noqa: F401
        except ImportError as exc:
            raise ConfigurationError("moviepy is not installed. Run: pip install moviepy") from exc

        try:
            base = VideoFileClip(source_path)
            source_audio = base.audio
            width, height = base.w, base.h
            if width > max_width:  # cap resolution so the encode stays quick
                scale = max_width / width
                base = base.resized((round(width * scale), round(height * scale)))
                width, height = base.w, base.h
            duration = base.duration
            out_fps = fps or min(_CAPTION_MAX_FPS, int(round(base.fps or 24)))

            layers = []
            if "zoom" in effects:
                zoomed = base.resized(lambda t: 1 + 0.06 * (t / max(0.1, duration))).with_position("center")
                layers.append(zoomed)
            else:
                layers.append(base)

            if words:
                from app.domain.ports.media import WordTiming
                wt = [WordTiming(x["word"], x["start"], x["end"]) for x in words]
                for phrase in group_into_phrases(wt, words_per_phrase):
                    frame = render_caption(phrase["text"], width, height, caption_style)
                    cap = (
                        ImageClip(frame)
                        .with_start(phrase["start"])
                        .with_duration(max(0.1, phrase["end"] - phrase["start"]))
                    )
                    layers.append(cap)

            video = CompositeVideoClip(layers, size=(width, height)).with_duration(duration)
            if source_audio is not None:
                video = video.with_audio(source_audio)
            os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
            codec, enc_params = _pick_encoder(quality)
            video.write_videofile(
                output_path, fps=out_fps, codec=codec, audio_codec="aac",
                ffmpeg_params=enc_params + ["-movflags", "+faststart"],
                logger=_make_logger(on_progress),
            )
            base.close()
            return output_path
        except (ConfigurationError, ProviderError):
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("caption_video failed")
            raise ProviderError(f"Video captioning failed: {exc}") from exc

    def _probe_video(self, path: str) -> Tuple[float, int, int, float]:
        """(duration_s, width, height, fps) parsed from `ffmpeg -i` — no ffprobe needed."""
        import re
        import subprocess

        exe = os.environ.get("FFMPEG_BINARY", "ffmpeg")
        out = subprocess.run([exe, "-hide_banner", "-i", path],
                             capture_output=True, text=True).stderr
        dur = 0.0
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.?\d*)", out)
        if m:
            dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        w = h = 0
        vm = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", out)
        if vm:
            w, h = int(vm.group(1)), int(vm.group(2))
        fps = 24.0
        fm = re.search(r"(\d+(?:\.\d+)?)\s*fps", out)
        if fm:
            fps = float(fm.group(1))
        if not (w and h and dur > 0):
            raise ProviderError("Could not read the uploaded video's size/duration.")
        return dur, w, h, fps

    def _stage_caption_font(self, dest_dir: str) -> Optional[str]:
        """Copy an Arabic-capable TTF into dest_dir as `_capfont.ttf` and return its
        family name, so libass (which has no fontconfig here) can find it via
        `fontsdir=.`. Override with CAPTION_FONT_FILE / CAPTION_FONT_NAME to bundle a
        font in the repo for full portability. Returns None if none found."""
        import shutil

        candidates: List[Tuple[str, str]] = []
        if os.getenv("CAPTION_FONT_FILE"):
            candidates.append((os.getenv("CAPTION_FONT_FILE", ""), os.getenv("CAPTION_FONT_NAME", "Arial")))
        win_fonts = os.path.join(os.getenv("WINDIR", r"C:\Windows"), "Fonts")
        # Segoe UI first: it positions Arabic diacritics/hamza correctly. Arial does
        # NOT (it renders tofu boxes for the hamza of ٲ and for tanwin marks).
        candidates += [
            (os.path.join(win_fonts, "segoeui.ttf"), "Segoe UI"),
            (os.path.join(win_fonts, "tahoma.ttf"), "Tahoma"),
            (os.path.join(win_fonts, "arial.ttf"), "Arial"),
        ]
        dst = os.path.join(dest_dir, "_capfont.ttf")
        for src, name in candidates:
            if src and os.path.exists(src):
                try:
                    shutil.copyfile(src, dst)
                    return name
                except Exception as exc:  # noqa: BLE001
                    logger.warning("caption font staging failed (%s): %s", src, exc)
                    return None
        return None

    @staticmethod
    def _resolve_rotate(orientation: str, source_path: str, rf) -> int:
        """Degrees clockwise to rotate. A manual choice is honoured verbatim;
        'auto' asks the face detector (0 if it can't decide / no model)."""
        o = (orientation or "auto").strip().lower()
        table = {"cw": 90, "right": 90, "90": 90,
                 "ccw": 270, "left": 270, "270": 270,
                 "180": 180, "flip": 180,
                 "none": 0, "0": 0, "": 0}
        if o in table:
            return table[o]
        try:
            return rf.detect_orientation(source_path)
        except Exception:  # noqa: BLE001
            return 0

    def _caption_via_ffmpeg(
        self, source_path: str, words: List[dict], output_path: str, *,
        caption_style: str, words_per_phrase: int, fps: Optional[int],
        max_width: int, on_progress: Optional[Callable[[float], None]],
        effects: Optional[List[str]] = None, phrases: Optional[List[dict]] = None,
        reframe: bool = False, reframe_size: Optional[Tuple[int, int]] = None,
        orientation: str = "auto", quality: str = "high", punch_in: float = 1.0,
        grade: bool = False, fx: Optional[dict] = None,
    ) -> str:
        """Burn captions by handing an ASS file to ffmpeg's subtitles filter. Runs the
        whole render in ffmpeg (C + GPU encode) instead of MoviePy's Python frame loop.
        Supports the 'zoom'/'smart' effects (zoompan), face-tracked 9:16 reframe
        (sendcmd + crop), and orientation fix (transpose) — all in the single pass.

        orientation: 'auto' (detect + fix sideways), 'none', 'cw', 'ccw', '180'.
        quality: 'high' keeps native resolution (up to 1920), a slower encoder preset
        and a light sharpen; 'fast' caps width at `max_width` and trades bits for speed."""
        import subprocess

        from app.domain.ports.media import WordTiming
        from app.providers.video import reframe as rf
        from app.providers.video.subtitles import build_ass

        effects = effects or []
        hq = str(quality).lower() == "high"
        # In HQ we don't want to throw away the source's pixels: allow up to 1920 on the
        # long edge (so a 1920x1080 landscape clip stays 1080p instead of being capped
        # to 1080 *wide* = downscaled). 'fast' honours the caller's cap.
        if hq:
            max_width = max(max_width, int(os.getenv("CAPTION_HQ_MAX_WIDTH", "1920")))
        duration, src_w, src_h, src_fps = self._probe_video(source_path)
        out_fps = fps or min(_CAPTION_MAX_FPS, int(round(src_fps or 24)))

        out_dir = os.path.dirname(os.path.abspath(output_path)) or "."
        os.makedirs(out_dir, exist_ok=True)

        # --- Orientation: stand the footage upright BEFORE anything else. ---
        # A manual choice wins; 'auto' asks the face detector which way is up (so
        # sideways phone clips with a stripped rotation flag come out right even
        # without reframe). Applied as a transpose at the very front of the chain.
        rotate = self._resolve_rotate(orientation, source_path, rf)
        pre_chain: List[str] = []  # filters that run BEFORE captions (rotate/crop/scale/pan)
        if rotate:
            pre_chain.append(rf._ROT_FFMPEG[rotate])
        # dimensions AFTER rotation (90/270 swap w/h)
        rot_w, rot_h = (src_h, src_w) if rotate in (90, 270) else (src_w, src_h)

        # --- Plan the geometry: face-tracked 9:16 reframe, or a plain scaled copy ---
        # `width`/`height` are the OUTPUT frame (also what captions are laid out for).
        if reframe:
            ow, oh = reframe_size or (1080, 1920)
            ow, oh = (ow // 2) * 2, (oh // 2) * 2
            width, height = ow, oh
            plan = None
            try:
                track = rf.track_faces(source_path, rotate=rotate)
                if track:
                    tw, th, tdur, samples = track
                    plan = rf.build_pan_sendcmd(tw, th, ow, oh, duration or tdur, samples)
            except Exception as exc:  # noqa: BLE001 — reframe is best-effort
                logger.warning("reframe planning failed (%s); using centred crop", exc)
            if plan:
                cw, ch, cmds = plan
                cmd_name = f"_pan_{os.path.splitext(os.path.basename(output_path))[0]}.txt"
                with open(os.path.join(out_dir, cmd_name), "w", encoding="utf-8") as fh:
                    fh.write(cmds)
                pre_chain.append(f"sendcmd=f={cmd_name}")
                pre_chain.append(
                    f"crop=w={cw}:h={ch}:x='(in_w-{cw})/2':y='(in_h-{ch})/2'"
                )
                pre_chain.append(f"scale={ow}:{oh}:out_range=tv")
            else:
                # source already ~target aspect (or no model): cover-crop centred
                pre_chain.append(
                    f"scale={ow}:{oh}:force_original_aspect_ratio=increase:out_range=tv"
                )
                pre_chain.append(f"crop={ow}:{oh}")
        else:
            width, height = rot_w, rot_h
            if width > max_width:  # cap resolution; keep even dims for H.264
                scale = max_width / width
                width, height = round(width * scale), round(height * scale)
            width, height = (width // 2) * 2, (height // 2) * 2
            # Base punch-in: crop into the speaker so they FILL the 9:16 frame (a
            # zoomed-out talking head with dead space is the #1 "not professional" tell),
            # biased so the face lands in the upper third. Done as crop+scale — exact and
            # predictable (zoompan's z under-zooms) — with emphasis pulses riding on top.
            bz = float(punch_in) if punch_in and punch_in > 1.0 else 1.0
            if bz > 1.0:
                pre_chain.append(
                    f"crop=w=trunc(iw/{bz:.4f}/2)*2:h=trunc(ih/{bz:.4f}/2)*2"
                    f":x=(iw-iw/{bz:.4f})/2:y=ih*0.52-ih/{bz:.4f}/2"
                )
            # out_range=tv forces standard limited-range output; phone footage is often
            # full-range (yuvj420p) which some browsers refuse to play frames for.
            pre_chain.append(f"scale={width}:{height}:out_range=tv")
        # Stage an Arabic-capable font INTO out_dir so libass renders Arabic correctly.
        # The bundled ffmpeg has no fontconfig, so without this it falls back to a font
        # missing some Arabic glyphs (tofu boxes). Copied into cwd => fontsdir='.' with
        # no path colon to escape.
        font_family = self._stage_caption_font(out_dir)

        if phrases:  # user-edited captions: burn exactly as given (fixed timings)
            phrases = [
                {"text": str(p.get("text", "")), "start": float(p["start"]), "end": float(p["end"])}
                for p in phrases if str(p.get("text", "")).strip()
            ]
        else:
            wt = [WordTiming(x["word"], x["start"], x["end"]) for x in words]
            phrases = group_into_phrases(wt, words_per_phrase)  # smart segmenter (keeps per-word timings)
        animate = os.getenv("CAPTION_ANIM", "1") not in ("0", "false", "False")
        ass = build_ass(phrases, width, height, caption_style,
                        font=font_family or "Arial", animate=animate)

        ass_name = f"_cap_{os.path.splitext(os.path.basename(output_path))[0]}.ass"
        ass_path = os.path.join(out_dir, ass_name)
        with open(ass_path, "w", encoding="utf-8") as fh:
            fh.write(ass)

        codec, enc_params = _pick_encoder(quality)
        # Run with cwd=out_dir and bare names: a Windows drive-letter colon in the path
        # breaks the subtitles filter's argument parser otherwise.
        sub_opt = ass_name + (":fontsdir=." if font_family else "")
        # Chain order: [reframe/scale pre-chain] -> fps -> [zoom/smart pulses] -> captions.
        chain = list(pre_chain) + [f"fps={out_fps}"]
        want_zoom = "zoom" in effects
        want_smart = "smart" in effects
        if want_zoom or want_smart:
            beats = []
            if want_smart:
                try:
                    beats = rf.find_emphasis_beats(source_path, duration)
                except Exception as exc:  # noqa: BLE001 — effects are best-effort
                    logger.warning("emphasis analysis failed (%s); skipping smart zoom", exc)
            # Slow full-clip push-in ("zoom") + a punch-in on each emphasis beat ("smart"),
            # riding on top of the base punch-in framing. zoompan → a clean cinematic pulse.
            zexpr = rf.zoom_expr(beats, float(out_fps), base_ramp=want_zoom, duration=duration)
            if zexpr:
                chain.append(
                    f"zoompan=z='{zexpr}'"
                    f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                    f":d=1:s={width}x{height}:fps={out_fps}"
                )
        if grade:
            # Cinematic pop: lift contrast + saturation and add a gentle vignette so the
            # footage reads as "graded", not raw phone video. Before captions → text stays clean.
            chain.append("eq=contrast=1.08:saturation=1.17:brightness=0.02,vignette=PI/5")
        # --- Motion FX (all folded into this single pass — no extra encode): beat-timed
        # camera shake + glitch, and scene-cut blur transitions. Deliberately SPARSE: a
        # 20-yr editor uses these as rare accents on the biggest moments, not every beat.
        # Applied BEFORE subtitles so the captions never shake/blur with the footage.
        fxd = fx or {}
        shake_beats = [float(t) for t in (fxd.get("shake_beats") or [])]
        if shake_beats:
            # sum of narrow gaussians → amplitude is ~0 except right on a beat; a padded
            # crop then jitters by that amplitude so no black edge is ever revealed.
            amp = "+".join(
                f"{float(fxd.get('shake_px', 9)):.1f}*exp(-pow((t-{t:.3f})/0.12,2))"
                for t in shake_beats)
            m = 24
            chain.append(f"pad=iw+{2 * m}:ih+{2 * m}:{m}:{m}")
            chain.append(
                f"crop={width}:{height}:x='{m}+({amp})*sin(78*t)':y='{m}+({amp})*cos(71*t)'")
        glitch_beats = [float(t) for t in (fxd.get("glitch_beats") or [])]
        if glitch_beats:
            en = "+".join(f"between(t,{max(0.0, t - 0.08):.3f},{t + 0.08:.3f})" for t in glitch_beats)
            sh = int(fxd.get("glitch_px", 11))
            chain.append(f"rgbashift=rh={sh}:bh=-{sh}:enable='{en}'")
        blur_cuts = [float(t) for t in (fxd.get("blur_cuts") or [])]
        if blur_cuts:
            en = "+".join(f"between(t,{max(0.0, t - 0.10):.3f},{t + 0.10:.3f})" for t in blur_cuts)
            chain.append(f"gblur=sigma={float(fxd.get('blur_sigma', 16)):.1f}:enable='{en}'")
        # HQ: a light luma-only unsharp restores the crispness lost to scaling/rescaling
        # (reframe upscales the crop; zoompan resamples). Kept mild so it never rings.
        if hq:
            chain.append(os.getenv("CAPTION_HQ_SHARPEN", "unsharp=5:5:0.5:5:5:0.0"))
        # Progress bar — a thin fill along the bottom edge that tracks playback. Subtle,
        # always-on polish (reels/Shorts convention). Drawn last so it sits above the grade
        # but below the caption box (which lives ~10% up), so they never collide.
        if fxd.get("progress_bar"):
            pbh = max(6, round(height * 0.010))
            col = str(fxd.get("progress_color", "0xFACC15"))
            d0 = max(0.1, duration)
            chain.append(f"drawbox=x=0:y=ih-{pbh}:w=iw:h={pbh}:color=black@0.28:t=fill")
            chain.append(
                f"drawbox=x=0:y=ih-{pbh}:w='iw*min(t/{d0:.3f},1)':h={pbh}:color={col}@0.95:t=fill")
        chain.append(f"subtitles={sub_opt}")
        vf = ",".join(chain)
        exe = os.environ.get("FFMPEG_BINARY", "ffmpeg")
        cmd = [
            exe, "-hide_banner", "-y", "-i", os.path.abspath(source_path),
            "-vf", vf, "-c:v", codec, *enc_params, "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k" if hq else "128k",
            # +faststart moves the moov index to the front so browsers can play/seek
            # immediately instead of waiting for the whole file to download.
            "-movflags", "+faststart",
            "-progress", "pipe:1", "-nostats", os.path.abspath(output_path),
        ]
        proc = subprocess.Popen(
            cmd, cwd=out_dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1,
        )
        try:
            for line in proc.stdout or []:
                if on_progress and duration and line.startswith(("out_time_us=", "out_time_ms=")):
                    try:  # both fields report microseconds in modern ffmpeg
                        us = int(line.split("=", 1)[1])
                        on_progress(min(1.0, (us / 1e6) / duration))
                    except Exception:  # noqa: BLE001
                        pass
        finally:
            proc.wait()
        if proc.returncode != 0:
            raise ProviderError(f"ffmpeg caption burn exited with code {proc.returncode}")
        for tmp in (ass_path, os.path.join(out_dir, f"_pan_{os.path.splitext(os.path.basename(output_path))[0]}.txt")):
            try:
                os.remove(tmp)
            except OSError:
                pass
        if on_progress:
            on_progress(1.0)
        logger.info("caption_video: ffmpeg fast path (%s) -> %s", codec, output_path)
        return output_path

    def insert_broll(self, video_path: str, cues: List[dict], output_path: str, *, quality: str = "high") -> str:
        """Cut relevant stock footage OVER the speaker for short windows (b-roll cutaways),
        keeping the speaker's audio underneath — the "external footage" a real editor adds.

        cues: [{path, start (s), end (s)}]. Each clip is cover-scaled to the 9:16 frame and
        shown only during [start, end] via overlay's `enable`. Best-effort — on any ffmpeg
        failure (or no cues) the original video is returned, so b-roll can never break a render."""
        _bind_ffmpeg()
        dur, w, h, fps = self._probe_video(video_path)
        cues = [c for c in (cues or [])
                if c.get("path") and os.path.exists(c["path"])
                and float(c.get("end", 0)) - float(c.get("start", 0)) >= 0.4][:4]
        if not cues or not (w and h):
            return video_path
        exe = os.environ.get("FFMPEG_BINARY", "ffmpeg")
        ofps = int(round(fps or 24)) or 24
        inputs = ["-i", os.path.abspath(video_path)]
        parts: List[str] = []
        last = "[0:v]"
        for i, c in enumerate(cues, start=1):
            inputs += ["-i", os.path.abspath(c["path"])]
            s = max(0.0, float(c["start"]))
            e = min(float(dur or c["end"]), float(c["end"]))
            # cover-scale the clip to the frame and restart its clock at the window start,
            # so during [s,e] it plays from its own beginning; overlay `enable` gates it.
            # Ken Burns (Remotion rule #6): every cutaway gets a slow push-in (1→1.08) plus
            # a gentle pan (alternating direction per clip) so stock footage never sits static.
            kb = max(1, int((e - s) * ofps))
            pan = 0.02 if (i % 2) else -0.02
            zexpr = f"min(1.0+0.08*on/{kb},1.08)"
            xexpr = f"iw/2-(iw/zoom/2)+({pan})*iw*on/{kb}"
            yexpr = "ih/2-(ih/zoom/2)"
            parts.append(
                f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
                f"fps={ofps},zoompan=z='{zexpr}':x='{xexpr}':y='{yexpr}':d=1:s={w}x{h}:fps={ofps},"
                f"setpts=PTS-STARTPTS+{s:.3f}/TB[b{i}]")
            out = f"[v{i}]"
            parts.append(f"{last}[b{i}]overlay=enable='between(t,{s:.3f},{e:.3f})':eof_action=pass{out}")
            last = out
        filtergraph = ";".join(parts)
        os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
        codec, enc = _pick_encoder(quality)
        cmd = [exe, "-hide_banner", "-y", *inputs,
               "-filter_complex", filtergraph,
               "-map", last, "-map", "0:a?", "-c:a", "copy",
               "-c:v", codec, *enc, "-pix_fmt", "yuv420p",
               "-movflags", "+faststart", os.path.abspath(output_path)]
        import subprocess
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            logger.warning("insert_broll failed (%s); keeping video without b-roll\n%s",
                           proc.returncode, (proc.stderr or "")[-900:])
            return video_path
        logger.info("insert_broll: %d cutaway(s) -> %s", len(cues), output_path)
        return output_path

    def mix_sfx(self, video_path: str, cues: List[dict], output_path: str) -> str:
        """Mix timeline sound effects into a rendered video's audio. A cheap 2nd pass:
        the video stream is COPIED (captions/effects untouched, no re-encode) and only
        the audio is rebuilt — original voice + each SFX delayed to its start time and
        scaled by its volume, summed with amix (normalize off so the voice stays full).

        cues: list of {path, start (s), volume}. Best-effort — on any ffmpeg failure we
        keep the un-mixed video so a bad cue can't lose the whole render."""
        _bind_ffmpeg()
        cues = [c for c in (cues or []) if c.get("path") and os.path.exists(c["path"])][:60]
        if not cues:
            return video_path
        exe = os.environ.get("FFMPEG_BINARY", "ffmpeg")
        inputs = ["-i", os.path.abspath(video_path)]
        parts, labels = [], []
        for i, c in enumerate(cues, start=1):
            inputs += ["-i", os.path.abspath(c["path"])]
            delay_ms = max(0, int(round(float(c.get("start", 0.0)) * 1000)))
            vol = max(0.0, min(4.0, float(c.get("volume", 1.0))))
            parts.append(f"[{i}:a]adelay={delay_ms}:all=1,volume={vol:.2f}[s{i}]")
            labels.append(f"[s{i}]")
        # [0:a] = original voice; sum everything, keep the video's length.
        mix = (f"[0:a]{''.join(labels)}amix=inputs={len(cues) + 1}"
               f":duration=first:dropout_transition=0:normalize=0[aout]")
        filtergraph = ";".join(parts + [mix])
        os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
        cmd = [
            exe, "-hide_banner", "-y", *inputs,
            "-filter_complex", filtergraph,
            "-map", "0:v", "-c:v", "copy",
            "-map", "[aout]", "-c:a", "aac", "-b:a", "160k",
            "-movflags", "+faststart", os.path.abspath(output_path),
        ]
        import subprocess
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            logger.warning("mix_sfx failed (%s); keeping un-mixed video\n%s",
                           proc.returncode, (proc.stderr or "")[-800:])
            return video_path
        logger.info("mix_sfx: %d effect(s) -> %s", len(cues), output_path)
        return output_path

    def mix_music(
        self, video_path: str, music_path: str, output_path: str, *,
        gain_db: float = -19.0, target_lufs: float = -14.0,
    ) -> str:
        """Lay a background-music bed under a rendered video and master the mix.

        Professional touch, all in one cheap audio-only pass (video stream COPIED):
        • the music loops to cover the clip and sits low (gain_db under the voice);
        • **sidechain ducking** dips the music automatically whenever the speaker
          talks, so the voice is always crystal-clear and the bed swells in the gaps;
        • a final **loudnorm** masters the whole mix to `target_lufs` (‑14 LUFS = the
          social-media standard) so the export isn't the quiet ‑17 LUFS of raw phone
          audio.

        Best-effort: any ffmpeg failure (e.g. the clip has no audio track) keeps the
        original video, so music can never lose the render.
        """
        _bind_ffmpeg()
        if not music_path or not os.path.exists(music_path):
            return video_path
        exe = os.environ.get("FFMPEG_BINARY", "ffmpeg")
        # `-stream_loop -1` on the music input repeats it to outlast any video length;
        # `duration=first` then trims the mix back to the video's length.
        filtergraph = (
            "[0:a]asplit=2[voc][key];"
            f"[1:a]volume={gain_db:.1f}dB,afade=t=in:d=1.5[mus];"
            "[mus][key]sidechaincompress=threshold=0.03:ratio=8:attack=5:release=320[duck];"
            "[voc][duck]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[mix];"
            f"[mix]loudnorm=I={target_lufs:.1f}:TP=-1.5:LRA=11[aout]"
        )
        os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
        cmd = [
            exe, "-hide_banner", "-y",
            "-i", os.path.abspath(video_path),
            "-stream_loop", "-1", "-i", os.path.abspath(music_path),
            "-filter_complex", filtergraph,
            "-map", "0:v", "-c:v", "copy",
            "-map", "[aout]", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            "-movflags", "+faststart", os.path.abspath(output_path),
        ]
        import subprocess
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            logger.warning("mix_music failed (%s); keeping un-scored video\n%s",
                           proc.returncode, (proc.stderr or "")[-800:])
            return video_path
        logger.info("mix_music: bed mixed + mastered to %.1f LUFS -> %s", target_lufs, output_path)
        return output_path

    def render(
        self,
        audio_path: str,
        words: List[dict],
        output_path: str,
        size: Tuple[int, int],
        *,
        fps: int = 20,
        words_per_phrase: int = 3,
        caption_style: str = "modern_dark",
        background_image: Optional[str] = None,
        background_clips: Optional[List[str]] = None,
        background_color=(15, 23, 42),
        captions_enabled: bool = True,
        on_progress: Optional[Callable[[float], None]] = None,
    ) -> str:
        _bind_ffmpeg()
        try:
            from moviepy import (  # lazy
                AudioFileClip, ColorClip, CompositeVideoClip, ImageClip,
            )
        except ImportError as exc:
            raise ConfigurationError("moviepy is not installed. Run: pip install moviepy") from exc

        width, height = size
        try:
            audio = AudioFileClip(audio_path)
            duration = audio.duration

            if background_clips:
                # Real b-roll (Pexels): sequence clips to fill the timeline, with a
                # dark scrim on top so the captions stay readable.
                bg = self._build_background_sequence(background_clips, width, height, duration)
            elif background_image and os.path.exists(background_image):
                bg = ImageClip(background_image).with_duration(duration).resized((width, height))
            else:
                bg = ColorClip(size=(width, height), color=list(background_color), duration=duration)

            clips = [bg]
            if background_clips:
                scrim = ColorClip(size=(width, height), color=(0, 0, 0)).with_duration(duration).with_opacity(0.40)
                clips.append(scrim)
            if captions_enabled and words:
                # Rebuild WordTiming-like objects for grouping.
                from app.domain.ports.media import WordTiming
                wt = [WordTiming(w["word"], w["start"], w["end"]) for w in words]
                for phrase in group_into_phrases(wt, words_per_phrase):
                    frame = render_caption(phrase["text"], width, height, caption_style)
                    clip = (
                        ImageClip(frame)
                        .with_start(phrase["start"])
                        .with_duration(max(0.1, phrase["end"] - phrase["start"]))
                    )
                    clips.append(clip)

            video = CompositeVideoClip(clips).with_audio(audio)
            os.makedirs(os.path.dirname(output_path), exist_ok=True)
            codec, enc_params = _pick_encoder()
            video.write_videofile(
                output_path, fps=fps, codec=codec, audio_codec="aac",
                ffmpeg_params=enc_params + ["-movflags", "+faststart"],
                logger=_make_logger(on_progress),
            )
            audio.close()
            for c in clips:
                try:
                    c.close()
                except Exception:  # noqa: BLE001
                    pass
            return output_path
        except ConfigurationError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("MoviePy render failed")
            raise ProviderError(f"Video composition failed: {exc}") from exc
