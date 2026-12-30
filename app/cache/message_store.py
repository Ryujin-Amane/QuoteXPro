from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import ChatSettings, Message, QuoteRender, Sender


@dataclass(slots=True)
class ChatStats:
    cached_messages: int
    unique_senders: int
    quotes_generated: int
    oldest_cached_at: datetime | None
    newest_cached_at: datetime | None


async def get_message(
    session: AsyncSession,
    chat_id: int,
    message_id: int,
) -> Message | None:
    """Fetch a single cached message with sender and profile."""
    stmt = (
        select(Message)
        .options(selectinload(Message.sender).selectinload(Sender.profile))
        .where(
            Message.chat_id == chat_id,
            Message.message_id == message_id,
            Message.deleted_at.is_(None),
        )
    )
    res = await session.execute(stmt)
    return res.scalar_one_or_none()


async def get_reply_chain(
    session: AsyncSession,
    chat_id: int,
    anchor_message_id: int,
    depth: int = 1,
) -> list[Message]:
    """
    Resolve the anchor message and up to `depth` parent reply messages.
    Returns messages in chronological order: [oldest_parent, ..., anchor].
    """
    chain: list[Message] = []
    seen_ids: set[int] = set()
    current_id: int | None = anchor_message_id

    for _ in range(depth + 1):
        if current_id is None or current_id in seen_ids:
            break
        seen_ids.add(current_id)
        msg = await get_message(session, chat_id, current_id)
        if msg is None:
            break
        chain.append(msg)
        current_id = msg.reply_to_message_id

    chain.reverse()
    return chain


async def get_connected_reply_pair(
    session: AsyncSession,
    chat_id: int,
    target_message_id: int,
) -> tuple[Message | None, Message | None]:
    """
    Resolve a connected (parent_message, reply_message) pair from the cached reply graph.
    - If `target` is a reply to a cached parent, returns (parent, target).
    - Otherwise, if a cached non-command message replied to `target`, returns (target, child).
    - Otherwise returns (None, target) (or (None, None) if `target` itself isn't cached).
    """
    target = await get_message(session, chat_id, target_message_id)
    if target is None:
        return None, None

    if target.reply_to_message_id is not None:
        parent = await get_message(session, chat_id, target.reply_to_message_id)
        if parent is not None:
            return parent, target

    child_stmt = (
        select(Message)
        .options(selectinload(Message.sender).selectinload(Sender.profile))
        .where(
            Message.chat_id == chat_id,
            Message.reply_to_message_id == target_message_id,
            Message.deleted_at.is_(None),
            Message.is_command.is_(False),
        )
        .order_by(Message.date.asc(), Message.message_id.asc())
        .limit(1)
    )
    child = (await session.execute(child_stmt)).scalar_one_or_none()
    if child is not None:
        return target, child

    return None, target


async def get_window_messages(
    session: AsyncSession,
    chat_id: int,
    anchor_message_id: int | None,
    count: int,
) -> list[Message]:
    """
    Fetch up to `count` non-command, non-deleted messages ending at `anchor_message_id`
    (or the latest cached messages in the chat if `anchor_message_id` is None).
    Returned in chronological order (oldest -> newest).
    """
    count = max(1, min(count, 15))
    conditions = [
        Message.chat_id == chat_id,
        Message.deleted_at.is_(None),
        Message.is_command.is_(False),
    ]

    if anchor_message_id is not None:
        anchor = await get_message(session, chat_id, anchor_message_id)
        if anchor is None:
            return []
        conditions.append(
            (Message.date < anchor.date)
            | ((Message.date == anchor.date) & (Message.message_id <= anchor.message_id))
        )

    stmt = (
        select(Message)
        .options(selectinload(Message.sender).selectinload(Sender.profile))
        .where(*conditions)
        .order_by(Message.date.desc(), Message.message_id.desc())
        .limit(count)
    )
    res = await session.execute(stmt)
    rows = list(res.scalars().all())
    rows.reverse()
    return rows


async def mark_message_deleted(
    session: AsyncSession,
    chat_id: int,
    message_id: int,
) -> None:
    """Soft-delete a cached message (e.g. channel post deletion)."""
    await session.execute(
        update(Message)
        .where(Message.chat_id == chat_id, Message.message_id == message_id)
        .values(deleted_at=datetime.now(UTC))
    )


async def purge_chat_cache(session: AsyncSession, chat_id: int) -> int:
    """Delete all cached messages and rendered quotes for a chat."""
    await session.execute(delete(QuoteRender).where(QuoteRender.chat_id == chat_id))
    res = await session.execute(delete(Message).where(Message.chat_id == chat_id))
    return int(res.rowcount or 0)


async def get_chat_stats(session: AsyncSession, chat_id: int) -> ChatStats:
    """Compute cache and quote stats for a single chat."""
    agg = await session.execute(
        select(
            func.count(Message.id),
            func.count(func.distinct(Message.sender_id)),
            func.min(Message.date),
            func.max(Message.date),
        ).where(Message.chat_id == chat_id, Message.deleted_at.is_(None))
    )
    total_msgs, unique_senders, oldest, newest = agg.one()

    q_count_res = await session.execute(
        select(ChatSettings.quote_count).where(ChatSettings.chat_id == chat_id)
    )
    quote_count = q_count_res.scalar_one_or_none() or 0

    return ChatStats(
        cached_messages=int(total_msgs or 0),
        unique_senders=int(unique_senders or 0),
        quotes_generated=int(quote_count),
        oldest_cached_at=oldest,
        newest_cached_at=newest,
    )


async def get_global_cached_count(session: AsyncSession) -> int:
    """Total cached non-deleted messages (used by /healthz)."""
    res = await session.execute(
        select(func.count(Message.id)).where(Message.deleted_at.is_(None))
    )
    return int(res.scalar_one() or 0)
