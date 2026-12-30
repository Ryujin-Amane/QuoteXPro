from __future__ import annotations

from pathlib import Path

from app.render.entities import build_styled_runs, slice_utf16, utf16_offset_map, wrap_runs
from app.render.fonts import FontRegistry


def test_utf16_emoji_offsets() -> None:
    text = "Hi 🚀 bold!"
    # "Hi " = 3 UTF-16 units, "🚀" = 2 UTF-16 units, " " = 1 -> "bold!" starts at UTF-16 offset 6
    u16_map = utf16_offset_map(text)
    start, end = slice_utf16(text, 6, 4, u16_map)
    assert text[start:end] == "bold"


def test_build_styled_runs_overlapping_entities() -> None:
    text = "hello world"
    entities = [
        {"type": "bold", "offset": 0, "length": 11},
        {"type": "italic", "offset": 6, "length": 5},
    ]
    runs = build_styled_runs(text, entities)
    assert len(runs) == 2
    assert runs[0].text == "hello "
    assert runs[0].bold is True
    assert runs[0].italic is False
    assert runs[1].text == "world"
    assert runs[1].bold is True
    assert runs[1].italic is True


def test_build_styled_runs_all_entity_types() -> None:
    text = "a b c d e f g h"
    entities = [
        {"type": "underline", "offset": 0, "length": 1},
        {"type": "strikethrough", "offset": 2, "length": 1},
        {"type": "code", "offset": 4, "length": 1},
        {"type": "pre", "offset": 6, "length": 1},
        {"type": "spoiler", "offset": 8, "length": 1},
        {"type": "text_link", "offset": 10, "length": 1},
        {"type": "blockquote", "offset": 12, "length": 1},
        {"type": "mention", "offset": 14, "length": 1},
    ]
    runs = build_styled_runs(text, entities)
    by_text = {r.text: r for r in runs}
    assert by_text["a"].underline is True
    assert by_text["b"].strikethrough is True
    assert by_text["c"].code is True
    assert by_text["d"].pre is True
    assert by_text["e"].spoiler is True
    assert by_text["f"].link is True and by_text["f"].underline is True
    assert by_text["g"].blockquote is True
    assert by_text["h"].link is True


def test_wrap_runs_long_unbroken_token() -> None:
    registry = FontRegistry(Path("assets/fonts"))
    font = registry.get_font("Roboto", 28)
    long_url = "https://example.com/" + "a" * 120
    runs = build_styled_runs(long_url, [{"type": "url", "offset": 0, "length": len(long_url)}])
    lines = wrap_runs(
        runs,
        max_width=300.0,
        get_font_fn=lambda **_kw: font,
        base_size=28,
        mono_size=24,
    )
    assert len(lines) > 1
    reconstructed = "".join(seg.text for line in lines for seg in line.segments)
    assert reconstructed == long_url
