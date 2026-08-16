from __future__ import annotations

from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class CaptionOptions(BaseModel):
    enabled: bool = True
    words_per_phrase: int = Field(default=3, ge=1, le=8)
    style: str = Field(default="modern_dark", examples=["modern_dark", "bold_yellow", "clean_white"])


class VideoRecipe(BaseModel):
    """Declarative render recipe. Today: script → voiceover → captioned video in
    one or more formats. Uploaded-footage editing (silence/filler cut, tracking)
    reuses the same recipe with additional fields in the next iteration."""

    script: str = Field(min_length=1, max_length=8000, description="The script (spoken lines + optional cues)")
    clean_script: bool = Field(default=True, description="Use the LLM to extract only spoken text for TTS")
    voice_id: str = Field(default="ar-EG-ShakirNeural")
    language: str = Field(default="ar", max_length=10)
    captions: CaptionOptions = Field(default_factory=CaptionOptions)
    formats: List[str] = Field(default_factory=lambda: ["9:16"], description="e.g. 9:16, 1:1, 16:9 or aliases reel/square/youtube")
    fps: int = Field(default=20, ge=12, le=60)
    background_color: Optional[List[int]] = Field(default=None, description="[r,g,b]")


class CaptionLine(BaseModel):
    text: str = Field(default="", max_length=300)
    start: float = Field(ge=0)
    end: float = Field(ge=0)


class SfxCue(BaseModel):
    """One sound-effect placed on the timeline."""
    file: str = Field(max_length=200, description="Library file id (from GET /video/sfx)")
    start: float = Field(ge=0, description="When it fires, seconds from the video start")
    volume: float = Field(default=1.0, ge=0, le=4, description="Gain multiplier (1.0 = original)")


class OverlayCue(BaseModel):
    """One animated image/sticker placed on the timeline. x/y/width are fractions of
    the frame (0..1) so a placement survives any output size."""
    file: str = Field(max_length=200, description="Library image id (from GET /video/overlays)")
    start: float = Field(ge=0, description="When it appears, seconds from the video start")
    end: float = Field(ge=0, description="When it disappears")
    x: float = Field(default=0.5, ge=-0.5, le=1.5, description="Centre X (fraction of width)")
    y: float = Field(default=0.28, ge=-0.5, le=1.5, description="Centre Y (fraction of height)")
    width: float = Field(default=0.32, gt=0, le=1.5, description="Display width (fraction of frame width)")
    scale: float = Field(default=1.0, gt=0, le=6, description="Extra size multiplier")
    anim: str = Field(default="pop", max_length=20, description="pop|fade|slide-up|slide-down|slide-left|slide-right|shake|bounce|none")
    opacity: float = Field(default=1.0, ge=0, le=1)
    rotate: float = Field(default=0.0, ge=-180, le=180)


class RecaptionRequest(BaseModel):
    """Edited caption lines + placed sound effects + image overlays to re-render onto
    the original video."""
    captions: List[CaptionLine] = Field(min_length=1, max_length=400)
    sfx: List[SfxCue] = Field(default_factory=list, max_length=200)
    overlays: List[OverlayCue] = Field(default_factory=list, max_length=100)
    # Optional effect-set override (e.g. the AI Director's smart_zoom). When null we
    # keep whatever was chosen at upload; when provided it replaces the effect set.
    effects: Optional[List[str]] = Field(default=None, max_length=10)


class DirectorGoal(BaseModel):
    """One-line creative brief for the AI Director + optional length hint (seconds)."""
    goal: str = ""
    length_hint: Optional[int] = None


class ApprovePlanRequest(BaseModel):
    """Approve (or regenerate) the AI Director's proposed plan before the full render."""
    length_hint: Optional[int] = None
    regenerate: bool = False


class TimelineRenderRequest(BaseModel):
    """The full edited montage timeline (base + tracks + clips) to render into the final
    video. Loosely typed on purpose — the server's timeline.normalize() clamps/validates
    every field, so the browser editor can send the whole project structure as-is."""
    timeline: dict = Field(description="The edited timeline: {version, duration, base, tracks[]}")


class VideoJobOut(BaseModel):
    id: str
    project_id: str
    status: str
    progress: int = 0
    stage: Optional[str] = None
    error: Optional[str] = None
    recipe: dict
    voiceover_text: Optional[str] = None
    outputs: Optional[list] = None
    audio_url: Optional[str] = None
    # Editable caption lines (auto-segmented, or the user's edits) for the UI editor.
    captions: Optional[list] = None

    class Config:
        from_attributes = True


class VideoSourceOut(BaseModel):
    """One uploaded source video, understood once (Task 10). `layers_ok` is derived
    from `understanding["layers_ok"]` by the router — we never serialize the whole
    (large) understanding artifact over the wire."""

    id: str
    project_id: str
    status: str
    stage: Optional[str] = None
    progress: int = 0
    error: Optional[str] = None
    duration: float
    goal: str = ""
    layers_ok: Dict[str, bool] = Field(default_factory=dict)

    class Config:
        from_attributes = True


class VideoOutputOut(VideoJobOut):
    """One planned/rendered output (full montage or reel) for a source."""

    kind: str
    title: Optional[str] = None
    hook_text: Optional[str] = None
    plan_reason: Optional[str] = None
