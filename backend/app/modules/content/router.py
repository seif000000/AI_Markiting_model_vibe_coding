from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import Role
from app.modules.auth.deps import AuthContext, require_role
from app.modules.content.schemas import ContentGenerateRequest, ContentGenerateResponse
from app.modules.content.service import ContentService
from app.modules.projects.service import ProjectService
from app.providers.llm.gateway import get_llm_gateway

router = APIRouter(prefix="/projects/{project_id}/content", tags=["content"])


@router.post("", response_model=ContentGenerateResponse)
async def generate_content(
    project_id: str,
    data: ContentGenerateRequest,
    ctx: AuthContext = Depends(require_role(Role.EDITOR)),
    db: AsyncSession = Depends(get_db),
):
    project = await ProjectService(db).get_scoped(ctx.workspace_id, project_id)
    service = ContentService(get_llm_gateway())
    return await service.generate(project, data)
