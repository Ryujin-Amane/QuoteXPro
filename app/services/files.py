from __future__ import annotations

import logging
from io import BytesIO

import aiohttp
from aiogram import Bot

logger = logging.getLogger(__name__)

MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024


class TelegramFileClient:
    """Wraps aiogram's Bot to download avatars and media thumbnails safely."""

    def __init__(self, bot: Bot, session: aiohttp.ClientSession) -> None:
        self._bot = bot
        self._session = session

    async def download_by_file_id(
        self,
        file_id: str,
        *,
        max_bytes: int = MAX_DOWNLOAD_BYTES,
    ) -> bytes | None:
        try:
            file_info = await self._bot.get_file(file_id)
            if not file_info.file_path:
                return None
            if file_info.file_size and file_info.file_size > max_bytes:
                return None
            buf = BytesIO()
            await self._bot.download_file(file_info.file_path, destination=buf)
            data = buf.getvalue()
            if len(data) > max_bytes:
                return None
            return data
        except Exception as exc:
            logger.debug("download_by_file_id failed for %s: %s", file_id, exc)
            return None

    async def download_avatar_bytes(self, file_id: str) -> bytes | None:
        return await self.download_by_file_id(file_id, max_bytes=5 * 1024 * 1024)

    async def download_thumb_bytes(self, file_id: str) -> bytes | None:
        return await self.download_by_file_id(file_id, max_bytes=2 * 1024 * 1024)
