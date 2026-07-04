from __future__ import annotations

from typing import List

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, NotFoundError
from app.infrastructure.models.project import Project
from app.infrastructure.repositories.project_repo import ProjectRepository
from app.modules.projects.schemas import ProjectCreate, ProjectUpdate


class ProjectService:
    def __init__(self, session: AsyncSession):
        self.repo = ProjectRepository(session)

    async def create(self, workspace_id: str, data: ProjectCreate) -> Project:
        project = Project(
            workspace_id=workspace_id,
            name=data.name,
            website_url=data.website_url,
            description=data.description,
            industry=data.industry,
            country=data.country,
            target_audience=data.target_audience,
            competitors=data.competitors,
        )
        return await self.repo.add(project)

    async def list(self, workspace_id: str) -> List[Project]:
        return await self.repo.list_for_workspace(workspace_id)

    async def get_scoped(self, workspace_id: str, project_id: str) -> Project:
        project = await self.repo.get(project_id)
        if project is None:
            raise NotFoundError("Project not found.")
        if project.workspace_id != workspace_id:
            # Tenant isolation: never leak another workspace's data.
            raise ForbiddenError("This project belongs to another workspace.")
        return project

    async def update(self, workspace_id: str, project_id: str, data: ProjectUpdate) -> Project:
        project = await self.get_scoped(workspace_id, project_id)
        for field, value in data.model_dump(exclude_unset=True).items():
            setattr(project, field, value)
        return await self.repo.add(project)

    async def delete(self, workspace_id: str, project_id: str) -> None:
        project = await self.get_scoped(workspace_id, project_id)
        await self.repo.delete(project)
