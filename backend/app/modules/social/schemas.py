from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class SocialGenerateRequest(BaseModel):
    platform: str = Field(examples=["instagram", "tiktok", "linkedin", "facebook", "x", "threads"])
    topic: str = Field(min_length=1, max_length=400)
    tone: str = Field(default="friendly")
    count: int = Field(default=3, ge=1, le=6)
    language: str = Field(default="auto", max_length=20)
    provider: Optional[str] = None


class SocialPostOut(BaseModel):
    id: str
    platform: str
    topic: Optional[str]
    hook: Optional[str]
    caption: str
    hashtags: List[str]
    cta: Optional[str]
    image_prompt: Optional[str]
    status: str

    class Config:
        from_attributes = True
