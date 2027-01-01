from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.config import Settings


def create_engine_and_factory(
    settings: Settings,
) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """Build an async SQLAlchemy engine tuned for Neon Free auto-suspend."""
    url = settings.normalized_database_url
    is_sqlite = url.startswith("sqlite")

    if is_sqlite:
        engine = create_async_engine(url, echo=False)
    else:
        # Small pool + short recycle allows Neon compute to scale to zero when idle.
        engine = create_async_engine(
            url,
            echo=False,
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            pool_recycle=settings.db_pool_recycle_sec,
            pool_timeout=15,
            pool_pre_ping=True,
            connect_args={"timeout": 15, "command_timeout": 15},
        )

    session_factory = async_sessionmaker(
        bind=engine,
        expire_on_commit=False,
        autoflush=False,
    )
    return engine, session_factory


def create_migration_engine(url: str) -> AsyncEngine:
    """Create a NullPool engine for Alembic migrations."""
    return create_async_engine(url, poolclass=NullPool)


@asynccontextmanager
async def session_scope(
    factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    """Commit-and-release session scope so Neon connections are never held idle."""
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def ping_db(factory: async_sessionmaker[AsyncSession]) -> bool:
    """Execute a lightweight SELECT 1 health check."""
    async with factory() as session:
        await session.execute(text("SELECT 1"))
    return True
