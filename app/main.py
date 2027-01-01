from __future__ import annotations

import asyncio
import logging
import time

import aiohttp
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand
from aiohttp import web

from app.bot.handlers.quote import build_quote_router
from app.bot.middlewares.cache_observer import CacheObserverMiddleware
from app.cache.retention import retention_loop
from app.cache.writer_queue import CacheWriterQueue
from app.config import Settings, get_settings
from app.db.session import create_engine_and_factory
from app.render.canvas import PillowQuoteRenderer
from app.services.files import TelegramFileClient
from app.services.keepalive import self_ping_loop
from app.services.rate_limit import RateLimiter
from app.services.render_cache_repo import PostgresRenderCacheRepository
from app.utils.logging import configure_logging
from app.web.health import create_health_app

logger = logging.getLogger(__name__)


async def _register_bot_commands(bot: Bot) -> None:
    commands = [
        BotCommand(command="q", description="Quote a message (/q, /q r, /q 5)"),
        BotCommand(command="font", description="Preview all fonts or switch quote font"),
        BotCommand(command="theme", description="List or switch quote theme"),
        BotCommand(command="setsticker", description="Reply to a sticker to set it as the processing indicator"),
        BotCommand(command="quant", description="Delete a quote sticker sent by QuoteXPro"),
        BotCommand(command="help", description="Show QuoteXPro commands and usage"),
    ]
    try:
        await bot.set_my_commands(commands)
    except Exception as exc:
        logger.warning("Failed to register bot commands: %s", exc)


async def run_app(settings: Settings) -> None:
    configure_logging(settings.log_level)
    if not settings.bot_token:
        raise RuntimeError("BOT_TOKEN is required. Set it in .env or Render environment variables.")

    started_at = time.monotonic()
    engine, session_factory = create_engine_and_factory(settings)
    renderer = PillowQuoteRenderer(
        fonts_dir=settings.assets_dir / "fonts",
        emoji_dir=settings.assets_dir / "emoji",
        default_font=settings.default_font,
    )
    writer_queue = CacheWriterQueue(
        session_factory,
        flush_interval_sec=settings.cache_flush_interval_sec,
        batch_size=settings.cache_flush_batch_size,
        default_font=settings.default_font,
        default_theme=settings.default_theme,
        default_output_mode=settings.default_output_mode,
    )
    render_cache = PostgresRenderCacheRepository(session_factory)
    rate_limiter = RateLimiter(
        rate_per_min=settings.rate_limit_per_min,
        cooldown_sec=settings.user_cooldown_sec,
    )
    observer = CacheObserverMiddleware(writer_queue)

    aiohttp_session = aiohttp.ClientSession()
    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    file_client = TelegramFileClient(bot, aiohttp_session)

    dp = Dispatcher()
    dp.update.outer_middleware(observer)
    dp.include_router(
        build_quote_router(
            bot=bot,
            settings=settings,
            session_factory=session_factory,
            renderer=renderer,
            writer_queue=writer_queue,
            render_cache=render_cache,
            rate_limiter=rate_limiter,
            file_client=file_client,
            aiohttp_session=aiohttp_session,
            observer=observer,
        )
    )

    polling_state: dict[str, object] = {"alive": True, "restarts": 0, "last_error": None}
    health_app = create_health_app(
        settings=settings,
        session_factory=session_factory,
        writer_queue=writer_queue,
        observer=observer,
        started_at_monotonic=started_at,
        polling_state=polling_state,
    )
    runner = web.AppRunner(health_app)
    await runner.setup()
    site = web.TCPSite(runner, host="0.0.0.0", port=settings.port)
    await site.start()
    logger.info("Health server listening on 0.0.0.0:%d", settings.port)

    stop_event = asyncio.Event()
    writer_queue.start()
    retention_task = asyncio.create_task(
        retention_loop(
            session_factory,
            ttl_days=settings.chat_cache_ttl_days,
            interval_sec=settings.prune_interval_sec,
            stop_event=stop_event,
        ),
        name="retention-loop",
    )
    keepalive_task = asyncio.create_task(
        self_ping_loop(
            external_url=settings.render_external_url,
            interval_sec=settings.self_ping_interval_sec,
            session=aiohttp_session,
            stop_event=stop_event,
        ),
        name="self-ping-loop",
    )

    await _register_bot_commands(bot)
    logger.info("Starting QuoteXPro polling (drop_pending_updates=False)...")

    backoff = 2.0
    try:
        while not stop_event.is_set():
            try:
                polling_state["alive"] = True
                await dp.start_polling(
                    bot,
                    drop_pending_updates=False,
                    allowed_updates=[
                        "message",
                        "edited_message",
                        "channel_post",
                        "edited_channel_post",
                        "callback_query",
                    ],
                )
                # Normal clean exit (e.g. SIGTERM)
                break
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                polling_state["alive"] = False
                polling_state["restarts"] = int(polling_state["restarts"]) + 1
                polling_state["last_error"] = str(exc)
                logger.exception("Polling crashed; restarting in %.1fs", backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2.0, 30.0)
    finally:
        polling_state["alive"] = False
        logger.info("Shutting down QuoteXPro...")
        stop_event.set()
        for task in (retention_task, keepalive_task):
            task.cancel()
        await asyncio.gather(retention_task, keepalive_task, return_exceptions=True)
        await writer_queue.stop()
        await runner.cleanup()
        await bot.session.close()
        await aiohttp_session.close()
        await engine.dispose()


def main() -> None:
    settings = get_settings()
    asyncio.run(run_app(settings))


if __name__ == "__main__":
    main()
