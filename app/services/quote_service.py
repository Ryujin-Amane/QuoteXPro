from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Literal

import aiohttp
from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.cache.message_store import get_message
from app.cache.sender_store import upsert_sender_profile
from app.db.models import Message
from app.render.canvas import PillowQuoteRenderer
from app.render.renderer import MediaPreview, QuoteItem, QuoteSpec, RenderOutput, ReplyPreview
from app.services.files import TelegramFileClient

logger = logging.getLogger(__name__)


def _format_time(dt: datetime | None) -> str:
    if not dt:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).strftime("%H:%M")


async def _resolve_avatar_bytes(
    *,
    bot: Bot | None,
    file_client: TelegramFileClient | None,
    session_factory: async_sessionmaker[AsyncSession],
    user_id: int,
    cached_file_id: str | None,
    cached_unique_id: str | None,
) -> bytes | None:
    if bot is None or file_client is None or user_id <= 0:
        return None

    file_id = cached_file_id
    try:
        photos = await bot.get_user_profile_photos(user_id, limit=1)
        if photos.total_count > 0 and photos.photos and photos.photos[0]:
            smallest_or_med = photos.photos[0][min(1, len(photos.photos[0]) - 1)]
            if smallest_or_med.file_unique_id != cached_unique_id:
                file_id = smallest_or_med.file_id
                async with session_factory() as session:
                    await upsert_sender_profile(
                        session,
                        user_id=user_id,
                        avatar_file_id=smallest_or_med.file_id,
                        avatar_unique_id=smallest_or_med.file_unique_id,
                    )
                    await session.commit()
    except Exception as exc:
        logger.debug("get_user_profile_photos failed for %s: %s", user_id, exc)

    if not file_id:
        return None
    return await file_client.download_avatar_bytes(file_id)


async def build_quote_spec_from_messages(
    *,
    messages: list[Message],
    font_name: str,
    theme: str,
    output_kind: Literal["sticker", "photo"],
    renderer: PillowQuoteRenderer,
    bot: Bot | None = None,
    file_client: TelegramFileClient | None = None,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    aiohttp_session: aiohttp.ClientSession | None = None,
    media_enabled: bool = True,
    max_quote_chars: int = 3000,
    include_reply_preview: bool = False,
    explicit_reply_parent: Message | None = None,
) -> QuoteSpec:
    """Convert cached Message ORM objects into a QuoteSpec ready for rendering."""
    items: list[QuoteItem] = []
    avatar_mem_cache: dict[int, bytes | None] = {}
    msg_ids_in_card = {m.message_id for m in messages}
    texts_for_emoji: list[str] = []

    for msg in messages:
        sender_name = msg.sender_name_override or "Anonymous"
        sender_id = 0
        username: str | None = None
        avatar_bytes: bytes | None = None

        if msg.sender is not None:
            sender_id = msg.sender.user_id
            sender_name = msg.sender.display_name or msg.sender.first_name or sender_name
            username = msg.sender.username

            if sender_id in avatar_mem_cache:
                avatar_bytes = avatar_mem_cache[sender_id]
            elif session_factory is not None:
                profile = getattr(msg.sender, "profile", None)
                avatar_bytes = await _resolve_avatar_bytes(
                    bot=bot,
                    file_client=file_client,
                    session_factory=session_factory,
                    user_id=sender_id,
                    cached_file_id=profile.avatar_file_id if profile else None,
                    cached_unique_id=profile.avatar_unique_id if profile else None,
                )
                avatar_mem_cache[sender_id] = avatar_bytes

        raw_text = msg.text if msg.text is not None else (msg.caption or "")
        if len(raw_text) > max_quote_chars:
            raw_text = raw_text[: max_quote_chars - 3] + "..."

        media_preview: MediaPreview | None = None
        if media_enabled and msg.media:
            mtype = msg.media.get("type", "document")
            thumb_bytes: bytes | None = None
            thumb_id = msg.media.get("thumb_file_id") or (
                msg.media.get("file_id") if mtype in {"photo", "sticker"} else None
            )
            if file_client is not None and thumb_id and not msg.media.get("is_animated"):
                thumb_bytes = await file_client.download_thumb_bytes(thumb_id)

            media_preview = MediaPreview(
                type=mtype,
                thumb_bytes=thumb_bytes,
                width=msg.media.get("width"),
                height=msg.media.get("height"),
                duration=msg.media.get("duration"),
                file_name=msg.media.get("file_name"),
                file_size=msg.media.get("file_size"),
                title=msg.media.get("title"),
                performer=msg.media.get("performer"),
                emoji=msg.media.get("emoji"),
                question=msg.media.get("question"),
            )

        if not raw_text and media_preview is None:
            raw_text = "[Unsupported message]"

        # Nested reply box inside the bubble (used for /q r)
        reply_preview: ReplyPreview | None = None
        if include_reply_preview:
            parent: Message | None = explicit_reply_parent
            if (
                parent is None
                and msg.reply_to_message_id is not None
                and msg.reply_to_message_id not in msg_ids_in_card
                and session_factory is not None
            ):
                async with session_factory() as session:
                    parent = await get_message(session, msg.chat_id, msg.reply_to_message_id)
            if parent is not None:
                p_name = (
                    parent.sender.display_name
                    if parent.sender
                    else (parent.sender_name_override or "Anonymous")
                )
                p_text = parent.text or parent.caption or "[Media]"
                reply_preview = ReplyPreview(
                    sender_name=p_name,
                    text=p_text,
                    sender_id=parent.sender_id or 0,
                )
                texts_for_emoji.extend([p_name, p_text])

        texts_for_emoji.extend([sender_name, raw_text])

        items.append(
            QuoteItem(
                sender_id=sender_id,
                sender_name=sender_name,
                sender_username=username,
                avatar_bytes=avatar_bytes,
                text=raw_text,
                entities=list(msg.entities or []),
                timestamp_label=_format_time(msg.date),
                reply_preview=reply_preview,
                media=media_preview,
            )
        )

    await renderer.emojis.prefetch_for_texts(texts_for_emoji, session=aiohttp_session)

    return QuoteSpec(
        items=items,
        theme=theme,
        font_name=font_name,
        output_kind=output_kind,
    )


def render_spec_sync(renderer: PillowQuoteRenderer, spec: QuoteSpec) -> RenderOutput:
    return renderer.render(spec)
