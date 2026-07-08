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
    ) -> str:
        """Burn animated captions (+ optional effects) onto an EXISTING video,
        keeping its own audio. Powers the 'upload a teacher's clip' flow.

        effects: any of {"zoom"} — a slow cinematic punch-in. Captions are always
        applied when `words` is non-empty.
        """
        _bind_ffmpeg()
        try:
            from moviepy import CompositeVideoClip, ImageClip, VideoFileClip  # noqa: F401
        except ImportError as exc:
            raise ConfigurationError("moviepy is not installed. Run: pip install moviepy") from exc

        effects = effects or []
        try:
            base = VideoFileClip(source_path)
            source_audio = base.audio
            width, height = base.w, base.h
            if width > max_width:  # cap resolution so the encode stays quick
                scale = max_width / width
                base = base.resized((round(width * scale), round(height * scale)))
                width, height = base.w, base.h
            duration = base.duration
            out_fps = fps or int(round(base.fps or 24))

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
            video.write_videofile(
                output_path, fps=out_fps, codec="libx264", audio_codec="aac",
                logger=_make_logger(on_progress),
            )
            base.close()
            return output_path
        except (ConfigurationError, ProviderError):
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("caption_video failed")
            raise ProviderError(f"Video captioning failed: {exc}") from exc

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
            video.write_videofile(
                output_path, fps=fps, codec="libx264", audio_codec="aac",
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
