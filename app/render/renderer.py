from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


@dataclass(slots=True)
class ReplyPreview:
    sender_name: str
    text: str
    sender_id: int = 0


@dataclass(slots=True)
class MediaPreview:
    type: str
    thumb_bytes: bytes | None = None
    width: int | None = None
    height: int | None = None
    duration: int | None = None
    file_name: str | None = None
    file_size: int | None = None
    title: str | None = None
    performer: str | None = None
    emoji: str | None = None
    question: str | None = None


@dataclass(slots=True)
class QuoteItem:
    sender_id: int
    sender_name: str
    sender_username: str | None = None
    avatar_bytes: bytes | None = None
    text: str = ""
    entities: list[dict[str, Any]] = field(default_factory=list)
    timestamp_label: str = ""
    reply_preview: ReplyPreview | None = None
    media: MediaPreview | None = None


@dataclass(slots=True)
class QuoteSpec:
    items: list[QuoteItem]
    theme: str = "dark"
    font_name: str = "Roboto"
    output_kind: Literal["sticker", "photo"] = "sticker"
    brand_label: str = "QuoteXPro"


@dataclass(slots=True)
class RenderOutput:
    data: bytes
    format: Literal["WEBP", "PNG"]
    width: int
    height: int
    fell_back_to_photo: bool = False


class Renderer(Protocol):
    """Abstract quote renderer interface (allows swapping Pillow -> Playwright later)."""

    def render(self, spec: QuoteSpec) -> RenderOutput:
        ...

    def render_font_catalog(self, theme: str = "dark") -> RenderOutput:
        ...
