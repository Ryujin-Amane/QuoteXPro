from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image

from app.render.canvas import STICKER_MAX_BYTES, STICKER_MAX_SIDE, PillowQuoteRenderer
from app.render.renderer import MediaPreview, QuoteItem, QuoteSpec, ReplyPreview
from app.render.themes import THEMES


def test_render_sticker_dimensions_and_size_limit() -> None:
    renderer = PillowQuoteRenderer(Path("assets/fonts"))
    spec = QuoteSpec(
        items=[
            QuoteItem(
                sender_id=101,
                sender_name="Alice",
                sender_username="alice",
                text="Hello world! This is a test quote with bold and code.",
                entities=[
                    {"type": "bold", "offset": 0, "length": 5},
                    {"type": "code", "offset": 40, "length": 4},
                ],
                timestamp_label="12:34",
                reply_preview=ReplyPreview(sender_name="Bob", text="Original message"),
            )
        ],
        theme="dark",
        font_name="Roboto",
        output_kind="sticker",
    )
    out = renderer.render(spec)
    assert out.format == "WEBP"
    assert len(out.data) <= STICKER_MAX_BYTES
    assert max(out.width, out.height) == STICKER_MAX_SIDE
    assert min(out.width, out.height) <= STICKER_MAX_SIDE

    with Image.open(BytesIO(out.data)) as img:
        assert img.size == (out.width, out.height)


def test_render_all_themes_and_fonts() -> None:
    renderer = PillowQuoteRenderer(Path("assets/fonts"))
    for theme_name in THEMES:
        spec = QuoteSpec(
            items=[QuoteItem(sender_id=1, sender_name="User", text=f"Theme {theme_name}")],
            theme=theme_name,
            font_name="Roboto",
            output_kind="sticker",
        )
        out = renderer.render(spec)
        assert len(out.data) > 100
        assert max(out.width, out.height) == STICKER_MAX_SIDE

    families = renderer.fonts.list_families()
    assert len(families) >= 6
    for fam in families:
        out = renderer.render(
            QuoteSpec(
                items=[QuoteItem(sender_id=2, sender_name=fam.name, text="Font check 123")],
                font_name=fam.name,
                output_kind="sticker",
            )
        )
        assert max(out.width, out.height) == STICKER_MAX_SIDE


def test_render_font_catalog_and_photo_mode() -> None:
    renderer = PillowQuoteRenderer(Path("assets/fonts"))
    catalog = renderer.render_font_catalog(theme="telegram")
    assert catalog.format == "WEBP"
    assert max(catalog.width, catalog.height) == STICKER_MAX_SIDE

    photo = renderer.render(
        QuoteSpec(
            items=[
                QuoteItem(
                    sender_id=7,
                    sender_name="Media",
                    text="Voice note check",
                    media=MediaPreview(type="voice", duration=25),
                ),
                QuoteItem(
                    sender_id=8,
                    sender_name="Doc",
                    text="Attached spec",
                    media=MediaPreview(type="document", file_name="plan.pdf", file_size=245760),
                ),
            ],
            theme="sunset",
            output_kind="photo",
        )
    )
    assert photo.format == "PNG"
    assert len(photo.data) > 500


def test_render_stylized_unicode_sender_names() -> None:
    renderer = PillowQuoteRenderer(Path("assets/fonts"))
    for name in ("🪽 𝙺𝚊τє 🍷", "𓅓 𝖄𝖀𝕿𝕬", "ᴋᴀᴛᴇ", "ᏦᎪᎢᎬ"):
        chunks = renderer.fonts.split_by_font_coverage(
            name, renderer.fonts.get_font("Roboto", 28, bold=True), 28
        )
        rendered_text = "".join(t for t, _ in chunks)
        assert len(rendered_text.strip()) > 0
        out = renderer.render(
            QuoteSpec(
                items=[
                    QuoteItem(
                        sender_id=42,
                        sender_name=name,
                        sender_username="user",
                        text="/q",
                        timestamp_label="10:36",
                    )
                ],
                theme="telegram",
                font_name="Roboto",
                output_kind="sticker",
            )
        )
        assert out.format == "WEBP"
        assert max(out.width, out.height) == STICKER_MAX_SIDE
        assert len(out.data) > 1000


def test_render_arbitrary_named_and_hex_colors() -> None:
    renderer = PillowQuoteRenderer(Path("assets/fonts"))
    for color in ("white", "black", "red", "crimson", "skyblue", "gold", "mint", "#7c3aed"):
        out = renderer.render(
            QuoteSpec(
                items=[
                    QuoteItem(
                        sender_id=9,
                        sender_name="ColorTest",
                        text=f"Testing {color} quote",
                        reply_preview=ReplyPreview(sender_name="Bob", text="Reply preview"),
                    )
                ],
                theme=color,
                font_name="Roboto",
                output_kind="sticker",
            )
        )
        assert out.format == "WEBP"
        assert max(out.width, out.height) == STICKER_MAX_SIDE
        assert len(out.data) <= STICKER_MAX_BYTES
