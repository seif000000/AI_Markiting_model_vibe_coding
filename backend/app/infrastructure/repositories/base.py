"""Generic async repository.

Services depend on repositories, not on the session or SQL. Swapping the storage
engine (or mocking data in tests) never touches business logic.
"""
from __future__ import annotations

from typing import Generic, List, Optional, Sequence, Type, TypeVar

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import Base

ModelT = TypeVar("ModelT", bound=Base)


class BaseRepository(Generic[ModelT]):
    model: Type[ModelT]

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get(self, id_: str) -> Optional[ModelT]:
        return await self.session.get(self.model, id_)

    async def list(self, limit: int = 100, offset: int = 0) -> Sequence[ModelT]:
        stmt = select(self.model).limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        return result.scalars().all()

    async def add(self, entity: ModelT) -> ModelT:
        self.session.add(entity)
        await self.session.flush()
        await self.session.refresh(entity)
        return entity

    async def delete(self, entity: ModelT) -> None:
        await self.session.delete(entity)
        await self.session.flush()

    async def _first(self, stmt) -> Optional[ModelT]:
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def _all(self, stmt) -> List[ModelT]:
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
