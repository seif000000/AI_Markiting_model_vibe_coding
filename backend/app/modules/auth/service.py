"""Auth application service — pure business logic, no FastAPI, no SQL.

Registration bootstraps a user + their first workspace + an OWNER membership in
one transaction, so every user always has a tenant to work in.
"""
from __future__ import annotations

import re

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AuthError, ConflictError
from app.core.security import (
    Role,
    create_access_token,
    create_refresh_token,
    hash_password,
    verify_password,
)
from app.infrastructure.models.membership import Membership
from app.infrastructure.models.user import User
from app.infrastructure.models.workspace import Workspace
from app.infrastructure.repositories.user_repo import UserRepository
from app.infrastructure.repositories.workspace_repo import (
    MembershipRepository,
    WorkspaceRepository,
)
from app.modules.auth.schemas import (
    AuthResult,
    RegisterRequest,
    TokenPair,
    UserOut,
)


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "workspace"


class AuthService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.users = UserRepository(session)
        self.workspaces = WorkspaceRepository(session)
        self.memberships = MembershipRepository(session)

    async def register(self, data: RegisterRequest) -> AuthResult:
        email = data.email.lower()
        if await self.users.get_by_email(email):
            raise ConflictError("An account with this email already exists.")

        user = await self.users.add(
            User(
                email=email,
                full_name=data.full_name,
                password_hash=hash_password(data.password),
            )
        )

        ws_name = data.workspace_name or (data.full_name or email.split("@")[0]) + "'s workspace"
        base_slug = _slugify(ws_name)
        slug = base_slug
        n = 1
        while await self.workspaces.get_by_slug(slug):
            n += 1
            slug = f"{base_slug}-{n}"

        workspace = await self.workspaces.add(
            Workspace(name=ws_name, slug=slug, owner_id=user.id)
        )
        await self.memberships.add(
            Membership(user_id=user.id, workspace_id=workspace.id, role=Role.OWNER.value)
        )

        return self._build_result(user, workspace.id)

    async def login(self, email: str, password: str) -> AuthResult:
        user = await self.users.get_by_email(email.lower())
        if not user or not verify_password(password, user.password_hash):
            raise AuthError("Incorrect email or password.")
        if not user.is_active:
            raise AuthError("This account is disabled.")

        memberships = await self.memberships.list_for_user(user.id)
        workspace_id = memberships[0].workspace_id if memberships else ""
        return self._build_result(user, workspace_id)

    async def refresh(self, user_id: str, workspace_id: str) -> TokenPair:
        return self._issue_tokens(user_id, workspace_id)

    # ---- helpers ----
    def _issue_tokens(self, user_id: str, workspace_id: str) -> TokenPair:
        access = create_access_token(user_id, extra={"ws": workspace_id})
        refresh = create_refresh_token(user_id)
        return TokenPair(access_token=access, refresh_token=refresh)

    def _build_result(self, user: User, workspace_id: str) -> AuthResult:
        return AuthResult(
            user=UserOut.model_validate(user),
            workspace_id=workspace_id,
            tokens=self._issue_tokens(user.id, workspace_id),
        )
