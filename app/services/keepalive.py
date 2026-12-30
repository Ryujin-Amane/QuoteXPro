from __future__ import annotations

import asyncio
import logging
import random

import aiohttp

logger = logging.getLogger(__name__)


async def self_ping_loop(
    *,
    external_url: str,
    interval_sec: int,
    session: aiohttp.ClientSession,
    stop_event: asyncio.Event,
) -> None:
    """
    Secondary keep-alive: periodically ping the public Render URL
    so traffic traverses Render's proxy and resets the 15-minute idle timer.
    """
    base = external_url.strip().rstrip("/")
    if not base:
        logger.info("RENDER_EXTERNAL_URL not set; in-process self-ping disabled.")
        return

    target = f"{base}/healthz"
    logger.info("Self-ping keepalive enabled -> %s (every ~%ds)", target, interval_sec)

    while not stop_event.is_set():
        jitter = random.uniform(-20.0, 20.0)
        wait_for = max(60.0, float(interval_sec) + jitter)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=wait_for)
            break
        except TimeoutError:
            pass

        try:
            async with session.get(target, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                logger.debug("Self-ping %s -> HTTP %d", target, resp.status)
        except Exception as exc:
            logger.warning("Self-ping failed for %s: %s", target, exc)
