from __future__ import annotations

import time
from typing import Any

from aiohttp import web
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.middlewares.cache_observer import CacheObserverMiddleware
from app.cache.message_store import get_global_cached_count
from app.cache.writer_queue import CacheWriterQueue
from app.config import Settings
from app.db.session import ping_db


def create_health_app(
    *,
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    writer_queue: CacheWriterQueue,
    observer: CacheObserverMiddleware,
    started_at_monotonic: float,
) -> web.Application:
    """Create the aiohttp health web app bound to Render's $PORT."""
    app = web.Application()

    async def handle_root(_request: web.Request) -> web.Response:
        return web.json_response(
            {
                "service": "QuoteXPro",
                "status": "running",
                "version": settings.version,
                "healthz": "/healthz",
            }
        )

    async def handle_healthz(_request: web.Request) -> web.Response:
        uptime_s = int(time.monotonic() - started_at_monotonic)
        last_upd: int | None = None
        if observer.last_update_monotonic is not None:
            last_upd = int(time.monotonic() - observer.last_update_monotonic)

        db_status = "ok"
        cached_messages = 0
        http_status = 200

        try:
            await ping_db(session_factory)
            async with session_factory() as session:
                cached_messages = await get_global_cached_count(session)
        except Exception:
            db_status = "error"
            http_status = 503

        payload: dict[str, Any] = {
            "status": "ok" if http_status == 200 else "degraded",
            "uptime_s": uptime_s,
            "db": db_status,
            "last_update_s_ago": last_upd,
            "pending_cache_writes": len(writer_queue._pending),
            "cached_messages": cached_messages,
            "version": settings.version,
        }
        return web.json_response(payload, status=http_status)

    app.router.add_get("/", handle_root)
    app.router.add_get("/healthz", handle_healthz)
    return app
