from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import Role
from app.modules.auth.deps import AuthContext, require_role
from app.modules.competitor.schemas import CompetitorAnalysisResult, CompetitorAnalyzeRequest
from app.modules.competitor.service import CompetitorService
from app.providers.llm.gateway import get_llm_gateway

router = APIRouter(prefix="/projects/{project_id}/competitors", tags=["competitors"])


@router.post("/analyze", response_model=CompetitorAnalysisResult)
async def analyze(
    project_id: str,
    data: CompetitorAnalyzeRequest,
    ctx: AuthContext = Depends(require_role(Role.EDITOR)),
    db: AsyncSession = Depends(get_db),
):
    result = await CompetitorService(db, get_llm_gateway()).analyze(
        ctx.workspace_id, project_id, data.competitors, data.fetch_sites, data.provider,
    )
    return CompetitorAnalysisResult(**result)
