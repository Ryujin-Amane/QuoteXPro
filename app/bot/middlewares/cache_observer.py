from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Update

from app.cache.extractor import extract_message_snapshots
from app.cache.writer_queue import CacheWriterQueue


class CacheObserverMiddleware(BaseMiddleware):
    """
    Outer middleware on Update that caches every message, edited message,
    channel post, and embedded reply_to_message without blocking handlers.
    """

    def __init__(self, writer_queue: CacheWriterQueue) -> None:
        self._writer_queue = writer_queue
        self.last_update_monotonic: float | None = None
        self.observed_non_command_group_msgs: int = 0

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        self.last_update_monotonic = time.monotonic()

        if isinstance(event, Update):
            msg = event.message or event.channel_post
            edited = event.edited_message or event.edited_channel_post
            target = msg or edited
            if target is not None:
                snapshots = extract_message_snapshots(target, is_edited=(edited is not None))
                if snapshots:
                    await self._writer_queue.enqueue(snapshots)
                    last = snapshots[-1]
                    if last.chat.type in {"group", "supergroup"} and not last.is_command:
                        self.observed_non_command_group_msgs += 1

        return await handler(event, data)
