from __future__ import annotations

from collections import OrderedDict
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
    """Stores and retrieves rendered quote bytes with an in-memory LRU in front of Postgres."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession], max_mem: int = 128) -> None:
        self._session_factory = session_factory
        self._max_mem = max_mem
        self._mem: OrderedDict[tuple[int, int, str, str], bytes] = OrderedDict()

    def _put_mem(self, key: tuple[int, int, str, str], data: bytes) -> None:
        self._mem[key] = data
        self._mem.move_to_end(key)
        while len(self._mem) > self._max_mem:
            self._mem.popitem(last=False)

    async def get(
        self,
        chat_id: int,
        anchor_message_id: int,
        content_hash: str,
        kind: str,
    ) -> bytes | None:
        key = (chat_id, anchor_message_id, content_hash, kind)
        if key in self._mem:
            self._mem.move_to_end(key)
            return self._mem[key]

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
            data = res.scalar_one_or_none()
            if data is not None:
                self._put_mem(key, data)
            return data

    async def set(
        self,
        *,
        chat_id: int,
        anchor_message_id: int,
        content_hash: str,
        kind: str,
        webp: bytes,
    ) -> None:
        self._put_mem((chat_id, anchor_message_id, content_hash, kind), webp)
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
