from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import Message, QuoteRender

logger = logging.getLogger(__name__)


async def prune_expired_records(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    message_ttl_days: int = 7,
    render_ttl_hours: int = 24,
    batch_size: int = 500,
) -> tuple[int, int]:
    """
    Prune expired messages and render cache rows in bounded batches
    so Neon never holds long locks or bloats storage.
    """
    now = datetime.now(UTC)
    msg_cutoff = now - timedelta(days=message_ttl_days)
    render_cutoff = now - timedelta(hours=render_ttl_hours)

    deleted_msgs = 0
    deleted_renders = 0

    while True:
        async with session_factory() as session:
            id_rows = (
                await session.execute(
                    select(Message.id)
                    .where(Message.date < msg_cutoff)
                    .limit(batch_size)
                )
            ).scalars().all()
            if not id_rows:
                break
            res = await session.execute(delete(Message).where(Message.id.in_(id_rows)))
            await session.commit()
            count = int(res.rowcount or 0)
            deleted_msgs += count
            if count < batch_size:
                break

    while True:
        async with session_factory() as session:
            id_rows = (
                await session.execute(
                    select(QuoteRender.id)
                    .where(QuoteRender.created_at < render_cutoff)
                    .limit(batch_size)
                )
            ).scalars().all()
            if not id_rows:
                break
            res = await session.execute(delete(QuoteRender).where(QuoteRender.id.in_(id_rows)))
            await session.commit()
            count = int(res.rowcount or 0)
            deleted_renders += count
            if count < batch_size:
                break

    return deleted_msgs, deleted_renders


async def retention_loop(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    ttl_days: int,
    interval_sec: int,
    stop_event: asyncio.Event,
) -> None:
    """Hourly retention loop."""
    while not stop_event.is_set():
        try:
            msgs, renders = await prune_expired_records(
                session_factory,
                message_ttl_days=ttl_days,
            )
            if msgs or renders:
                logger.info("Retention pruned %d messages and %d cached renders", msgs, renders)
        except Exception:
            logger.exception("Retention prune cycle failed")

        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop_event.wait(), timeout=interval_sec)
