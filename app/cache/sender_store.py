from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Sender, SenderProfile


async def set_sender_opted_out(
    session: AsyncSession,
    user_id: int,
    first_name: str,
    opted_out: bool,
    *,
    last_name: str | None = None,
    username: str | None = None,
) -> bool:
    """Persist user's personal opt-out preference."""
    dialect = session.bind.dialect.name if session.bind is not None else "postgresql"
    insert_fn = sqlite_insert if dialect == "sqlite" else pg_insert

    stmt = insert_fn(Sender).values(
        user_id=user_id,
        first_name=first_name,
        last_name=last_name,
        username=username,
        is_bot=False,
        opted_out=opted_out,
        profile_refreshed_at=datetime.now(UTC),
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["user_id"],
        set_={"opted_out": opted_out},
    )
    await session.execute(stmt)
    return opted_out


async def get_sender_profile(
    session: AsyncSession,
    user_id: int,
) -> SenderProfile | None:
    res = await session.execute(
        select(SenderProfile).where(SenderProfile.user_id == user_id)
    )
    return res.scalar_one_or_none()


async def upsert_sender_profile(
    session: AsyncSession,
    user_id: int,
    avatar_file_id: str | None,
    avatar_unique_id: str | None,
) -> None:
    dialect = session.bind.dialect.name if session.bind is not None else "postgresql"
    insert_fn = sqlite_insert if dialect == "sqlite" else pg_insert
    now = datetime.now(UTC)

    stmt = insert_fn(SenderProfile).values(
        user_id=user_id,
        avatar_file_id=avatar_file_id,
        avatar_unique_id=avatar_unique_id,
        cached_at=now,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["user_id"],
        set_={
            "avatar_file_id": stmt.excluded.avatar_file_id,
            "avatar_unique_id": stmt.excluded.avatar_unique_id,
            "cached_at": stmt.excluded.cached_at,
        },
    )
    await session.execute(stmt)
