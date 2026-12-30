from __future__ import annotations

import time

from aiohttp.test_utils import TestClient, TestServer
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.bot.middlewares.cache_observer import CacheObserverMiddleware
from app.cache.writer_queue import CacheWriterQueue
from app.config import Settings
from app.db.base import Base
from app.web.health import create_health_app


async def test_healthz_endpoint_ok() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    settings = Settings(bot_token="test:token")
    queue = CacheWriterQueue(factory)
    observer = CacheObserverMiddleware(queue)
    app = create_health_app(
        settings=settings,
        session_factory=factory,
        writer_queue=queue,
        observer=observer,
        started_at_monotonic=time.monotonic() - 5,
    )

    async with TestClient(TestServer(app)) as client:
        resp = await client.get("/healthz")
        assert resp.status == 200
        data = await resp.json()
        assert data["status"] == "ok"
        assert data["db"] == "ok"
        assert data["cached_messages"] == 0

        root = await client.get("/")
        assert root.status == 200
        root_data = await root.json()
        assert root_data["service"] == "QuoteXPro"

    await engine.dispose()
