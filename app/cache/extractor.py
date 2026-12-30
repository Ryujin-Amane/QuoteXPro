from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from aiogram import types


@dataclass(slots=True)
class ChatSnapshot:
    chat_id: int
    type: str
    title: str | None


@dataclass(slots=True)
class SenderSnapshot:
    user_id: int
    first_name: str
    last_name: str | None
    username: str | None
    is_bot: bool


@dataclass(slots=True)
class MessageSnapshot:
    chat: ChatSnapshot
    sender: SenderSnapshot | None
    sender_name_override: str | None
    message_id: int
    date: datetime
    text: str | None
    entities: list[dict[str, Any]] = field(default_factory=list)
    caption: str | None = None
    media: dict[str, Any] | None = None
    reply_to_message_id: int | None = None
    thread_id: int | None = None
    is_command: bool = False
    seen_via_reply: bool = False
    edited_at: datetime | None = None


def _ensure_utc(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.now(UTC)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def serialize_entities(entities: list[types.MessageEntity] | None) -> list[dict[str, Any]]:
    """Serialize Telegram MessageEntity list to compact JSON-safe dicts."""
    if not entities:
        return []
    out: list[dict[str, Any]] = []
    for ent in entities:
        item: dict[str, Any] = {
            "type": ent.type,
            "offset": ent.offset,
            "length": ent.length,
        }
        if ent.url:
            item["url"] = ent.url
        if ent.language:
            item["language"] = ent.language
        if ent.custom_emoji_id:
            item["custom_emoji_id"] = ent.custom_emoji_id
        if ent.user:
            item["user_id"] = ent.user.id
        out.append(item)
    return out


def extract_media_metadata(msg: types.Message) -> dict[str, Any] | None:
    """Extract media metadata (file_id + dims only, never ephemeral URLs)."""
    if msg.photo:
        # Largest photo size is last in Telegram's list
        largest = msg.photo[-1]
        thumb = msg.photo[0] if len(msg.photo) > 1 else largest
        return {
            "type": "photo",
            "file_id": largest.file_id,
            "file_unique_id": largest.file_unique_id,
            "thumb_file_id": thumb.file_id,
            "width": largest.width,
            "height": largest.height,
        }
    if msg.sticker:
        st = msg.sticker
        thumb_id = st.thumbnail.file_id if st.thumbnail else None
        return {
            "type": "sticker",
            "file_id": st.file_id,
            "file_unique_id": st.file_unique_id,
            "thumb_file_id": thumb_id,
            "width": st.width,
            "height": st.height,
            "is_animated": st.is_animated,
            "is_video": st.is_video,
            "emoji": st.emoji,
        }
    if msg.video:
        v = msg.video
        return {
            "type": "video",
            "file_id": v.file_id,
            "file_unique_id": v.file_unique_id,
            "thumb_file_id": v.thumbnail.file_id if v.thumbnail else None,
            "width": v.width,
            "height": v.height,
            "duration": v.duration,
            "mime_type": v.mime_type,
        }
    if msg.animation:
        a = msg.animation
        return {
            "type": "animation",
            "file_id": a.file_id,
            "file_unique_id": a.file_unique_id,
            "thumb_file_id": a.thumbnail.file_id if a.thumbnail else None,
            "width": a.width,
            "height": a.height,
            "duration": a.duration,
            "mime_type": a.mime_type,
        }
    if msg.voice:
        vo = msg.voice
        return {
            "type": "voice",
            "file_id": vo.file_id,
            "file_unique_id": vo.file_unique_id,
            "duration": vo.duration,
            "mime_type": vo.mime_type,
            "file_size": vo.file_size,
        }
    if msg.audio:
        au = msg.audio
        return {
            "type": "audio",
            "file_id": au.file_id,
            "file_unique_id": au.file_unique_id,
            "thumb_file_id": au.thumbnail.file_id if au.thumbnail else None,
            "duration": au.duration,
            "title": au.title,
            "performer": au.performer,
            "mime_type": au.mime_type,
            "file_size": au.file_size,
        }
    if msg.video_note:
        vn = msg.video_note
        return {
            "type": "video_note",
            "file_id": vn.file_id,
            "file_unique_id": vn.file_unique_id,
            "thumb_file_id": vn.thumbnail.file_id if vn.thumbnail else None,
            "width": vn.length,
            "height": vn.length,
            "duration": vn.duration,
        }
    if msg.document:
        doc = msg.document
        return {
            "type": "document",
            "file_id": doc.file_id,
            "file_unique_id": doc.file_unique_id,
            "thumb_file_id": doc.thumbnail.file_id if doc.thumbnail else None,
            "file_name": doc.file_name,
            "mime_type": doc.mime_type,
            "file_size": doc.file_size,
        }
    if msg.poll:
        return {
            "type": "poll",
            "question": msg.poll.question,
            "options_count": len(msg.poll.options),
        }
    return None


def _is_bot_command(text: str | None, entities: list[dict[str, Any]]) -> bool:
    if not text:
        return False
    for ent in entities:
        if ent.get("type") == "bot_command" and ent.get("offset") == 0:
            return True
    return text.lstrip().startswith("/q")


def _extract_single(
    msg: types.Message,
    *,
    seen_via_reply: bool = False,
    is_edited: bool = False,
) -> MessageSnapshot:
    chat = ChatSnapshot(
        chat_id=msg.chat.id,
        type=str(msg.chat.type),
        title=msg.chat.title or msg.chat.full_name,
    )

    sender: SenderSnapshot | None = None
    sender_name_override: str | None = None
    if msg.from_user:
        sender = SenderSnapshot(
            user_id=msg.from_user.id,
            first_name=msg.from_user.first_name,
            last_name=msg.from_user.last_name,
            username=msg.from_user.username,
            is_bot=bool(msg.from_user.is_bot),
        )
    elif msg.sender_chat:
        sender_name_override = msg.sender_chat.title or msg.sender_chat.username or "Channel"
    elif msg.author_signature:
        sender_name_override = msg.author_signature

    raw_entities = msg.entities if msg.text is not None else msg.caption_entities
    entities = serialize_entities(raw_entities)
    is_cmd = _is_bot_command(msg.text, entities)

    reply_id = msg.reply_to_message.message_id if msg.reply_to_message else None
    thread_id = getattr(msg, "message_thread_id", None)

    return MessageSnapshot(
        chat=chat,
        sender=sender,
        sender_name_override=sender_name_override,
        message_id=msg.message_id,
        date=_ensure_utc(msg.date),
        text=msg.text,
        entities=entities,
        caption=msg.caption,
        media=extract_media_metadata(msg),
        reply_to_message_id=reply_id,
        thread_id=thread_id,
        is_command=is_cmd,
        seen_via_reply=seen_via_reply,
        edited_at=_ensure_utc(msg.edit_date) if (is_edited or msg.edit_date) else None,
    )


def extract_message_snapshots(
    msg: types.Message,
    *,
    is_edited: bool = False,
) -> list[MessageSnapshot]:
    """
    Extract the message and its embedded reply_to_message (if present) into snapshots.
    Embedded reply is returned first so foreign keys / reply chains stay ordered.
    """
    snapshots: list[MessageSnapshot] = []
    if msg.reply_to_message is not None:
        snapshots.append(_extract_single(msg.reply_to_message, seen_via_reply=True))
    snapshots.append(_extract_single(msg, seen_via_reply=False, is_edited=is_edited))
    return snapshots
