from __future__ import annotations

from typing import List, Optional

from sqlalchemy import select

from app.core.security import Role
from app.infrastructure.models.membership import Membership
from app.infrastructure.models.workspace import Workspace
from app.infrastructure.repositories.base import BaseRepository


class WorkspaceRepository(BaseRepository[Workspace]):
    model = Workspace

    async def get_by_slug(self, slug: str) -> Optional[Workspace]:
        return await self._first(select(Workspace).where(Workspace.slug == slug))


class MembershipRepository(BaseRepository[Membership]):
    model = Membership

    async def get(self, user_id: str, workspace_id: str) -> Optional[Membership]:  # type: ignore[override]
        stmt = select(Membership).where(
            Membership.user_id == user_id,
            Membership.workspace_id == workspace_id,
        )
        return await self._first(stmt)

    async def list_for_user(self, user_id: str) -> List[Membership]:
        return await self._all(select(Membership).where(Membership.user_id == user_id))

    async def role_for(self, user_id: str, workspace_id: str) -> Optional[Role]:
        m = await self.get(user_id, workspace_id)
        return Role(m.role) if m else None
