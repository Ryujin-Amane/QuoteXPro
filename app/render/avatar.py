from __future__ import annotations

from io import BytesIO

from PIL import Image, ImageDraw, ImageFont, ImageOps

AVATAR_GRADIENTS: tuple[tuple[tuple[int, int, int], tuple[int, int, int]], ...] = (
    ((255, 118, 117), (214, 48, 49)),
    ((253, 203, 110), (225, 112, 85)),
    ((162, 155, 254), (108, 92, 231)),
    ((85, 239, 196), (0, 184, 148)),
    ((116, 185, 255), (9, 132, 227)),
    ((253, 121, 168), (232, 67, 147)),
    ((129, 236, 236), (0, 206, 201)),
)


def _initials(name: str) -> str:
    # Keep only alphanumeric characters so emojis/symbols don't become tofu boxes in avatar circles
    cleaned_words: list[str] = []
    for word in name.strip().split():
        letters = "".join(ch for ch in word if ch.isalnum() and ord(ch) < 0x2000)
        if letters:
            cleaned_words.append(letters)
    if not cleaned_words:
        return "?"
    if len(cleaned_words) == 1:
        return cleaned_words[0][0].upper()
    return (cleaned_words[0][0] + cleaned_words[-1][0]).upper()


def make_circular_avatar(
    *,
    size: int,
    sender_id: int,
    sender_name: str,
    avatar_bytes: bytes | None,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
) -> Image.Image:
    """Create a crisp anti-aliased circular RGBA avatar (photo or gradient initials fallback)."""
    # Render mask at 2x for smooth anti-aliased edges
    hi = size * 2
    mask_hi = Image.new("L", (hi, hi), 0)
    mask_draw = ImageDraw.Draw(mask_hi)
    mask_draw.ellipse((0, 0, hi - 1, hi - 1), fill=255)
    mask = mask_hi.resize((size, size), Image.Resampling.LANCZOS)

    img: Image.Image | None = None
    if avatar_bytes:
        try:
            opened = Image.open(BytesIO(avatar_bytes)).convert("RGBA")
            img = ImageOps.fit(opened, (size, size), method=Image.Resampling.LANCZOS)
        except Exception:
            img = None

    if img is None:
        hashed = (abs(sender_id) * 2654435761) >> 16
        top_c, bot_c = AVATAR_GRADIENTS[hashed % len(AVATAR_GRADIENTS)]
        img = Image.new("RGBA", (size, size))
        draw = ImageDraw.Draw(img)
        for y in range(size):
            t = y / max(1, size - 1)
            r = int(top_c[0] * (1 - t) + bot_c[0] * t)
            g = int(top_c[1] * (1 - t) + bot_c[1] * t)
            b = int(top_c[2] * (1 - t) + bot_c[2] * t)
            draw.line([(0, y), (size, y)], fill=(r, g, b, 255))

        label = _initials(sender_name)
        bbox = draw.textbbox((0, 0), label, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        tx = (size - tw) / 2 - bbox[0]
        ty = (size - th) / 2 - bbox[1]
        draw.text((tx, ty), label, fill=(255, 255, 255, 255), font=font)

    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out
