from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import Role
from app.modules.auth.deps import AuthContext, get_current_context, require_role
from app.modules.seo.schemas import (
    ContentGapRequest,
    FaqRequest,
    GenericSeoResult,
    InternalLinkRequest,
    KeywordClusterOut,
    KeywordResearchRequest,
    MetaRequest,
    SchemaRequest,
)
from app.modules.seo.service import SeoService
from app.providers.llm.gateway import get_llm_gateway

router = APIRouter(prefix="/projects/{project_id}/seo", tags=["seo"])


def _svc(db: AsyncSession) -> SeoService:
    return SeoService(db, get_llm_gateway())


@router.post("/keywords", response_model=List[KeywordClusterOut])
async def research_keywords(
    project_id: str, data: KeywordResearchRequest,
    ctx: AuthContext = Depends(require_role(Role.EDITOR)), db: AsyncSession = Depends(get_db),
):
    return await _svc(db).research_keywords(
        ctx.workspace_id, project_id, data.seeds, data.count, data.use_latest_crawl, data.provider
    )


@router.get("/keywords", response_model=List[KeywordClusterOut])
async def list_keywords(
    project_id: str,
    ctx: AuthContext = Depends(get_current_context), db: AsyncSession = Depends(get_db),
):
    return await _svc(db).list_keywords(ctx.workspace_id, project_id)


@router.post("/gaps", response_model=GenericSeoResult)
async def content_gaps(
    project_id: str, data: ContentGapRequest,
    ctx: AuthContext = Depends(require_role(Role.EDITOR)), db: AsyncSession = Depends(get_db),
):
    asset = await _svc(db).content_gaps(ctx.workspace_id, project_id, data.use_latest_crawl, data.provider)
    return GenericSeoResult(kind=asset.kind, provider=asset.provider, data=asset.data)


@router.post("/meta", response_model=GenericSeoResult)
async def generate_meta(
    project_id: str, data: MetaRequest,
    ctx: AuthContext = Depends(require_role(Role.EDITOR)), db: AsyncSession = Depends(get_db),
):
    asset = await _svc(db).generate_meta(ctx.workspace_id, project_id, data.topic, data.count, data.provider)
    return GenericSeoResult(kind=asset.kind, provider=asset.provider, data=asset.data)


@router.post("/faq", response_model=GenericSeoResult)
async def generate_faq(
    project_id: str, data: FaqRequest,
    ctx: AuthContext = Depends(require_role(Role.EDITOR)), db: AsyncSession = Depends(get_db),
):
    asset = await _svc(db).generate_faq(ctx.workspace_id, project_id, data.topic, data.count, data.provider)
    return GenericSeoResult(kind=asset.kind, provider=asset.provider, data=asset.data)


@router.post("/schema", response_model=GenericSeoResult)
async def generate_schema(
    project_id: str, data: SchemaRequest,
    ctx: AuthContext = Depends(require_role(Role.EDITOR)), db: AsyncSession = Depends(get_db),
):
    asset = await _svc(db).generate_schema(ctx.workspace_id, project_id, data.schema_type, data.data)
    return GenericSeoResult(kind=asset.kind, provider=asset.provider, data=asset.data)


@router.post("/internal-links", response_model=GenericSeoResult)
async def internal_links(
    project_id: str, data: InternalLinkRequest,
    ctx: AuthContext = Depends(require_role(Role.EDITOR)), db: AsyncSession = Depends(get_db),
):
    asset = await _svc(db).internal_links(ctx.workspace_id, project_id, data.crawl_id, data.include_clusters)
    return GenericSeoResult(kind=asset.kind, provider=asset.provider, data=asset.data)
