from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import Role
from app.modules.auth.deps import AuthContext, get_current_context, require_role
from app.modules.projects.schemas import ProjectCreate, ProjectOut, ProjectUpdate
from app.modules.projects.service import ProjectService

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("", response_model=ProjectOut, status_code=201)
async def create_project(
    data: ProjectCreate,
    ctx: AuthContext = Depends(require_role(Role.EDITOR)),
    db: AsyncSession = Depends(get_db),
):
    return await ProjectService(db).create(ctx.workspace_id, data)


@router.get("", response_model=List[ProjectOut])
async def list_projects(
    ctx: AuthContext = Depends(get_current_context),
    db: AsyncSession = Depends(get_db),
):
    return await ProjectService(db).list(ctx.workspace_id)


@router.get("/{project_id}", response_model=ProjectOut)
async def get_project(
    project_id: str,
    ctx: AuthContext = Depends(get_current_context),
    db: AsyncSession = Depends(get_db),
):
    return await ProjectService(db).get_scoped(ctx.workspace_id, project_id)


@router.patch("/{project_id}", response_model=ProjectOut)
async def update_project(
    project_id: str,
    data: ProjectUpdate,
    ctx: AuthContext = Depends(require_role(Role.EDITOR)),
    db: AsyncSession = Depends(get_db),
):
    return await ProjectService(db).update(ctx.workspace_id, project_id, data)


@router.delete("/{project_id}", status_code=204)
async def delete_project(
    project_id: str,
    ctx: AuthContext = Depends(require_role(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    await ProjectService(db).delete(ctx.workspace_id, project_id)
