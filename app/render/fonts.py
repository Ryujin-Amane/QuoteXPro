from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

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
        path = self._fonts_dir / "NotoSans-Fallback.ttf"
        key = ("__unicode_fallback__", size, False, False)
        if key not in self._cache:
            if path.is_file():
                self._cache[key] = ImageFont.truetype(str(path), size=size, layout_engine=LAYOUT_ENGINE)
            else:
                return self.get_font(self._default_font, size)
        return self._cache[key]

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
