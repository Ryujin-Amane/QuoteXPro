from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ThemePalette:
    name: str
    description: str
    bubble_bg: tuple[int, int, int, int]
    bubble_border: tuple[int, int, int, int]
    reply_bg: tuple[int, int, int, int]
    reply_accent: tuple[int, int, int, int]
    text_primary: tuple[int, int, int, int]
    text_secondary: tuple[int, int, int, int]
    link_color: tuple[int, int, int, int]
    code_bg: tuple[int, int, int, int]
    code_text: tuple[int, int, int, int]
    spoiler_bg: tuple[int, int, int, int]
    quote_rail: tuple[int, int, int, int]
    quote_bg: tuple[int, int, int, int]
    photo_canvas_bg: tuple[int, int, int, int]
    sender_palette: tuple[tuple[int, int, int], ...]


TELEGRAM_SENDER_COLORS: tuple[tuple[int, int, int], ...] = (
    (255, 118, 117),  # coral red
    (253, 203, 110),  # warm amber
    (162, 155, 254),  # periwinkle
    (85, 239, 196),   # mint
    (116, 185, 255),  # sky blue
    (253, 121, 168),  # rose pink
    (129, 236, 236),  # cyan
)

LIGHT_SENDER_COLORS: tuple[tuple[int, int, int], ...] = (
    (204, 62, 68),
    (183, 108, 18),
    (102, 78, 186),
    (22, 138, 104),
    (27, 112, 194),
    (188, 53, 114),
    (22, 134, 150),
)


THEMES: dict[str, ThemePalette] = {
    "dark": ThemePalette(
        name="dark",
        description="Classic Quotly dark charcoal bubble",
        bubble_bg=(30, 34, 45, 250),
        bubble_border=(56, 63, 82, 200),
        reply_bg=(43, 49, 65, 235),
        reply_accent=(116, 185, 255, 255),
        text_primary=(245, 247, 252, 255),
        text_secondary=(152, 162, 184, 255),
        link_color=(110, 182, 255, 255),
        code_bg=(20, 23, 31, 255),
        code_text=(168, 224, 180, 255),
        spoiler_bg=(82, 90, 112, 255),
        quote_rail=(116, 185, 255, 255),
        quote_bg=(39, 45, 60, 220),
        photo_canvas_bg=(17, 20, 28, 255),
        sender_palette=TELEGRAM_SENDER_COLORS,
    ),
    "light": ThemePalette(
        name="light",
        description="Crisp white daylight bubble",
        bubble_bg=(255, 255, 255, 252),
        bubble_border=(220, 225, 235, 230),
        reply_bg=(240, 244, 250, 255),
        reply_accent=(43, 125, 224, 255),
        text_primary=(25, 29, 38, 255),
        text_secondary=(110, 120, 138, 255),
        link_color=(32, 112, 214, 255),
        code_bg=(238, 241, 247, 255),
        code_text=(168, 45, 92, 255),
        spoiler_bg=(188, 196, 212, 255),
        quote_rail=(43, 125, 224, 255),
        quote_bg=(242, 246, 252, 255),
        photo_canvas_bg=(229, 234, 243, 255),
        sender_palette=LIGHT_SENDER_COLORS,
    ),
    "telegram": ThemePalette(
        name="telegram",
        description="Telegram Desktop dark-blue bubble",
        bubble_bg=(33, 45, 59, 255),
        bubble_border=(48, 66, 86, 90),
        reply_bg=(44, 62, 82, 245),
        reply_accent=(106, 181, 247, 255),
        text_primary=(245, 248, 252, 255),
        text_secondary=(126, 148, 171, 255),
        link_color=(106, 181, 247, 255),
        code_bg=(23, 33, 43, 255),
        code_text=(144, 224, 239, 255),
        spoiler_bg=(60, 86, 112, 255),
        quote_rail=(106, 181, 247, 255),
        quote_bg=(40, 56, 74, 240),
        photo_canvas_bg=(15, 23, 33, 255),
        sender_palette=TELEGRAM_SENDER_COLORS,
    ),
    "midnight": ThemePalette(
        name="midnight",
        description="AMOLED pure black high contrast",
        bubble_bg=(14, 15, 19, 252),
        bubble_border=(46, 49, 60, 210),
        reply_bg=(26, 28, 36, 245),
        reply_accent=(162, 155, 254, 255),
        text_primary=(248, 249, 252, 255),
        text_secondary=(140, 146, 165, 255),
        link_color=(140, 175, 255, 255),
        code_bg=(25, 26, 33, 255),
        code_text=(253, 203, 110, 255),
        spoiler_bg=(64, 68, 84, 255),
        quote_rail=(162, 155, 254, 255),
        quote_bg=(22, 24, 31, 240),
        photo_canvas_bg=(6, 7, 10, 255),
        sender_palette=TELEGRAM_SENDER_COLORS,
    ),
    "sunset": ThemePalette(
        name="sunset",
        description="Warm plum and amber card",
        bubble_bg=(48, 27, 46, 250),
        bubble_border=(98, 53, 84, 210),
        reply_bg=(68, 38, 63, 235),
        reply_accent=(255, 177, 109, 255),
        text_primary=(255, 245, 240, 255),
        text_secondary=(208, 166, 184, 255),
        link_color=(255, 190, 130, 255),
        code_bg=(34, 19, 34, 255),
        code_text=(255, 214, 153, 255),
        spoiler_bg=(110, 68, 96, 255),
        quote_rail=(255, 177, 109, 255),
        quote_bg=(60, 33, 56, 235),
        photo_canvas_bg=(29, 15, 30, 255),
        sender_palette=TELEGRAM_SENDER_COLORS,
    ),
    "emerald": ThemePalette(
        name="emerald",
        description="Deep forest slate",
        bubble_bg=(20, 42, 36, 250),
        bubble_border=(43, 86, 73, 210),
        reply_bg=(29, 59, 50, 240),
        reply_accent=(85, 239, 196, 255),
        text_primary=(240, 250, 246, 255),
        text_secondary=(142, 184, 169, 255),
        link_color=(102, 235, 194, 255),
        code_bg=(14, 30, 25, 255),
        code_text=(168, 245, 210, 255),
        spoiler_bg=(56, 104, 88, 255),
        quote_rail=(85, 239, 196, 255),
        quote_bg=(25, 51, 44, 235),
        photo_canvas_bg=(11, 24, 20, 255),
        sender_palette=TELEGRAM_SENDER_COLORS,
    ),
}


def get_theme(name: str | None) -> ThemePalette:
    if not name:
        return THEMES["telegram"]
    return THEMES.get(name.strip().lower(), THEMES["telegram"])


def sender_color(palette: ThemePalette, sender_id: int) -> tuple[int, int, int, int]:
    hashed = (abs(sender_id) * 2654435761) >> 16
    idx = hashed % len(palette.sender_palette)
    r, g, b = palette.sender_palette[idx]
    return (r, g, b, 255)
