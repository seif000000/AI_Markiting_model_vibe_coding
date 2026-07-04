"""FastAPI security dependencies — the bridge from HTTP to identity & RBAC.

`get_current_user`   → resolves the JWT to a User.
`get_current_context`→ resolves the active workspace + the caller's role in it.
`require_role(min)`  → guard factory enforcing a minimum workspace role.
"""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.errors import AuthError, ForbiddenError
from app.core.security import Role, decode_token, role_satisfies
from app.infrastructure.models.user import User
from app.infrastructure.repositories.user_repo import UserRepository
from app.infrastructure.repositories.workspace_repo import MembershipRepository

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.api_v1_prefix}/auth/token", auto_error=False)


@dataclass
class AuthContext:
    user: User
    workspace_id: str
    role: Role


async def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    if not token:
        raise AuthError("Not authenticated.")
    payload = decode_token(token, expected_type="access")
    user_id = payload.get("sub")
    user = await UserRepository(db).get(user_id) if user_id else None
    if not user or not user.is_active:
        raise AuthError("User not found or inactive.")
    return user


async def get_current_context(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> AuthContext:
    payload = decode_token(token, expected_type="access")
    workspace_id = payload.get("ws")
    if not workspace_id:
        raise ForbiddenError("Token is not scoped to a workspace.")
    role = await MembershipRepository(db).role_for(user.id, workspace_id)
    if role is None:
        raise ForbiddenError("You are not a member of this workspace.")
    return AuthContext(user=user, workspace_id=workspace_id, role=role)


def require_role(minimum: Role):
    async def _guard(ctx: AuthContext = Depends(get_current_context)) -> AuthContext:
        if not role_satisfies(ctx.role, minimum):
            raise ForbiddenError(f"Requires at least '{minimum.value}' role.")
        return ctx

    return _guard
