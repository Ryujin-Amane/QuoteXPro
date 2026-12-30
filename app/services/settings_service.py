from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.models import Chat, ChatSettings


async def ensure_chat_and_settings(
    session: AsyncSession,
    chat_id: int,
    *,
    chat_type: str = "group",
    title: str | None = None,
    settings: Settings,
) -> tuple[Chat, ChatSettings]:
    """Return (Chat, ChatSettings), creating defaults if not yet registered."""
    dialect = session.bind.dialect.name if session.bind is not None else "postgresql"
    insert_fn = sqlite_insert if dialect == "sqlite" else pg_insert

    c_stmt = (
        insert_fn(Chat)
        .values(
            chat_id=chat_id,
            type=chat_type,
            title=title,
            quote_enabled=True,
            added_at=datetime.now(UTC),
        )
        .on_conflict_do_nothing(index_elements=["chat_id"])
    )
    await session.execute(c_stmt)

    s_stmt = (
        insert_fn(ChatSettings)
        .values(
            chat_id=chat_id,
            theme=settings.default_theme,
            font=settings.default_font,
            output_mode=settings.default_output_mode,
            reply_chain_depth=1,
            media_enabled=True,
            quote_count=0,
        )
        .on_conflict_do_nothing(index_elements=["chat_id"])
    )
    await session.execute(s_stmt)

    chat = (await session.execute(select(Chat).where(Chat.chat_id == chat_id))).scalar_one()
    cs = (await session.execute(select(ChatSettings).where(ChatSettings.chat_id == chat_id))).scalar_one()
    return chat, cs


async def update_chat_font(session: AsyncSession, chat_id: int, font_name: str) -> None:
    await session.execute(
        update(ChatSettings).where(ChatSettings.chat_id == chat_id).values(font=font_name)
    )


async def update_chat_theme(session: AsyncSession, chat_id: int, theme_name: str) -> None:
    await session.execute(
        update(ChatSettings).where(ChatSettings.chat_id == chat_id).values(theme=theme_name)
    )


async def update_chat_output_mode(session: AsyncSession, chat_id: int, mode: str) -> None:
    await session.execute(
        update(ChatSettings).where(ChatSettings.chat_id == chat_id).values(output_mode=mode)
    )


async def set_chat_enabled(session: AsyncSession, chat_id: int, enabled: bool) -> None:
    await session.execute(
        update(Chat).where(Chat.chat_id == chat_id).values(quote_enabled=enabled)
    )


async def increment_quote_count(session: AsyncSession, chat_id: int) -> None:
    await session.execute(
        update(ChatSettings)
        .where(ChatSettings.chat_id == chat_id)
        .values(quote_count=ChatSettings.quote_count + 1)
    )


async def update_processing_sticker(
    session: AsyncSession,
    chat_id: int,
    file_id: str | None,
) -> None:
    await session.execute(
        update(ChatSettings)
        .where(ChatSettings.chat_id == chat_id)
        .values(processing_sticker_file_id=file_id)
    )
