"""MoviePy composition adapter.

Migrated and generalized from the prototype's build_video_with_captions. Assembles
a background + timed caption overlays + audio into a video at any target size, so
one voiceover renders into many platform formats. MoviePy/FFmpeg are imported
lazily and FFmpeg is bound at call time (Windows-friendly, from the prototype).
"""
from __future__ import annotations

import os
from typing import List, Optional, Tuple

from app.core.errors import ConfigurationError, ProviderError
from app.core.logging import get_logger
from app.modules.video.captioning import group_into_phrases
from app.providers.video.captions import render_caption

logger = get_logger(__name__)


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
        background_color=(15, 23, 42),
        captions_enabled: bool = True,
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

            if background_image and os.path.exists(background_image):
                bg = ImageClip(background_image).with_duration(duration).resized((width, height))
            else:
                bg = ColorClip(size=(width, height), color=list(background_color), duration=duration)

            clips = [bg]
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
                output_path, fps=fps, codec="libx264", audio_codec="aac", logger="bar"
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
