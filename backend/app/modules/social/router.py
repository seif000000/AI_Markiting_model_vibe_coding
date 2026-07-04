from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import Role
from app.modules.auth.deps import AuthContext, get_current_context, require_role
from app.modules.social.prompts import SUPPORTED_PLATFORMS
from app.modules.social.schemas import SocialGenerateRequest, SocialPostOut
from app.modules.social.service import SocialService
from app.providers.llm.gateway import get_llm_gateway

router = APIRouter(prefix="/projects/{project_id}/social", tags=["social"])


@router.get("/platforms")
async def platforms():
    return {"platforms": SUPPORTED_PLATFORMS}


@router.post("/generate", response_model=List[SocialPostOut])
async def generate(
    project_id: str,
    data: SocialGenerateRequest,
    ctx: AuthContext = Depends(require_role(Role.EDITOR)),
    db: AsyncSession = Depends(get_db),
):
    return await SocialService(db, get_llm_gateway()).generate(
        ctx.workspace_id, project_id, data.platform, data.topic,
        data.tone, data.count, data.language, data.provider,
    )


@router.get("/posts", response_model=List[SocialPostOut])
async def list_posts(
    project_id: str,
    platform: Optional[str] = None,
    ctx: AuthContext = Depends(get_current_context),
    db: AsyncSession = Depends(get_db),
):
    return await SocialService(db, get_llm_gateway()).list(ctx.workspace_id, project_id, platform)
