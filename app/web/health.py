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
    polling_state: dict[str, Any] | None = None,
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
                "ping": "/ping",
            }
        )

    async def handle_ping(_request: web.Request) -> web.Response:
        """Zero-DB liveness ping for Render/UptimeRobot so Neon can auto-suspend when idle."""
        alive = True if polling_state is None else bool(polling_state.get("alive", True))
        status = 200 if alive else 503
        return web.json_response(
            {
                "status": "ok" if alive else "polling_down",
                "uptime_s": int(time.monotonic() - started_at_monotonic),
            },
            status=status,
        )

    async def handle_healthz(request: web.Request) -> web.Response:
        uptime_s = int(time.monotonic() - started_at_monotonic)
        last_upd: int | None = None
        if observer.last_update_monotonic is not None:
            last_upd = int(time.monotonic() - observer.last_update_monotonic)

        polling_alive = True if polling_state is None else bool(polling_state.get("alive", True))
        polling_restarts = 0 if polling_state is None else int(polling_state.get("restarts", 0))

        check_db = request.query.get("db") in {"1", "true", "yes"}
        db_status = "error" if writer_queue.last_flush_error else "ok"
        cached_messages: int | None = None
        http_status = 200 if polling_alive else 503

        if check_db:
            try:
                await ping_db(session_factory)
                async with session_factory() as session:
                    cached_messages = await get_global_cached_count(session)
                db_status = "ok"
            except Exception:
                db_status = "error"
                http_status = 503

        payload: dict[str, Any] = {
            "status": "ok" if http_status == 200 else "degraded",
            "uptime_s": uptime_s,
            "polling_alive": polling_alive,
            "polling_restarts": polling_restarts,
            "db": db_status,
            "last_update_s_ago": last_upd,
            "pending_cache_writes": len(writer_queue._pending),
            "version": settings.version,
        }
        if cached_messages is not None:
            payload["cached_messages"] = cached_messages
        return web.json_response(payload, status=http_status)

    app.router.add_get("/", handle_root)
    app.router.add_get("/ping", handle_ping)
    app.router.add_get("/healthz", handle_healthz)
    return app
