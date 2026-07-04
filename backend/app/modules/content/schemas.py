from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class ContentType(str, Enum):
    ARTICLE = "article"
    LANDING_PAGE = "landing_page"
    PRODUCT_DESCRIPTION = "product_description"
    FAQ = "faq"
    NEWSLETTER = "newsletter"
    EMAIL = "email"
    AD_COPY = "ad_copy"
    SOCIAL_POST = "social_post"


class Tone(str, Enum):
    PROFESSIONAL = "professional"
    CASUAL = "casual"
    FRIENDLY = "friendly"
    BOLD = "bold"
    LUXURY = "luxury"
    EGYPTIAN_ARABIC = "egyptian_arabic"


class ContentGenerateRequest(BaseModel):
    content_type: ContentType = ContentType.ARTICLE
    topic: str = Field(min_length=1, max_length=500)
    tone: Tone = Tone.PROFESSIONAL
    language: str = Field(default="en", max_length=20)
    extra_instructions: Optional[str] = Field(default=None, max_length=2000)
    provider: Optional[str] = Field(default=None, description="Override the LLM provider")


class ContentGenerateResponse(BaseModel):
    content: str
    provider: str
    model: str
    total_tokens: Optional[int] = None
