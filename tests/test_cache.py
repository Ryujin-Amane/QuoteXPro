from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.cache.extractor import ChatSnapshot, MessageSnapshot, SenderSnapshot
from app.cache.message_store import (
    get_chat_stats,
    get_connected_reply_pair,
    get_message,
    get_reply_chain,
    get_window_messages,
    mark_message_deleted,
    purge_chat_cache,
)
from app.cache.retention import prune_expired_records
from app.cache.sender_store import set_sender_opted_out
from app.cache.writer_queue import CacheWriterQueue
from app.db.base import Base


@pytest.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    yield factory
    await engine.dispose()


def _snap(
    chat_id: int,
    msg_id: int,
    text: str,
    *,
    user_id: int = 10,
    reply_to: int | None = None,
    is_command: bool = False,
    dt: datetime | None = None,
) -> MessageSnapshot:
    return MessageSnapshot(
        chat=ChatSnapshot(chat_id=chat_id, type="supergroup", title="Test Group"),
        sender=SenderSnapshot(
            user_id=user_id,
            first_name="User",
            last_name=str(user_id),
            username=f"user{user_id}",
            is_bot=False,
        ),
        sender_name_override=None,
        message_id=msg_id,
        date=dt or datetime.now(UTC),
        text=text,
        reply_to_message_id=reply_to,
        is_command=is_command,
    )


async def test_writer_queue_reply_chain_and_window(session_factory) -> None:
    queue = CacheWriterQueue(session_factory)
    base_dt = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)

    await queue.enqueue(
        [
            _snap(100, 1, "First message", user_id=1, dt=base_dt),
            _snap(100, 2, "Second reply", user_id=2, reply_to=1, dt=base_dt + timedelta(seconds=10)),
            _snap(100, 3, "/q r", user_id=3, reply_to=2, is_command=True, dt=base_dt + timedelta(seconds=20)),
            _snap(100, 4, "Fourth message", user_id=1, dt=base_dt + timedelta(seconds=30)),
        ]
    )
    written = await queue.flush_now()
    assert written == 4

    async with session_factory() as session:
        chain = await get_reply_chain(session, 100, 2, depth=1)
        assert [m.message_id for m in chain] == [1, 2]

        # Connected reply pair works both from child (2 -> (1, 2)) and parent (1 -> (1, 2))
        parent_a, child_a = await get_connected_reply_pair(session, 100, 2)
        assert parent_a is not None and child_a is not None
        assert (parent_a.message_id, child_a.message_id) == (1, 2)

        parent_b, child_b = await get_connected_reply_pair(session, 100, 1)
        assert parent_b is not None and child_b is not None
        assert (parent_b.message_id, child_b.message_id) == (1, 2)

        # Window should skip is_command=True (msg 3)
        window = await get_window_messages(session, 100, 4, count=5)
        assert [m.message_id for m in window] == [1, 2, 4]

        stats = await get_chat_stats(session, 100)
        assert stats.cached_messages == 4
        assert stats.unique_senders == 3


async def test_edited_message_updates_cache(session_factory) -> None:
    queue = CacheWriterQueue(session_factory)
    t0 = datetime(2026, 12, 31, 10, 0, tzinfo=UTC)
    t_edit = t0 + timedelta(seconds=15)

    await queue.enqueue([_snap(300, 10, "original text", user_id=7, dt=t0)])
    await queue.flush_now()

    edited_snap = _snap(300, 10, "edited latest text", user_id=7, dt=t0)
    edited_snap.edited_at = t_edit
    await queue.enqueue([edited_snap])
    await queue.flush_now()

    async with session_factory() as session:
        msg = await get_message(session, 300, 10)
        assert msg is not None
        assert msg.text == "edited latest text"
        assert msg.edited_at is not None


async def test_delete_optout_purge_and_retention(session_factory) -> None:
    queue = CacheWriterQueue(session_factory)
    old_dt = datetime.now(UTC) - timedelta(days=10)
    new_dt = datetime.now(UTC)

    await queue.enqueue(
        [
            _snap(200, 1, "Old message", user_id=5, dt=old_dt),
            _snap(200, 2, "Fresh message", user_id=5, dt=new_dt),
        ]
    )
    await queue.flush_now()

    del_msgs, _ = await prune_expired_records(session_factory, message_ttl_days=7)
    assert del_msgs == 1

    async with session_factory() as session:
        assert await get_message(session, 200, 1) is None
        assert await get_message(session, 200, 2) is not None

        await set_sender_opted_out(session, 5, "User", True)
        await session.commit()

        msg2 = await get_message(session, 200, 2)
        assert msg2 is not None and msg2.sender is not None
        assert msg2.sender.opted_out is True

        await mark_message_deleted(session, 200, 2)
        await session.commit()
        assert await get_message(session, 200, 2) is None

        purged = await purge_chat_cache(session, 200)
        await session.commit()
        assert purged == 1
