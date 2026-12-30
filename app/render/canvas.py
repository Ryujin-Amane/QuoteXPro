from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from app.render.avatar import make_circular_avatar
from app.render.emoji import EmojiStore, split_text_and_emojis
from app.render.entities import VisualLine, build_styled_runs, measure_text, wrap_runs
from app.render.fonts import FontRegistry
from app.render.renderer import MediaPreview, QuoteItem, QuoteSpec, RenderOutput
from app.render.themes import ThemePalette, get_theme, sender_color

STICKER_MAX_SIDE = 512
STICKER_MAX_BYTES = 512 * 1024
PHOTO_MAX_SIDE = 1024


@dataclass(slots=True)
class _PreparedItem:
    item: QuoteItem
    show_header: bool
    has_tail: bool
    reply_name: str | None
    reply_lines: list[str]
    lines: list[VisualLine]
    media_height: int
    bubble_width: int
    bubble_height: int
    content_width: int
    inline_timestamp: bool
    show_timestamp: bool


class PillowQuoteRenderer:
    """
    2x-supersampled Pillow quote renderer.
    Produces 512px transparent-background WEBP stickers (or high-res PNG/WEBP photos)
    with Quotly-style avatars, reply bars, media bubbles, and bundled multi-font support.
    """

    # All layout metrics are defined at 2x supersample resolution for crisp text & rounded corners.
    CANVAS_PAD = 20
    AVATAR_SIZE = 74
    AVATAR_GAP = 18
    BUBBLE_MAX_WIDTH = 640
    BUBBLE_MIN_WIDTH = 160
    BUBBLE_PAD_X = 24
    BUBBLE_PAD_Y = 16
    BUBBLE_RADIUS = 32
    BUBBLE_GAP = 10

    NAME_SIZE = 28
    TEXT_SIZE = 30
    MONO_SIZE = 26
    META_SIZE = 20
    REPLY_SIZE = 24

    def __init__(
        self,
        fonts_dir: Path,
        emoji_dir: Path | None = None,
        default_font: str = "Roboto",
    ) -> None:
        self.fonts = FontRegistry(fonts_dir, default_font=default_font)
        self.emojis = EmojiStore(emoji_dir or (fonts_dir.parent / "emoji"))

    def render(self, spec: QuoteSpec) -> RenderOutput:
        palette = get_theme(spec.theme)
        canonical_font = self.fonts.resolve_name(spec.font_name)
        items = spec.items or [
            QuoteItem(sender_id=0, sender_name="QuoteXPro", text="(empty message)")
        ]

        prepared = [
            self._prepare_item(
                item=item,
                show_header=(
                    idx == 0
                    or items[idx - 1].sender_id != item.sender_id
                    or items[idx - 1].sender_name != item.sender_name
                ),
                has_tail=(
                    idx == len(items) - 1
                    or items[idx + 1].sender_id != item.sender_id
                    or items[idx + 1].sender_name != item.sender_name
                ),
                font_name=canonical_font,
                show_timestamp=(spec.output_kind != "sticker"),
            )
            for idx, item in enumerate(items)
        ]

        # Align bubble column cleanly next to the avatar column
        col_x = self.CANVAS_PAD + self.AVATAR_SIZE + self.AVATAR_GAP
        max_bubble_w = max(p.bubble_width for p in prepared)
        canvas_w = col_x + max_bubble_w + self.CANVAS_PAD
        total_bubbles_h = sum(p.bubble_height for p in prepared) + self.BUBBLE_GAP * (len(prepared) - 1)
        # Reserve bottom-right clearance in sticker mode so Telegram's own timestamp pill
        # (e.g. "3:50 PM") never overlaps the last line of message text.
        sticker_ts_clearance = 34 if spec.output_kind == "sticker" else 0
        canvas_h = self.CANVAS_PAD + total_bubbles_h + sticker_ts_clearance + self.CANVAS_PAD

        bg = (0, 0, 0, 0) if spec.output_kind == "sticker" else palette.photo_canvas_bg
        canvas = Image.new("RGBA", (canvas_w, canvas_h), bg)
        draw = ImageDraw.Draw(canvas)

        avatar_font = self.fonts.get_font(canonical_font, 30, bold=True)
        cur_y = self.CANVAS_PAD

        for p in prepared:
            if p.has_tail:
                av = make_circular_avatar(
                    size=self.AVATAR_SIZE,
                    sender_id=p.item.sender_id,
                    sender_name=p.item.sender_name,
                    avatar_bytes=p.item.avatar_bytes,
                    font=avatar_font,
                )
                av_y = cur_y + p.bubble_height - self.AVATAR_SIZE
                canvas.alpha_composite(av, (self.CANVAS_PAD, max(cur_y, av_y)))

            self._draw_bubble(canvas, draw, p, col_x, cur_y, palette, canonical_font)
            cur_y += p.bubble_height + self.BUBBLE_GAP

        return self._encode_output(canvas, spec.output_kind)

    def render_font_catalog(self, theme: str = "dark") -> RenderOutput:
        """Render a sticker showing every bundled font family in its own typeface."""
        palette = get_theme(theme)
        families = self.fonts.list_families()
        if not families:
            return self.render(
                QuoteSpec(
                    items=[QuoteItem(sender_id=1, sender_name="Fonts", text="No .ttf fonts found in assets/fonts/")],
                    theme=theme,
                )
            )

        width = 860
        pad = 28
        row_h = 84
        header_h = 66
        height = pad * 2 + header_h + len(families) * row_h

        canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(canvas)
        draw.rounded_rectangle(
            (8, 8, width - 8, height - 8),
            radius=32,
            fill=palette.bubble_bg,
            outline=palette.bubble_border,
            width=2,
        )

        title_font = self.fonts.get_font(None, 32, bold=True)
        sub_font = self.fonts.get_font(None, 20)
        draw.text((pad, pad), "Available Quote Fonts", fill=palette.reply_accent, font=title_font)
        draw.text((pad, pad + 38), "Use /q font <name> to switch", fill=palette.text_secondary, font=sub_font)

        y = pad + header_h + 12
        for idx, spec in enumerate(families):
            accent = sender_color(palette, idx + 1)
            # Subtle pill per font
            draw.rounded_rectangle(
                (pad - 6, y - 6, width - pad + 6, y + row_h - 14),
                radius=18,
                fill=palette.reply_bg,
            )
            label_font = self.fonts.get_font(spec.name, 26, bold=True)
            sample_font = self.fonts.get_font(spec.name, 24)
            badge_font = self.fonts.get_font("Roboto", 19)

            draw.text((pad + 12, y + 4), spec.name, fill=accent, font=label_font)
            hint_w = measure_text(badge_font, spec.style_hint)
            draw.text((width - pad - 12 - hint_w, y + 8), spec.style_hint, fill=palette.text_secondary, font=badge_font)
            draw.text(
                (pad + 12, y + 36),
                "The quick brown fox quotes 123!",
                fill=palette.text_primary,
                font=sample_font,
            )
            y += row_h

        return self._encode_output(canvas, "sticker")

    def _get_run_font(
        self,
        font_name: str,
        *,
        is_mono: bool,
        size: int,
        bold: bool,
        italic: bool,
    ) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        if is_mono:
            return self.fonts.get_monospace_font(size, bold=bold)
        return self.fonts.get_font(font_name, size, bold=bold, italic=italic)

    def _prepare_item(
        self,
        *,
        item: QuoteItem,
        show_header: bool,
        has_tail: bool,
        font_name: str,
        show_timestamp: bool = True,
    ) -> _PreparedItem:
        max_content_w = self.BUBBLE_MAX_WIDTH - self.BUBBLE_PAD_X * 2

        name_font = self.fonts.get_font(font_name, self.NAME_SIZE, bold=True)
        meta_font = self.fonts.get_font(font_name, self.META_SIZE)
        reply_font = self.fonts.get_font(font_name, self.REPLY_SIZE)
        reply_name_font = self.fonts.get_font(font_name, self.REPLY_SIZE, bold=True)

        header_w = 0.0
        if show_header:
            header_w = self._measure_rich_text(item.sender_name, name_font, self.NAME_SIZE)

        reply_name: str | None = None
        reply_lines: list[str] = []
        reply_w = 0.0
        if item.reply_preview is not None:
            reply_name = item.reply_preview.sender_name
            reply_w = self._measure_rich_text(reply_name, reply_name_font, self.REPLY_SIZE) + 28
            snippet = item.reply_preview.text.replace("\n", " ").strip() or "[Media]"
            if len(snippet) > 90:
                snippet = snippet[:87] + "..."
            r_runs = build_styled_runs(snippet, None)
            wrapped_r = wrap_runs(
                r_runs,
                max_width=max_content_w - 28,
                get_font_fn=lambda **kw: reply_font,
                base_size=self.REPLY_SIZE,
                mono_size=self.REPLY_SIZE,
            )
            for wl in wrapped_r[:2]:
                txt = "".join(seg.text for seg in wl.segments)
                reply_lines.append(txt)
                reply_w = max(reply_w, self._measure_rich_text(txt, reply_font, self.REPLY_SIZE) + 28)

        runs = build_styled_runs(item.text, item.entities)
        lines = wrap_runs(
            runs,
            max_width=max_content_w,
            get_font_fn=lambda **kw: self._get_run_font(font_name, **kw),
            base_size=self.TEXT_SIZE,
            mono_size=self.MONO_SIZE,
        )

        text_w = 0.0
        last_line_w = 0.0
        for idx_l, line in enumerate(lines):
            lw = sum(seg.width for seg in line.segments)
            if line.is_blockquote:
                lw += 20
            text_w = max(text_w, lw)
            if idx_l == len(lines) - 1:
                last_line_w = lw

        media_h = 0
        media_w = 0
        if item.media is not None:
            media_w, media_h = self._measure_media(item.media, max_content_w)

        ts_label = item.timestamp_label if show_timestamp else ""
        time_w = measure_text(meta_font, ts_label) if ts_label else 0.0
        inline_ts = bool(
            ts_label
            and lines
            and not lines[-1].is_pre
            and (last_line_w + 22 + time_w) <= max_content_w
        )
        effective_text_w = max(text_w, last_line_w + 22 + time_w) if inline_ts else text_w

        content_w = int(max(header_w, reply_w, effective_text_w, media_w, time_w + 8))
        content_w = max(self.BUBBLE_MIN_WIDTH - self.BUBBLE_PAD_X * 2, min(max_content_w, content_w))
        bubble_w = content_w + self.BUBBLE_PAD_X * 2

        # Compute vertical height
        h = self.BUBBLE_PAD_Y
        if show_header:
            h += self.NAME_SIZE + 8
        if reply_name is not None:
            h += 12 + self.REPLY_SIZE + (len(reply_lines) * int(self.REPLY_SIZE * 1.22)) + 14
        if media_h > 0:
            h += media_h + (12 if lines else 4)
        if lines:
            h += int(sum(line.height for line in lines))
        if ts_label and not inline_ts:
            h += 24
        h += self.BUBBLE_PAD_Y

        return _PreparedItem(
            item=item,
            show_header=show_header,
            has_tail=has_tail,
            reply_name=reply_name,
            reply_lines=reply_lines,
            lines=lines,
            media_height=media_h,
            bubble_width=bubble_w,
            bubble_height=h,
            content_width=content_w,
            inline_timestamp=inline_ts,
            show_timestamp=show_timestamp,
        )

    def _measure_media(self, media: MediaPreview, max_w: int) -> tuple[int, int]:
        if media.type in {"photo", "video", "animation", "video_note"}:
            if media.thumb_bytes:
                try:
                    with Image.open(BytesIO(media.thumb_bytes)) as im:
                        w, h = im.size
                        scale = min(max_w / max(1, w), 360 / max(1, h))
                        return max(180, int(w * scale)), max(120, int(h * scale))
                except Exception:
                    pass
            return min(max_w, 340), 190
        if media.type == "sticker":
            return 220, 220
        if media.type in {"voice", "audio"}:
            return min(max_w, 420), 76
        if media.type in {"document", "poll"}:
            return min(max_w, 440), 72
        return min(max_w, 340), 64

    def _draw_bubble(
        self,
        canvas: Image.Image,
        draw: ImageDraw.ImageDraw,
        p: _PreparedItem,
        x: int,
        y: int,
        palette: ThemePalette,
        font_name: str,
    ) -> None:
        r = self.BUBBLE_RADIUS
        x2 = x + p.bubble_width
        y2 = y + p.bubble_height
        # Telegram-style rounded bubble (square bottom-left corner when speech tail is attached)
        draw.rounded_rectangle(
            (x, y, x2, y2),
            radius=r,
            fill=palette.bubble_bg,
            corners=(True, True, True, not p.has_tail),
        )
        if p.has_tail:
            # Smooth bottom-left Telegram speech tail pointing toward the avatar
            tail = [
                (x, y2 - 22),
                (x - 12, y2),
                (x + 12, y2),
            ]
            draw.polygon(tail, fill=palette.bubble_bg)

        cx = x + self.BUBBLE_PAD_X
        cy = y + self.BUBBLE_PAD_Y

        name_font = self.fonts.get_font(font_name, self.NAME_SIZE, bold=True)
        meta_font = self.fonts.get_font(font_name, self.META_SIZE)
        reply_name_font = self.fonts.get_font(font_name, self.REPLY_SIZE, bold=True)
        reply_font = self.fonts.get_font(font_name, self.REPLY_SIZE)

        if p.show_header:
            name_col = sender_color(palette, p.item.sender_id)
            self._draw_text_with_emojis(
                canvas, draw, cx, cy, p.item.sender_name, name_col, name_font, self.NAME_SIZE
            )
            cy += self.NAME_SIZE + 8

        if p.reply_name is not None:
            r_h = 10 + self.REPLY_SIZE + len(p.reply_lines) * int(self.REPLY_SIZE * 1.22) + 8
            draw.rounded_rectangle(
                (cx, cy, cx + p.content_width, cy + r_h),
                radius=12,
                fill=palette.reply_bg,
            )
            # Flush Telegram-style vertical accent bar on the left edge
            draw.rounded_rectangle(
                (cx, cy + 2, cx + 6, cy + r_h - 2),
                radius=3,
                fill=palette.reply_accent,
            )
            self._draw_text_with_emojis(
                canvas, draw, cx + 16, cy + 6, p.reply_name, palette.reply_accent, reply_name_font, self.REPLY_SIZE
            )
            ry = cy + 6 + self.REPLY_SIZE + 4
            for rline in p.reply_lines:
                self._draw_text_with_emojis(
                    canvas, draw, cx + 16, ry, rline, palette.text_primary, reply_font, self.REPLY_SIZE
                )
                ry += int(self.REPLY_SIZE * 1.22)
            cy += r_h + 10

        if p.item.media is not None and p.media_height > 0:
            self._draw_media(canvas, draw, p.item.media, cx, cy, p.content_width, p.media_height, palette, font_name)
            cy += p.media_height + (14 if p.lines else 4)

        for line in p.lines:
            lx = cx
            if line.is_blockquote:
                draw.rounded_rectangle(
                    (cx, cy + 2, cx + p.content_width, cy + line.height - 2),
                    radius=6,
                    fill=palette.quote_bg,
                )
                draw.rounded_rectangle(
                    (cx, cy + 2, cx + 5, cy + line.height - 2),
                    radius=2,
                    fill=palette.quote_rail,
                )
                lx += 16
            elif line.is_pre:
                draw.rounded_rectangle(
                    (cx, cy + 1, cx + p.content_width, cy + line.height - 1),
                    radius=6,
                    fill=palette.code_bg,
                )
                lx += 8

            for seg in line.segments:
                run = seg.run
                is_mono = run.code or run.pre
                font_px = self.MONO_SIZE if is_mono else self.TEXT_SIZE
                font = self._get_run_font(
                    font_name,
                    is_mono=is_mono,
                    size=font_px,
                    bold=run.bold,
                    italic=run.italic,
                )

                if run.code and not line.is_pre:
                    draw.rounded_rectangle(
                        (lx - 3, cy + 2, lx + seg.width + 3, cy + line.height - 4),
                        radius=6,
                        fill=palette.code_bg,
                    )

                if run.spoiler:
                    # Render obscured spoiler pill
                    draw.rounded_rectangle(
                        (lx, cy + 3, lx + max(16, seg.width), cy + line.height - 5),
                        radius=8,
                        fill=palette.spoiler_bg,
                    )
                    lx += seg.width
                    continue

                if is_mono:
                    color = palette.code_text
                elif run.link:
                    color = palette.link_color
                else:
                    color = palette.text_primary

                self._draw_text_with_emojis(
                    canvas, draw, lx, cy + 2, seg.text, color, font, font_px
                )

                if run.underline:
                    uy = cy + self.TEXT_SIZE + 3
                    draw.line([(lx, uy), (lx + seg.width, uy)], fill=color, width=2)
                if run.strikethrough:
                    sy = cy + int(self.TEXT_SIZE * 0.56)
                    draw.line([(lx, sy), (lx + seg.width, sy)], fill=color, width=2)

                lx += seg.width
            cy += int(line.height)

        if p.item.timestamp_label and p.show_timestamp:
            tw = measure_text(meta_font, p.item.timestamp_label)
            tx = x + p.bubble_width - self.BUBBLE_PAD_X - tw
            if p.inline_timestamp and p.lines:
                ty = y + p.bubble_height - self.BUBBLE_PAD_Y - self.META_SIZE - 4
            else:
                ty = y + p.bubble_height - self.BUBBLE_PAD_Y - self.META_SIZE
            draw.text((tx, ty), p.item.timestamp_label, fill=palette.text_secondary, font=meta_font)

    def _draw_text_with_emojis(
        self,
        canvas: Image.Image,
        draw: ImageDraw.ImageDraw,
        x: float,
        y: float,
        text: str,
        color: tuple[int, int, int, int],
        font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
        px_size: int,
    ) -> float:
        cursor_x = x
        emoji_font = self.fonts.get_emoji_fallback_font(px_size)
        for chunk, is_em in split_text_and_emojis(text):
            if not is_em:
                for sub_text, sub_font in self.fonts.split_by_font_coverage(chunk, font, px_size):
                    draw.text((cursor_x, y), sub_text, fill=color, font=sub_font)
                    cursor_x += measure_text(sub_font, sub_text)
            else:
                em_img = self.emojis.get_cached(chunk)
                em_box = int(round(px_size * 1.02))
                if em_img is not None:
                    scaled = em_img.resize((em_box, em_box), Image.Resampling.LANCZOS)
                    canvas.alpha_composite(scaled, (int(round(cursor_x)), int(round(y + px_size * 0.06))))
                else:
                    draw.text((cursor_x, y), chunk, fill=color, font=emoji_font)
                cursor_x += px_size * 1.06
        return cursor_x

    def _measure_rich_text(
        self,
        text: str,
        font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
        px_size: int,
    ) -> float:
        total = 0.0
        for chunk, is_em in split_text_and_emojis(text):
            if not is_em:
                for sub_text, sub_font in self.fonts.split_by_font_coverage(chunk, font, px_size):
                    total += measure_text(sub_font, sub_text)
            else:
                total += px_size * 1.06
        return total

    def _draw_media(
        self,
        canvas: Image.Image,
        draw: ImageDraw.ImageDraw,
        media: MediaPreview,
        x: int,
        y: int,
        max_w: int,
        h: int,
        palette: ThemePalette,
        font_name: str,
    ) -> None:
        title_font = self.fonts.get_font(font_name, 23, bold=True)
        sub_font = self.fonts.get_font(font_name, 19)

        if media.type in {"photo", "video", "animation", "video_note", "sticker"}:
            target_w = min(max_w, h if media.type == "sticker" else max_w)
            if media.thumb_bytes:
                try:
                    with Image.open(BytesIO(media.thumb_bytes)) as raw:
                        im = raw.convert("RGBA")
                        if media.type == "sticker":
                            im.thumbnail((target_w, h), Image.Resampling.LANCZOS)
                            canvas.alpha_composite(im, (x, y))
                            return
                        fitted = ImageOps.fit(im, (max_w, h), method=Image.Resampling.LANCZOS)
                        mask = Image.new("L", (max_w, h), 0)
                        ImageDraw.Draw(mask).rounded_rectangle((0, 0, max_w, h), radius=18, fill=255)
                        canvas.paste(fitted, (x, y), mask)
                        if media.type in {"video", "animation", "video_note"}:
                            self._draw_play_badge(draw, x, y, max_w, h, media.duration, sub_font)
                        return
                except Exception:
                    pass

            # Clean placeholder card when thumbnail bytes couldn't be fetched
            draw.rounded_rectangle((x, y, x + max_w, y + h), radius=18, fill=palette.reply_bg)
            label = f"[{media.type.replace('_', ' ').title()}]"
            if media.emoji:
                label = f"{media.emoji} Sticker"
            draw.text((x + 20, y + h // 2 - 12), label, fill=palette.text_secondary, font=title_font)
            return

        if media.type in {"voice", "audio"}:
            draw.rounded_rectangle((x, y, x + max_w, y + h), radius=18, fill=palette.reply_bg)
            # Play circle
            draw.ellipse((x + 14, y + 14, x + 62, y + 62), fill=palette.reply_accent)
            draw.polygon([(x + 33, y + 27), (x + 33, y + 49), (x + 49, y + 38)], fill=(255, 255, 255, 255))
            if media.type == "voice":
                # Simulated crisp waveform bars
                bars = [12, 22, 30, 18, 28, 36, 20, 14, 26, 34, 24, 16, 28, 20, 12, 24, 18, 10]
                bx = x + 78
                for bar_h in bars:
                    if bx + 8 > x + max_w - 86:
                        break
                    top = y + 38 - bar_h // 2
                    draw.rounded_rectangle((bx, top, bx + 5, top + bar_h), radius=2, fill=palette.reply_accent)
                    bx += 11
                dur_label = _fmt_duration(media.duration or 0)
                draw.text((x + max_w - 72, y + 27), dur_label, fill=palette.text_secondary, font=sub_font)
            else:
                track = (media.title or "Audio Track")[:34]
                artist = (media.performer or _fmt_duration(media.duration or 0))[:34]
                draw.text((x + 78, y + 15), track, fill=palette.text_primary, font=title_font)
                draw.text((x + 78, y + 43), artist, fill=palette.text_secondary, font=sub_font)
            return

        if media.type == "document":
            draw.rounded_rectangle((x, y, x + max_w, y + h), radius=18, fill=palette.reply_bg)
            draw.rounded_rectangle((x + 14, y + 14, x + 58, y + 58), radius=12, fill=palette.reply_accent)
            draw.text((x + 24, y + 25), "DOC", fill=(255, 255, 255, 255), font=sub_font)
            fname = (media.file_name or "Document")[:32]
            fsize = _fmt_bytes(media.file_size or 0)
            draw.text((x + 72, y + 13), fname, fill=palette.text_primary, font=title_font)
            draw.text((x + 72, y + 41), fsize, fill=palette.text_secondary, font=sub_font)
            return

        if media.type == "poll":
            draw.rounded_rectangle((x, y, x + max_w, y + h), radius=18, fill=palette.reply_bg)
            q = (media.question or "Poll")[:36]
            draw.text((x + 18, y + 14), "Poll", fill=palette.reply_accent, font=sub_font)
            draw.text((x + 18, y + 38), q, fill=palette.text_primary, font=title_font)

    @staticmethod
    def _draw_play_badge(
        draw: ImageDraw.ImageDraw,
        x: int,
        y: int,
        w: int,
        h: int,
        duration: int | None,
        font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    ) -> None:
        cx, cy = x + w // 2, y + h // 2
        r = 28
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(0, 0, 0, 155))
        draw.polygon([(cx - 8, cy - 13), (cx - 8, cy + 13), (cx + 14, cy)], fill=(255, 255, 255, 240))
        if duration is not None:
            label = _fmt_duration(duration)
            draw.rounded_rectangle((x + 12, y + 12, x + 78, y + 40), radius=10, fill=(0, 0, 0, 165))
            draw.text((x + 20, y + 16), label, fill=(255, 255, 255, 255), font=font)

    @staticmethod
    def _encode_output(canvas: Image.Image, kind: str) -> RenderOutput:
        w, h = canvas.size
        if kind == "sticker":
            # Telegram static sticker rule: one side MUST be 512px, other <= 512px
            scale = STICKER_MAX_SIDE / max(w, h)
            new_w = max(1, int(round(w * scale)))
            new_h = max(1, int(round(h * scale)))
            # Snap dominant side to exact 512 to satisfy WEBP_BAD_DIMENSIONS
            if w >= h:
                new_w = STICKER_MAX_SIDE
            else:
                new_h = STICKER_MAX_SIDE

            resized = canvas.resize((new_w, new_h), Image.Resampling.LANCZOS)

            # Try lossless first
            buf = BytesIO()
            resized.save(buf, format="WEBP", lossless=True, method=6)
            data = buf.getvalue()
            if len(data) <= STICKER_MAX_BYTES:
                return RenderOutput(data=data, format="WEBP", width=new_w, height=new_h)

            # Ladder down lossy quality to stay <= 512 KB
            for q in (92, 82, 70, 58):
                buf = BytesIO()
                resized.save(buf, format="WEBP", lossless=False, quality=q, method=6)
                data = buf.getvalue()
                if len(data) <= STICKER_MAX_BYTES:
                    return RenderOutput(data=data, format="WEBP", width=new_w, height=new_h)

            # Ultra-long edge case: fall back to PNG photo
            buf = BytesIO()
            resized.save(buf, format="PNG", optimize=True)
            return RenderOutput(
                data=buf.getvalue(),
                format="PNG",
                width=new_w,
                height=new_h,
                fell_back_to_photo=True,
            )

        # Photo output mode
        if max(w, h) > PHOTO_MAX_SIDE:
            scale = PHOTO_MAX_SIDE / max(w, h)
            w = max(1, int(round(w * scale)))
            h = max(1, int(round(h * scale)))
            canvas = canvas.resize((w, h), Image.Resampling.LANCZOS)

        buf = BytesIO()
        canvas.save(buf, format="PNG", optimize=True)
        return RenderOutput(data=buf.getvalue(), format="PNG", width=w, height=h)


def _fmt_duration(seconds: int) -> str:
    mins, secs = divmod(max(0, seconds), 60)
    return f"{mins}:{secs:02d}"


def _fmt_bytes(size: int) -> str:
    if size <= 0:
        return "File"
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"
