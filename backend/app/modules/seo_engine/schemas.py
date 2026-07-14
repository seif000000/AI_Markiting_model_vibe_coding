from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class ConfigUpdate(BaseModel):
    """Everything the user can tune on the autopilot. All optional — partial update."""
    enabled: Optional[bool] = None
    interval_hours: Optional[int] = Field(default=None, ge=1, le=720)
    target_url: Optional[str] = None
    max_pages: Optional[int] = Field(default=None, ge=1, le=50)
    keywords: Optional[List[str]] = Field(default=None, max_length=100)
    geo_queries: Optional[List[str]] = Field(default=None, max_length=50)
    auto_content: Optional[bool] = None


class ConfigOut(BaseModel):
    id: str
    project_id: str
    enabled: bool
    interval_hours: int
    target_url: Optional[str] = None
    max_pages: int
    keywords: List[str] = Field(default_factory=list)
    geo_queries: List[str] = Field(default_factory=list)
    auto_content: bool
    status: str
    last_run_at: Optional[datetime] = None
    next_run_at: Optional[datetime] = None
    last_run_id: Optional[str] = None

    class Config:
        from_attributes = True


class RunOut(BaseModel):
    id: str
    project_id: str
    trigger: str
    status: str
    progress: int
    stage: Optional[str] = None
    error: Optional[str] = None
    overall_score: Optional[float] = None
    geo_score: Optional[float] = None
    report: Optional[dict] = None
    created_at: datetime

    class Config:
        from_attributes = True


class RunSummaryOut(BaseModel):
    """Lightweight list item — omits the heavy `report` blob."""
    id: str
    trigger: str
    status: str
    progress: int
    stage: Optional[str] = None
    overall_score: Optional[float] = None
    geo_score: Optional[float] = None
    created_at: datetime

    class Config:
        from_attributes = True


class TrendPoint(BaseModel):
    at: datetime
    overall_score: Optional[float] = None
    geo_score: Optional[float] = None


class TrendsOut(BaseModel):
    points: List[TrendPoint] = Field(default_factory=list)
    keyword_series: dict = Field(default_factory=dict)  # {keyword: [{at, score}]}
    latest: Optional[RunOut] = None
