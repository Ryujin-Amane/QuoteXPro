from __future__ import annotations

from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import QuoteRender


class RenderCacheRepository(Protocol):
    async def get(
        self,
        chat_id: int,
        anchor_message_id: int,
        content_hash: str,
        kind: str,
    ) -> bytes | None:
        ...

    async def set(
        self,
        *,
        chat_id: int,
        anchor_message_id: int,
        content_hash: str,
        kind: str,
        webp: bytes,
    ) -> None:
        ...


class PostgresRenderCacheRepository:
    """Stores and retrieves rendered quote bytes in the quote_renders table."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def get(
        self,
        chat_id: int,
        anchor_message_id: int,
        content_hash: str,
        kind: str,
    ) -> bytes | None:
        async with self._session_factory() as session:
            stmt = (
                select(QuoteRender.webp)
                .where(
                    QuoteRender.chat_id == chat_id,
                    QuoteRender.anchor_message_id == anchor_message_id,
                    QuoteRender.content_hash == content_hash,
                    QuoteRender.kind == kind,
                )
                .order_by(QuoteRender.id.desc())
                .limit(1)
            )
            res = await session.execute(stmt)
            return res.scalar_one_or_none()

    async def set(
        self,
        *,
        chat_id: int,
        anchor_message_id: int,
        content_hash: str,
        kind: str,
        webp: bytes,
    ) -> None:
        async with self._session_factory() as session:
            row = QuoteRender(
                chat_id=chat_id,
                anchor_message_id=anchor_message_id,
                content_hash=content_hash,
                kind=kind,
                webp=webp,
                created_at=datetime.now(UTC),
            )
            session.add(row)
            await session.commit()
