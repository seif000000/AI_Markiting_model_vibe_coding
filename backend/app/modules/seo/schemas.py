from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class KeywordResearchRequest(BaseModel):
    seeds: List[str] = Field(default_factory=list)
    count: int = Field(default=8, ge=1, le=20)
    use_latest_crawl: bool = True  # feed analyzer content as context if available
    provider: Optional[str] = None


class KeywordClusterOut(BaseModel):
    id: str
    topic: str
    intent: str
    keywords: List[str]
    suggested_title: Optional[str] = None
    priority: int

    class Config:
        from_attributes = True


class ContentGapRequest(BaseModel):
    use_latest_crawl: bool = True
    provider: Optional[str] = None


class MetaRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=300)
    count: int = Field(default=3, ge=1, le=10)
    provider: Optional[str] = None


class FaqRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=300)
    count: int = Field(default=6, ge=1, le=15)
    provider: Optional[str] = None


class SchemaRequest(BaseModel):
    schema_type: str = Field(examples=["Organization", "FAQPage", "Product"])
    data: dict = Field(default_factory=dict)


class InternalLinkRequest(BaseModel):
    crawl_id: Optional[str] = None  # defaults to latest completed crawl
    include_clusters: bool = True


class GenericSeoResult(BaseModel):
    kind: str
    provider: Optional[str] = None
    data: dict
