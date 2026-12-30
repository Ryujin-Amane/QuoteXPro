from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

JSONBCompat = JSONB().with_variant(JSON(), "sqlite")
BigIntPK = BigInteger().with_variant(Integer(), "sqlite")


def utcnow() -> datetime:
    return datetime.now(UTC)


class Chat(Base):
    __tablename__ = "chats"

    chat_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    type: Mapped[str] = mapped_column(Text, nullable=False, default="group")
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    quote_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    settings: Mapped[ChatSettings | None] = relationship(
        back_populates="chat",
        uselist=False,
        cascade="all, delete-orphan",
    )


class ChatSettings(Base):
    __tablename__ = "chat_settings"

    chat_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("chats.chat_id", ondelete="CASCADE"),
        primary_key=True,
    )
    theme: Mapped[str] = mapped_column(Text, nullable=False, default="dark")
    font: Mapped[str] = mapped_column(Text, nullable=False, default="Roboto")
    output_mode: Mapped[str] = mapped_column(Text, nullable=False, default="sticker")
    reply_chain_depth: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    media_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    quote_count: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    processing_sticker_file_id: Mapped[str | None] = mapped_column(Text, nullable=True)

    chat: Mapped[Chat] = relationship(back_populates="settings")


class Sender(Base):
    __tablename__ = "senders"

    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    first_name: Mapped[str] = mapped_column(Text, nullable=False)
    last_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    username: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_bot: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    opted_out: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    profile_refreshed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    profile: Mapped[SenderProfile | None] = relationship(
        back_populates="sender",
        uselist=False,
        cascade="all, delete-orphan",
    )

    @property
    def display_name(self) -> str:
        if self.last_name:
            return f"{self.first_name} {self.last_name}".strip()
        return self.first_name


class SenderProfile(Base):
    __tablename__ = "sender_profiles"

    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("senders.user_id", ondelete="CASCADE"),
        primary_key=True,
    )
    avatar_file_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    avatar_unique_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    cached_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    sender: Mapped[Sender] = relationship(back_populates="profile")


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("chat_id", "message_id", name="uq_messages_chat_msg"),
        Index("ix_messages_chat_window", "chat_id", "date", "message_id"),
        Index("ix_messages_reply_lookup", "chat_id", "reply_to_message_id"),
        Index("ix_messages_date", "date"),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    chat_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("chats.chat_id", ondelete="CASCADE"),
        nullable=False,
    )
    message_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sender_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("senders.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    sender_name_override: Mapped[str | None] = mapped_column(Text, nullable=True)
    date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    entities: Mapped[list[dict[str, Any]]] = mapped_column(JSONBCompat, nullable=False, default=list)
    caption: Mapped[str | None] = mapped_column(Text, nullable=True)
    media: Mapped[dict[str, Any] | None] = mapped_column(JSONBCompat, nullable=True)
    reply_to_message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    thread_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    is_command: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    seen_via_reply: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    sender: Mapped[Sender | None] = relationship()


class QuoteRender(Base):
    __tablename__ = "quote_renders"
    __table_args__ = (
        Index("ix_quote_renders_lookup", "chat_id", "anchor_message_id", "content_hash", "kind"),
        Index("ix_quote_renders_created", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    anchor_message_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    content_hash: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False, default="sticker")
    webp: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
