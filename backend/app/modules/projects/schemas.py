from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    website_url: Optional[str] = Field(default=None, max_length=500)
    description: str = Field(default="", max_length=5000)
    industry: Optional[str] = Field(default=None, max_length=255)
    country: Optional[str] = Field(default=None, max_length=120)
    target_audience: Optional[str] = Field(default=None, max_length=2000)
    competitors: List[str] = Field(default_factory=list)


class ProjectUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=255)
    website_url: Optional[str] = Field(default=None, max_length=500)
    description: Optional[str] = Field(default=None, max_length=5000)
    industry: Optional[str] = Field(default=None, max_length=255)
    country: Optional[str] = Field(default=None, max_length=120)
    target_audience: Optional[str] = Field(default=None, max_length=2000)
    competitors: Optional[List[str]] = None


class ProjectOut(BaseModel):
    id: str
    name: str
    website_url: Optional[str]
    description: str
    industry: Optional[str]
    country: Optional[str]
    target_audience: Optional[str]
    competitors: List[str]

    class Config:
        from_attributes = True
