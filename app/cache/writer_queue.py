from __future__ import annotations

import asyncio
import contextlib
import logging
from collections import OrderedDict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.cache.extractor import ChatSnapshot, MessageSnapshot, SenderSnapshot
from app.db.models import Chat, ChatSettings, Message, Sender

logger = logging.getLogger(__name__)


class _LRUSet:
    """Small bounded LRU cache to avoid redundant chat/sender upserts."""

    def __init__(self, capacity: int = 2048) -> None:
        self._capacity = capacity
        self._items: OrderedDict[Any, None] = OrderedDict()

    def contains(self, key: Any) -> bool:
        if key in self._items:
            self._items.move_to_end(key)
            return True
        return False

    def add(self, key: Any) -> None:
        self._items[key] = None
        self._items.move_to_end(key)
        while len(self._items) > self._capacity:
            self._items.popitem(last=False)


class CacheWriterQueue:
    """Batched async writer that upserts chats, senders, and messages into Postgres/SQLite."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        flush_interval_sec: float = 1.0,
        batch_size: int = 100,
        default_font: str = "Roboto",
        default_theme: str = "dark",
        default_output_mode: str = "sticker",
    ) -> None:
        self._session_factory = session_factory
        self._flush_interval = flush_interval_sec
        self._batch_size = batch_size
        self._default_font = default_font
        self._default_theme = default_theme
        self._default_output_mode = default_output_mode

        self._pending: list[MessageSnapshot] = []
        self._lock = asyncio.Lock()
        self._flush_lock = asyncio.Lock()
        self._wake_event = asyncio.Event()
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

        self._seen_chats = _LRUSet(capacity=2048)
        self._seen_senders = _LRUSet(capacity=8192)
        self.last_flush_error: str | None = None
        self.total_written: int = 0

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop_event.clear()
            self._task = asyncio.create_task(self._run_loop(), name="cache-writer-loop")

    async def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        if self._task is not None:
            await self._task
        await self.flush_now()

    async def enqueue(self, snapshots: list[MessageSnapshot]) -> None:
        if not snapshots:
            return
        should_wake = False
        async with self._lock:
            self._pending.extend(snapshots)
            if len(self._pending) >= self._batch_size:
                should_wake = True
        if should_wake:
            self._wake_event.set()

    async def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake_event.wait(), timeout=self._flush_interval)
            self._wake_event.clear()
            await self.flush_now()

    async def flush_now(self) -> int:
        async with self._flush_lock:
            async with self._lock:
                if not self._pending:
                    return 0
                batch = self._pending
                self._pending = []

            try:
                written = await self._write_batch(batch)
                self.total_written += written
                self.last_flush_error = None
                return written
            except Exception as exc:
                self.last_flush_error = str(exc)
                logger.exception("Failed to flush %d cached messages", len(batch))
                # Re-queue up to 1000 items so transient DB hiccups don't lose recent history
                async with self._lock:
                    self._pending = (batch + self._pending)[-1000:]
                return 0

    async def _write_batch(self, batch: list[MessageSnapshot]) -> int:
        # Deduplicate messages inside the batch by (chat_id, message_id), keeping latest
        dedup_msgs: dict[tuple[int, int], MessageSnapshot] = {}
        chats_by_id: dict[int, ChatSnapshot] = {}
        senders_by_id: dict[int, SenderSnapshot] = {}

        for snap in batch:
            chats_by_id[snap.chat.chat_id] = snap.chat
            if snap.sender is not None:
                senders_by_id[snap.sender.user_id] = snap.sender
            key = (snap.chat.chat_id, snap.message_id)
            prev = dedup_msgs.get(key)
            is_newer_edit = snap.edited_at is not None and (
                prev is None or prev.edited_at is None or snap.edited_at >= prev.edited_at
            )
            is_direct_over_reply = (
                prev is not None
                and not snap.seen_via_reply
                and prev.seen_via_reply
                and prev.edited_at is None
            )
            if prev is None or is_newer_edit or is_direct_over_reply:
                dedup_msgs[key] = snap

        async with self._session_factory() as session:
            dialect = session.bind.dialect.name if session.bind is not None else "postgresql"
            insert_fn = sqlite_insert if dialect == "sqlite" else pg_insert

            now = datetime.now(UTC)

            # 1. Upsert unseen or updated chats + default chat_settings
            chat_rows = []
            settings_rows = []
            for cid, chat in chats_by_id.items():
                chat_key = (cid, chat.title, chat.type)
                if not self._seen_chats.contains(chat_key):
                    chat_rows.append(
                        {
                            "chat_id": chat.chat_id,
                            "type": chat.type,
                            "title": chat.title,
                            "quote_enabled": True,
                            "added_at": now,
                        }
                    )
                    settings_rows.append(
                        {
                            "chat_id": chat.chat_id,
                            "theme": self._default_theme,
                            "font": self._default_font,
                            "output_mode": self._default_output_mode,
                            "reply_chain_depth": 1,
                            "media_enabled": True,
                            "quote_count": 0,
                        }
                    )

            if chat_rows:
                stmt = insert_fn(Chat).values(chat_rows)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["chat_id"],
                    set_={"type": stmt.excluded.type, "title": stmt.excluded.title},
                )
                await session.execute(stmt)

                s_stmt = insert_fn(ChatSettings).values(settings_rows).on_conflict_do_nothing(
                    index_elements=["chat_id"]
                )
                await session.execute(s_stmt)
                for cid, chat in chats_by_id.items():
                    self._seen_chats.add((cid, chat.title, chat.type))

            # 2. Upsert senders whose name/username changed recently
            sender_rows = []
            for uid, sender in senders_by_id.items():
                s_key = (uid, sender.first_name, sender.last_name, sender.username)
                if not self._seen_senders.contains(s_key):
                    sender_rows.append(
                        {
                            "user_id": sender.user_id,
                            "first_name": sender.first_name,
                            "last_name": sender.last_name,
                            "username": sender.username,
                            "is_bot": sender.is_bot,
                            "opted_out": False,
                            "profile_refreshed_at": now,
                        }
                    )

            if sender_rows:
                stmt = insert_fn(Sender).values(sender_rows)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["user_id"],
                    set_={
                        "first_name": stmt.excluded.first_name,
                        "last_name": stmt.excluded.last_name,
                        "username": stmt.excluded.username,
                        "is_bot": stmt.excluded.is_bot,
                        "profile_refreshed_at": stmt.excluded.profile_refreshed_at,
                    },
                )
                await session.execute(stmt)
                for uid, sender in senders_by_id.items():
                    self._seen_senders.add((uid, sender.first_name, sender.last_name, sender.username))

            # 3. Upsert messages
            msg_rows = [
                {
                    "chat_id": m.chat.chat_id,
                    "message_id": m.message_id,
                    "sender_id": m.sender.user_id if m.sender else None,
                    "sender_name_override": m.sender_name_override,
                    "date": m.date,
                    "text": m.text,
                    "entities": m.entities,
                    "caption": m.caption,
                    "media": m.media,
                    "reply_to_message_id": m.reply_to_message_id,
                    "thread_id": m.thread_id,
                    "is_command": m.is_command,
                    "seen_via_reply": m.seen_via_reply,
                    "edited_at": m.edited_at,
                }
                for m in dedup_msgs.values()
            ]
            if msg_rows:
                m_stmt = insert_fn(Message).values(msg_rows)
                m_stmt = m_stmt.on_conflict_do_update(
                    index_elements=["chat_id", "message_id"],
                    set_={
                        "text": m_stmt.excluded.text,
                        "entities": m_stmt.excluded.entities,
                        "caption": m_stmt.excluded.caption,
                        "media": m_stmt.excluded.media,
                        "reply_to_message_id": func.coalesce(
                            Message.reply_to_message_id,
                            m_stmt.excluded.reply_to_message_id,
                        ),
                        "edited_at": func.coalesce(
                            m_stmt.excluded.edited_at,
                            Message.edited_at,
                        ),
                        "seen_via_reply": m_stmt.excluded.seen_via_reply,
                    },
                )
                await session.execute(m_stmt)

            await session.commit()
            return len(msg_rows)
