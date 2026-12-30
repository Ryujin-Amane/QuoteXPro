from __future__ import annotations

import logging
import sys
import uuid


def configure_logging(level: str = "INFO") -> None:
    """Configure structured stdout logging for Render."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(
        level=numeric_level,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
        stream=sys.stdout,
        force=True,
    )
    # Keep noisy HTTP client logs quiet in production
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)


def new_correlation_id() -> str:
    """Generate a short correlation ID for user-facing error logs."""
    return uuid.uuid4().hex[:8]
