from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import decode_token
from app.modules.auth.deps import AuthContext, get_current_context
from app.modules.auth.schemas import (
    AuthResult,
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    TokenPair,
    UserOut,
)
from app.modules.auth.service import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=AuthResult, status_code=201)
async def register(data: RegisterRequest, db: AsyncSession = Depends(get_db)):
    return await AuthService(db).register(data)


@router.post("/login", response_model=AuthResult)
async def login(data: LoginRequest, db: AsyncSession = Depends(get_db)):
    return await AuthService(db).login(data.email, data.password)


@router.post("/token", response_model=TokenPair)
async def token(
    form: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
):
    """OAuth2 password flow — lets the Swagger 'Authorize' button work."""
    result = await AuthService(db).login(form.username, form.password)
    return result.tokens


@router.post("/refresh", response_model=TokenPair)
async def refresh(data: RefreshRequest, db: AsyncSession = Depends(get_db)):
    from app.infrastructure.repositories.workspace_repo import MembershipRepository

    payload = decode_token(data.refresh_token, expected_type="refresh")
    user_id = payload.get("sub")
    # Re-scope to the user's first workspace (single-workspace tokens for now).
    memberships = await MembershipRepository(db).list_for_user(user_id)
    workspace_id = memberships[0].workspace_id if memberships else ""
    return await AuthService(db).refresh(user_id, workspace_id)


@router.get("/me", response_model=UserOut)
async def me(ctx: AuthContext = Depends(get_current_context)):
    return UserOut.model_validate(ctx.user)
