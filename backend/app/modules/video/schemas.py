from __future__ import annotations

from typing import List, Optional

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

    class Config:
        from_attributes = True
