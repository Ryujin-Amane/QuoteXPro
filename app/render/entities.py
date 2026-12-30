from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PIL import ImageFont

from app.render.emoji import split_text_and_emojis


@dataclass(slots=True)
class TextRun:
    text: str
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strikethrough: bool = False
    code: bool = False
    pre: bool = False
    spoiler: bool = False
    link: bool = False
    blockquote: bool = False


@dataclass(slots=True)
class PositionedSegment:
    text: str
    run: TextRun
    width: float


@dataclass(slots=True)
class VisualLine:
    segments: list[PositionedSegment]
    is_blockquote: bool = False
    is_pre: bool = False
    height: float = 0.0


def utf16_offset_map(text: str) -> list[int]:
    """
    Build a mapping from UTF-16 code-unit index -> Python str character index.
    Telegram Bot API entity offsets and lengths are measured in UTF-16 code units,
    so emojis and non-BMP characters take 2 UTF-16 units instead of 1 Python char.
    """
    mapping: list[int] = [0]
    for py_idx, ch in enumerate(text):
        units = 2 if ord(ch) > 0xFFFF else 1
        if units == 2:
            mapping.append(py_idx)
        mapping.append(py_idx + 1)
    return mapping


def slice_utf16(text: str, offset: int, length: int, u16_map: list[int] | None = None) -> tuple[int, int]:
    """Convert a UTF-16 (offset, length) range into Python (start, end) indices."""
    if u16_map is None:
        u16_map = utf16_offset_map(text)
    max_u16 = len(u16_map) - 1
    start_u16 = max(0, min(offset, max_u16))
    end_u16 = max(start_u16, min(offset + length, max_u16))
    return u16_map[start_u16], u16_map[end_u16]


def build_styled_runs(text: str, entities: list[dict[str, Any]] | None) -> list[TextRun]:
    """
    Split `text` into contiguous TextRuns respecting overlapping Telegram entities.
    """
    if not text:
        return []
    if not entities:
        return [TextRun(text=text)]

    u16_map = utf16_offset_map(text)
    n = len(text)

    # Track active entity flags per character
    flags_per_char: list[dict[str, bool]] = [{} for _ in range(n)]
    boundaries: set[int] = {0, n}

    for ent in entities:
        etype = ent.get("type", "")
        offset = int(ent.get("offset", 0))
        length = int(ent.get("length", 0))
        if length <= 0:
            continue
        start, end = slice_utf16(text, offset, length, u16_map)
        if start >= end:
            continue
        boundaries.add(start)
        boundaries.add(end)

        flag_key: str | None = None
        if etype == "bold":
            flag_key = "bold"
        elif etype == "italic":
            flag_key = "italic"
        elif etype == "underline":
            flag_key = "underline"
        elif etype == "strikethrough":
            flag_key = "strikethrough"
        elif etype == "code":
            flag_key = "code"
        elif etype == "pre":
            flag_key = "pre"
        elif etype == "spoiler":
            flag_key = "spoiler"
        elif etype in {"text_link", "url", "mention", "text_mention", "hashtag", "cashtag", "email", "bot_command"}:
            flag_key = "link"
        elif etype in {"blockquote", "expandable_blockquote"}:
            flag_key = "blockquote"

        if flag_key:
            for idx in range(start, end):
                flags_per_char[idx][flag_key] = True
                if etype == "text_link":
                    flags_per_char[idx]["underline"] = True

    sorted_bounds = sorted(boundaries)
    runs: list[TextRun] = []
    for a, b in zip(sorted_bounds, sorted_bounds[1:], strict=False):
        if a >= b:
            continue
        f = flags_per_char[a]
        runs.append(
            TextRun(
                text=text[a:b],
                bold=f.get("bold", False),
                italic=f.get("italic", False),
                underline=f.get("underline", False),
                strikethrough=f.get("strikethrough", False),
                code=f.get("code", False),
                pre=f.get("pre", False),
                spoiler=f.get("spoiler", False),
                link=f.get("link", False),
                blockquote=f.get("blockquote", False),
            )
        )
    return runs


def measure_text(font: ImageFont.FreeTypeFont | ImageFont.ImageFont, s: str, *, emoji_size: int | None = None) -> float:
    if not s:
        return 0.0
    if emoji_size is not None:
        total = 0.0
        for chunk, is_em in split_text_and_emojis(s):
            if is_em:
                total += emoji_size * 1.06
            else:
                total += _measure_plain(font, chunk)
        return total
    return _measure_plain(font, s)


def _measure_plain(font: ImageFont.FreeTypeFont | ImageFont.ImageFont, s: str) -> float:
    if not s:
        return 0.0
    try:
        return float(font.getlength(s))
    except Exception:
        bbox = font.getbbox(s)
        return float(bbox[2] - bbox[0])


def wrap_runs(
    runs: list[TextRun],
    *,
    max_width: float,
    get_font_fn: Any,
    base_size: int,
    mono_size: int,
) -> list[VisualLine]:
    """
    Word-wrap styled TextRuns into VisualLines that fit within `max_width`.
    Handles explicit newlines, mixed styles on the same line, and long unbroken tokens.
    """
    if not runs:
        return []

    lines: list[VisualLine] = []
    current_segments: list[PositionedSegment] = []
    current_width: float = 0.0
    current_bq = False
    current_pre = False

    def flush_line() -> None:
        nonlocal current_segments, current_width, current_bq, current_pre
        lines.append(
            VisualLine(
                segments=current_segments,
                is_blockquote=current_bq,
                is_pre=current_pre,
                height=float(base_size) * 1.32,
            )
        )
        current_segments = []
        current_width = 0.0
        current_bq = False
        current_pre = False

    for run in runs:
        is_mono = run.code or run.pre
        font = get_font_fn(is_mono=is_mono, size=(mono_size if is_mono else base_size), bold=run.bold, italic=run.italic)

        # Split by explicit newlines first
        parts = run.text.split("\n")
        for part_idx, part in enumerate(parts):
            if part_idx > 0:
                flush_line()

            if not part:
                if run.blockquote:
                    current_bq = True
                if run.pre:
                    current_pre = True
                continue

            # Tokenize preserving spaces so spacing stays faithful
            tokens = _split_tokens(part)
            em_px = mono_size if is_mono else base_size
            for token in tokens:
                tok_w = measure_text(font, token, emoji_size=em_px)
                # Strip leading whitespace on a fresh wrapped line
                if not current_segments and token.isspace():
                    continue

                if current_width + tok_w <= max_width:
                    current_segments.append(PositionedSegment(text=token, run=run, width=tok_w))
                    current_width += tok_w
                    current_bq = current_bq or run.blockquote
                    current_pre = current_pre or run.pre
                elif tok_w > max_width:
                    # Break very long token (e.g., long URL) by character
                    for ch in token:
                        ch_w = measure_text(font, ch, emoji_size=em_px)
                        if current_width + ch_w > max_width and current_segments:
                            flush_line()
                        current_segments.append(PositionedSegment(text=ch, run=run, width=ch_w))
                        current_width += ch_w
                        current_bq = current_bq or run.blockquote
                        current_pre = current_pre or run.pre
                else:
                    if current_segments:
                        flush_line()
                    if token.isspace():
                        continue
                    current_segments.append(PositionedSegment(text=token, run=run, width=tok_w))
                    current_width += tok_w
                    current_bq = current_bq or run.blockquote
                    current_pre = current_pre or run.pre

    if current_segments or not lines:
        flush_line()
    return lines


def _split_tokens(text: str) -> list[str]:
    """Split text into alternating whitespace and non-whitespace tokens."""
    tokens: list[str] = []
    buf: list[str] = []
    in_space: bool | None = None
    for ch in text:
        sp = ch == " " or ch == "\t"
        if in_space is None or sp == in_space:
            buf.append(ch)
            in_space = sp
        else:
            tokens.append("".join(buf))
            buf = [ch]
            in_space = sp
    if buf:
        tokens.append("".join(buf))
    return tokens
