"""Quick local harness to render sample quote cards and the font catalog without Telegram."""
from __future__ import annotations

import asyncio
from pathlib import Path

from app.render.canvas import PillowQuoteRenderer
from app.render.renderer import MediaPreview, QuoteItem, QuoteSpec, ReplyPreview


async def run() -> None:
    out_dir = Path("tmp_samples")
    out_dir.mkdir(exist_ok=True)
    renderer = PillowQuoteRenderer(Path("assets/fonts"))

    items = [
        QuoteItem(
            sender_id=42,
            sender_name="Amaan",
            sender_username="amaan",
            text="Wait, does /q r really quote both the original message and the reply? 🤔",
            entities=[
                {"type": "code", "offset": 11, "length": 4},
                {"type": "bold", "offset": 23, "length": 5},
            ],
            timestamp_label="14:09",
            reply_preview=ReplyPreview(sender_name="Alex", text="Let's build a Quotly bot on Render!"),
        ),
        QuoteItem(
            sender_id=77,
            sender_name="Alex",
            sender_username="alex_dev",
            text="Yes! Cached in Neon Postgres and rendered with Roboto / JetBrainsMono 🚀",
            entities=[{"type": "italic", "offset": 0, "length": 4}],
            timestamp_label="14:10",
            media=MediaPreview(type="voice", duration=14),
        ),
    ]
    await renderer.emojis.prefetch_for_texts([i.text for i in items])
    spec = QuoteSpec(
        items=items,
        theme="telegram",
        font_name="Roboto",
        output_kind="sticker",
    )
    res = renderer.render(spec)
    (out_dir / "sample_quote.webp").write_bytes(res.data)
    print(f"Rendered sample_quote.webp: {res.width}x{res.height}, {len(res.data)} bytes, format={res.format}")

    cat = renderer.render_font_catalog(theme="telegram")
    (out_dir / "font_catalog.webp").write_bytes(cat.data)
    print(f"Rendered font_catalog.webp: {cat.width}x{cat.height}, {len(cat.data)} bytes")


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
