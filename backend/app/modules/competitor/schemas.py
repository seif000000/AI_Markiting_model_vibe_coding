from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class CompetitorAnalyzeRequest(BaseModel):
    # Defaults to the project's competitors list; can override here.
    competitors: Optional[List[str]] = None
    fetch_sites: bool = Field(default=True, description="Fetch each competitor homepage for real signals")
    provider: Optional[str] = None


class CompetitorAnalysisResult(BaseModel):
    provider: Optional[str] = None
    fetched: List[dict] = Field(default_factory=list)  # grounded signals per competitor
    analysis: dict = Field(default_factory=dict)        # LLM comparison + opportunities
