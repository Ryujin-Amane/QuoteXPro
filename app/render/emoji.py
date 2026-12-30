from __future__ import annotations

import asyncio
import contextlib
import logging
from collections import OrderedDict
from io import BytesIO
from pathlib import Path

import aiohttp
import emoji as emoji_lib
from PIL import Image

logger = logging.getLogger(__name__)

TWEMOJI_CDN = "https://cdn.jsdelivr.net/gh/jdecked/twemoji@15.1.0/assets/72x72/{code}.png"


def emoji_to_codepoints(cluster: str, *, strip_fe0f: bool = True) -> str:
    """Convert an emoji grapheme cluster to Twemoji's dash-separated lowercase hex codepoints."""
    cps: list[str] = []
    has_zwj = "\u200d" in cluster
    for ch in cluster:
        cp = ord(ch)
        # Twemoji omits U+FE0F unless ZWJ is present in certain sequences; we try both on fetch.
        if strip_fe0f and not has_zwj and cp == 0xFE0F:
            continue
        cps.append(f"{cp:x}")
    return "-".join(cps)


def extract_emojis(text: str) -> list[str]:
    """Return distinct emoji clusters present in text."""
    if not text:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for item in emoji_lib.emoji_list(text):
        em = item["emoji"]
        if em not in seen:
            seen.add(em)
            out.append(em)
    return out


def split_text_and_emojis(text: str) -> list[tuple[str, bool]]:
    """
    Split `text` into [(chunk, is_emoji), ...] preserving exact order.
    """
    if not text:
        return []
    matches = emoji_lib.emoji_list(text)
    if not matches:
        return [(text, False)]

    parts: list[tuple[str, bool]] = []
    cursor = 0
    for m in matches:
        start = m["match_start"]
        end = m["match_end"]
        if start > cursor:
            parts.append((text[cursor:start], False))
        parts.append((text[start:end], True))
        cursor = end
    if cursor < len(text):
        parts.append((text[cursor:], False))
    return parts


class EmojiStore:
    """Caches 72x72 Twemoji RGBA images locally and in memory."""

    def __init__(self, emoji_dir: Path, capacity: int = 512) -> None:
        self._dir = emoji_dir
        self._dir.mkdir(parents=True, exist_ok=True)
        self._capacity = capacity
        self._mem: OrderedDict[str, Image.Image | None] = OrderedDict()

    def get_cached(self, cluster: str) -> Image.Image | None:
        if cluster in self._mem:
            self._mem.move_to_end(cluster)
            return self._mem[cluster]

        for strip in (True, False):
            code = emoji_to_codepoints(cluster, strip_fe0f=strip)
            path = self._dir / f"{code}.png"
            if path.is_file():
                try:
                    with Image.open(path) as im:
                        rgba = im.convert("RGBA")
                        self._put_mem(cluster, rgba)
                        return rgba
                except Exception:
                    pass
        return None

    async def prefetch_for_texts(
        self,
        texts: list[str],
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        clusters: list[str] = []
        for t in texts:
            for cl in extract_emojis(t):
                if self.get_cached(cl) is None and cl not in clusters:
                    clusters.append(cl)
        if not clusters:
            return

        owns_session = session is None
        if session is None:
            session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=3))
        try:
            await asyncio.gather(
                *(self._fetch_one(cl, session) for cl in clusters[:30]),
                return_exceptions=True,
            )
        finally:
            if owns_session:
                await session.close()

    async def _fetch_one(self, cluster: str, session: aiohttp.ClientSession) -> None:
        for strip in (True, False):
            code = emoji_to_codepoints(cluster, strip_fe0f=strip)
            url = TWEMOJI_CDN.format(code=code)
            try:
                async with session.get(url) as resp:
                    if resp.status == 200:
                        raw = await resp.read()
                        with Image.open(BytesIO(raw)) as im:
                            rgba = im.convert("RGBA")
                        with contextlib.suppress(OSError):
                            (self._dir / f"{code}.png").write_bytes(raw)
                        self._put_mem(cluster, rgba)
                        return
            except Exception as exc:
                logger.debug("Twemoji fetch failed for %s: %s", code, exc)
        self._put_mem(cluster, None)

    def _put_mem(self, key: str, img: Image.Image | None) -> None:
        self._mem[key] = img
        self._mem.move_to_end(key)
        while len(self._mem) > self._capacity:
            self._mem.popitem(last=False)
