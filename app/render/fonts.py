from __future__ import annotations

import logging
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from fontTools.ttLib import TTFont
from PIL import ImageFont, features

logger = logging.getLogger(__name__)

HAS_RAQM: bool = bool(features.check("raqm"))
LAYOUT_ENGINE = ImageFont.Layout.RAQM if HAS_RAQM else ImageFont.Layout.BASIC


@dataclass(slots=True)
class FontFamilySpec:
    name: str
    regular_path: Path
    bold_path: Path | None = None
    italic_path: Path | None = None
    bold_italic_path: Path | None = None
    style_hint: str = "Sans"


_STYLE_HINTS: dict[str, str] = {
    "roboto": "Clean Sans",
    "jetbrainsmono": "Monospace",
    "merriweather": "Editorial Serif",
    "fredoka": "Rounded",
    "oswald": "Condensed Display",
    "caveat": "Handwritten",
}


_STYLIZED_CHAR_MAP: dict[str, str] = {
    # Small caps & phonetic extensions commonly used in Telegram names
    "ᴀ": "A", "ʙ": "B", "ᴄ": "C", "ᴅ": "D", "ᴇ": "E", "ꜰ": "F", "ɢ": "G",
    "ʜ": "H", "ɪ": "I", "ᴊ": "J", "ᴋ": "K", "ʟ": "L", "ᴍ": "M", "ɴ": "N",
    "ᴏ": "O", "ᴘ": "P", "ǫ": "Q", "ʀ": "R", "ꜱ": "S", "ᴛ": "T", "ᴜ": "U",
    "ᴠ": "V", "ᴡ": "W", "x": "X", "ʏ": "Y", "ᴢ": "Z",
    "ᴁ": "AE", "ᴃ": "B", "ᴆ": "D", "ᴈ": "e", "ᴉ": "i", "ᴌ": "L", "ᴎ": "N",
    "ᴐ": "O", "ᴑ": "o", "ᴔ": "oe", "ᴙ": "R", "ᴚ": "R", "ᴟ": "m", "ᴦ": "G",
    "ᴧ": "L", "ᴨ": "P", "ᴩ": "R", "ᴪ": "Y", "ᴫ": "L",
    # Common Cherokee / Canadian / lookalike letters used in aesthetic names
    "Ꭺ": "A", "Ꮐ": "G", "Ꮋ": "H", "Ꭻ": "J", "Ꮶ": "K", "Ꮮ": "L", "Ꮇ": "M",
    "Ν": "N", "Ꮎ": "O", "Ꮲ": "P", "Ꭱ": "R", "Ꮥ": "S", "Ꭲ": "T", "Ꮩ": "V",
    "Ꮤ": "W", "Ᏺ": "Y", "Ꮓ": "Z", "ꮑ": "n", "ꭰ": "a", "ꮋ": "h", "ꭲ": "t",
    "ꮃ": "w", "ꭶ": "f", "ꭺ": "a", "ꮐ": "m", "ꮜ": "u", "ꮞ": "v",
}


class FontRegistry:
    """
    Scans assets/fonts/ for .ttf/.otf files so dropping a new font into
    assets/fonts/ automatically registers it for /q font and rendering.
    """

    def __init__(self, fonts_dir: Path, default_font: str = "Roboto") -> None:
        self._fonts_dir = fonts_dir
        self._default_font = default_font
        self._families: dict[str, FontFamilySpec] = {}
        self._alias_map: dict[str, str] = {}
        self._cache: dict[tuple[str, int, bool, bool], ImageFont.FreeTypeFont] = {}
        self._cmaps: dict[Path, set[int]] = {}
        self.reload()

    def reload(self) -> None:
        self._families.clear()
        self._alias_map.clear()
        self._cache.clear()

        if not self._fonts_dir.exists():
            logger.warning("Fonts directory %s does not exist", self._fonts_dir)
            return

        files = sorted(
            p
            for p in self._fonts_dir.iterdir()
            if p.is_file()
            and p.suffix.lower() in {".ttf", ".otf"}
            and not p.stem.lower().endswith("-fallback")
        )
        grouped: dict[str, dict[str, Path]] = {}

        for path in files:
            stem = path.stem
            lower = stem.lower()
            if lower.endswith("-bolditalic"):
                family = stem[: -len("-bolditalic")]
                variant = "bold_italic"
            elif lower.endswith("-bold"):
                family = stem[: -len("-bold")]
                variant = "bold"
            elif lower.endswith("-italic"):
                family = stem[: -len("-italic")]
                variant = "italic"
            elif lower.endswith("-regular"):
                family = stem[: -len("-regular")]
                variant = "regular"
            else:
                family = stem
                variant = "regular"

            grouped.setdefault(family, {})[variant] = path

        for family, variants in grouped.items():
            regular = variants.get("regular") or next(iter(variants.values()))
            hint = _STYLE_HINTS.get(family.lower(), "Custom")
            spec = FontFamilySpec(
                name=family,
                regular_path=regular,
                bold_path=variants.get("bold"),
                italic_path=variants.get("italic"),
                bold_italic_path=variants.get("bold_italic"),
                style_hint=hint,
            )
            self._families[family] = spec
            self._alias_map[family.lower()] = family

        logger.info("Loaded %d font families: %s", len(self._families), list(self._families.keys()))

    def list_families(self) -> list[FontFamilySpec]:
        return sorted(self._families.values(), key=lambda f: f.name.lower())

    def resolve_name(self, name: str | None) -> str:
        if name:
            key = name.strip().lower()
            if key in self._alias_map:
                return self._alias_map[key]
            # Partial prefix match for ergonomic /q font typing (e.g. "jet" -> "JetBrainsMono")
            for alias, canonical in self._alias_map.items():
                if alias.startswith(key) or key in alias:
                    return canonical
        if self._default_font.lower() in self._alias_map:
            return self._alias_map[self._default_font.lower()]
        if self._families:
            return next(iter(self._families))
        return "default"

    def get_font(
        self,
        family_name: str | None,
        size: int,
        *,
        bold: bool = False,
        italic: bool = False,
    ) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        canonical = self.resolve_name(family_name)
        cache_key = (canonical, size, bold, italic)
        if cache_key in self._cache:
            return self._cache[cache_key]

        spec = self._families.get(canonical)
        if spec is None:
            return ImageFont.load_default()

        path = spec.regular_path
        used_bold_file = False
        if bold and italic and spec.bold_italic_path:
            path = spec.bold_italic_path
            used_bold_file = True
        elif bold and spec.bold_path:
            path = spec.bold_path
            used_bold_file = True
        elif italic and spec.italic_path:
            path = spec.italic_path

        font = ImageFont.truetype(str(path), size=size, layout_engine=LAYOUT_ENGINE)

        # If this is a variable font and bold was requested without a separate Bold file,
        # select its "Bold" (or "SemiBold") variation axis so bold text genuinely gets thicker.
        if bold and not used_bold_file:
            self._try_apply_variation(font, ("Bold", "SemiBold", "ExtraBold"))
        elif not bold:
            self._try_apply_variation(font, ("Regular",))

        self._cache[cache_key] = font
        return font

    def get_monospace_font(self, size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        if "jetbrainsmono" in self._alias_map:
            return self.get_font("JetBrainsMono", size, bold=bold)
        return self.get_font(self._default_font, size, bold=bold)

    def get_emoji_fallback_font(self, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        path = self._fonts_dir / "NotoEmoji-Fallback.ttf"
        key = ("__emoji_fallback__", size, False, False)
        if key not in self._cache:
            if path.is_file():
                self._cache[key] = ImageFont.truetype(str(path), size=size, layout_engine=LAYOUT_ENGINE)
            else:
                return self.get_font(self._default_font, size)
        return self._cache[key]

    def get_unicode_fallback_font(self, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        return self._get_fallback_by_filename("NotoSans-Fallback.ttf", size)

    def _get_fallback_by_filename(
        self, filename: str, size: int
    ) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        path = self._fonts_dir / filename
        key = (f"__fb_{filename}__", size, False, False)
        if key not in self._cache:
            if path.is_file():
                self._cache[key] = ImageFont.truetype(str(path), size=size, layout_engine=LAYOUT_ENGINE)
            else:
                return self.get_font(self._default_font, size)
        return self._cache[key]

    def _get_cmap(self, path: Path) -> set[int]:
        if path not in self._cmaps:
            try:
                with TTFont(str(path), lazy=True) as tt:
                    cmap = tt.getBestCmap() or {}
                    self._cmaps[path] = set(cmap.keys())
            except Exception:
                self._cmaps[path] = set()
        return self._cmaps[path]

    def split_by_font_coverage(
        self,
        text: str,
        primary_font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
        size: int,
    ) -> list[tuple[str, ImageFont.FreeTypeFont | ImageFont.ImageFont]]:
        """
        Split `text` into contiguous (substring, font) pairs so fancy Unicode
        names (e.g. mathematical bold/monospace, Greek, Cyrillic, symbols)
        use a fallback font that actually contains the glyph instead of drawing tofu boxes.
        """
        if not text:
            return []

        primary_path = Path(getattr(primary_font, "path", "")) if hasattr(primary_font, "path") else None
        primary_cmap = self._get_cmap(primary_path) if primary_path and primary_path.is_file() else None

        fallback_names = (
            "NotoSans-Fallback.ttf",
            "NotoSansMath-Fallback.ttf",
            "NotoSansSymbols2-Fallback.ttf",
        )
        fallbacks: list[tuple[set[int], ImageFont.FreeTypeFont | ImageFont.ImageFont]] = []
        for fname in fallback_names:
            fpath = self._fonts_dir / fname
            if fpath.is_file():
                fallbacks.append((self._get_cmap(fpath), self._get_fallback_by_filename(fname, size)))

        chunks: list[tuple[str, ImageFont.FreeTypeFont | ImageFont.ImageFont]] = []
        buf: list[str] = []
        cur_font: ImageFont.FreeTypeFont | ImageFont.ImageFont = primary_font

        for ch in text:
            cp = ord(ch)
            # Whitespace/control chars stay with the current font
            if cp < 32 or ch.isspace() or primary_cmap is None or cp in primary_cmap:
                chosen = primary_font
            else:
                chosen = None
                for cmap, fb_font in fallbacks:
                    if cp in cmap:
                        chosen = fb_font
                        break
                if chosen is None:
                    # Try explicit stylized-letter map, then NFKC normalization
                    mapped = _STYLIZED_CHAR_MAP.get(ch)
                    norm = mapped if mapped is not None else unicodedata.normalize("NFKC", ch)
                    if norm and norm != ch:
                        for nch in norm:
                            ncp = ord(nch)
                            if primary_cmap is None or ncp in primary_cmap:
                                n_chosen = primary_font
                            else:
                                n_chosen = next((fb for cm, fb in fallbacks if ncp in cm), None)
                            if n_chosen is not None:
                                if n_chosen is cur_font:
                                    buf.append(nch)
                                else:
                                    if buf:
                                        chunks.append(("".join(buf), cur_font))
                                    buf = [nch]
                                    cur_font = n_chosen
                    elif cp < 0x2000:
                        # Never drop basic/Latin/Greek/Cyrillic characters
                        if cur_font is primary_font:
                            buf.append(ch)
                        else:
                            if buf:
                                chunks.append(("".join(buf), cur_font))
                            buf = [ch]
                            cur_font = primary_font
                    continue

            if chosen is cur_font:
                buf.append(ch)
            else:
                if buf:
                    chunks.append(("".join(buf), cur_font))
                buf = [ch]
                cur_font = chosen

        if buf:
            chunks.append(("".join(buf), cur_font))
        return chunks

    @staticmethod
    def _try_apply_variation(font: ImageFont.FreeTypeFont, candidates: tuple[str, ...]) -> None:
        try:
            raw_names = font.get_variation_names()
        except Exception:
            return
        names = [n.decode("utf-8", errors="ignore") if isinstance(n, bytes) else str(n) for n in raw_names]
        for target in candidates:
            if target in names:
                try:
                    font.set_variation_by_name(target)
                    return
                except Exception:
                    continue
