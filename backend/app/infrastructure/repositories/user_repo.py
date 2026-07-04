from __future__ import annotations

from typing import Optional

from sqlalchemy import select

from app.infrastructure.models.user import User
from app.infrastructure.repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    model = User

    async def get_by_email(self, email: str) -> Optional[User]:
        return await self._first(select(User).where(User.email == email.lower()))
