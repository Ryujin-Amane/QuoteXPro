from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from dataclasses import dataclass
from typing import Literal

import aiohttp
from aiogram import Bot, F, Router, types
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.filters import Command, CommandObject
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.middlewares.cache_observer import CacheObserverMiddleware
from app.cache.extractor import extract_message_snapshots
from app.cache.message_store import (
    get_chat_stats,
    get_connected_reply_pair,
    get_global_cached_count,
    get_message,
    get_reply_chain,
    get_window_messages,
    purge_chat_cache,
)
from app.cache.sender_store import set_sender_opted_out
from app.cache.writer_queue import CacheWriterQueue
from app.config import Settings
from app.db.models import Message
from app.db.session import ping_db
from app.render.canvas import PillowQuoteRenderer
from app.render.themes import THEMES
from app.services.files import TelegramFileClient
from app.services.quote_service import build_quote_spec_from_messages, render_spec_sync
from app.services.rate_limit import RateLimiter
from app.services.render_cache_repo import RenderCacheRepository
from app.services.settings_service import (
    ensure_chat_and_settings,
    increment_quote_count,
    set_chat_enabled,
    update_chat_font,
    update_chat_output_mode,
    update_chat_theme,
)
from app.utils.hashing import stable_hash
from app.utils.logging import new_correlation_id

logger = logging.getLogger(__name__)

_TME_PRIVATE_RE = re.compile(r"https?://t\.me/c/(\d+)/(\d+)")
_TME_PUBLIC_RE = re.compile(r"https?://t\.me/([A-Za-z0-9_]+)/(\d+)")


@dataclass(slots=True)
class ParsedQuoteCommand:
    action: str
    arg: str | None = None
    count: int = 1


def parse_tme_link(url: str) -> tuple[int | None, int | None]:
    """
    Parse a t.me message link.
    Returns (chat_id_or_none, message_id) for t.me/c/<id>/<msg_id> links.
    Public username links return (None, msg_id) since username -> chat_id may not match.
    """
    m = _TME_PRIVATE_RE.search(url)
    if m:
        raw_chat = int(m.group(1))
        msg_id = int(m.group(2))
        return int(f"-100{raw_chat}"), msg_id
    m_pub = _TME_PUBLIC_RE.search(url)
    if m_pub:
        return None, int(m_pub.group(2))
    return None, None


def parse_quote_args(raw_args: str | None) -> ParsedQuoteCommand:
    """Parse `/q ...` arguments into a structured command."""
    tokens = (raw_args or "").strip().split()
    if not tokens:
        return ParsedQuoteCommand(action="single")

    first = tokens[0].lower()
    rest = " ".join(tokens[1:]).strip() or None

    if first == "r":
        return ParsedQuoteCommand(action="reply_chain", count=1)
    if first.startswith("r") and first[1:].isdigit():
        depth = max(1, min(int(first[1:]), 5))
        return ParsedQuoteCommand(action="reply_chain", count=depth)
    if first == "n":
        n = int(tokens[1]) if len(tokens) > 1 and tokens[1].isdigit() else 5
        return ParsedQuoteCommand(action="window", count=max(1, min(n, 15)))
    if first.isdigit():
        return ParsedQuoteCommand(action="window", count=max(1, min(int(first), 15)))
    if first in {"font", "theme", "mode", "on", "off", "stats", "purge", "optout", "diag", "link", "help"}:
        return ParsedQuoteCommand(action=first, arg=rest)
    if _TME_PRIVATE_RE.search(tokens[0]) or _TME_PUBLIC_RE.search(tokens[0]):
        return ParsedQuoteCommand(action="link", arg=tokens[0])

    return ParsedQuoteCommand(action="help")


def build_quote_router(
    *,
    bot: Bot,
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    renderer: PillowQuoteRenderer,
    writer_queue: CacheWriterQueue,
    render_cache: RenderCacheRepository,
    rate_limiter: RateLimiter,
    file_client: TelegramFileClient,
    aiohttp_session: aiohttp.ClientSession,
    observer: CacheObserverMiddleware,
) -> Router:
    router = Router(name="quotexpro")
    render_sem = asyncio.Semaphore(settings.render_concurrency)
    bot_id_cache: dict[str, int] = {}

    async def _get_bot_id() -> int:
        if "id" not in bot_id_cache:
            me = await bot.get_me()
            bot_id_cache["id"] = me.id
        return bot_id_cache["id"]

    async def _is_admin(message: types.Message) -> bool:
        if message.chat.type == ChatType.PRIVATE:
            return True
        if not message.from_user:
            return False
        try:
            member = await bot.get_chat_member(message.chat.id, message.from_user.id)
            return member.status in {ChatMemberStatus.CREATOR, ChatMemberStatus.ADMINISTRATOR}
        except Exception:
            return False

    @router.message(Command("start", "help"))
    async def cmd_help(message: types.Message) -> None:
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="👨‍💻 Who is the developer of this project?",
                        callback_data="dev_info",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text="⭐ GitHub Repository",
                        url="https://github.com/Ryujin-Amane/QuoteXPro",
                    )
                ],
            ]
        )
        await message.reply(
            "<b>QuoteXPro</b> — turn chat messages into quote stickers.\n\n"
            "<b>Quoting</b>\n"
            "• Reply with <code>/q</code> — quote a single message\n"
            "• Reply with <code>/q r</code> — quote the message + its reply\n"
            "• <code>/q 5</code> or <code>/q n 5</code> — quote the last N cached messages\n"
            "• <code>/q link &lt;t.me url&gt;</code> — quote a cached message by link\n"
            "• Reply to my quote with <code>/quant</code> — delete it\n\n"
            "<b>Customization &amp; Admin</b>\n"
            "• <code>/font [name]</code> or <code>/q font [name]</code> — view/switch font\n"
            "• <code>/theme [name]</code> or <code>/q theme [name]</code> — view/switch theme\n"
            "• <code>/q mode sticker|photo|both</code> — output format\n"
            "• <code>/q stats</code> · <code>/q diag</code> · <code>/q optout</code>\n"
            "• <code>/q on</code> / <code>/q off</code> / <code>/q purge</code> (admins)",
            parse_mode="HTML",
            reply_markup=kb,
        )

    @router.callback_query(F.data == "dev_info")
    async def cb_dev_info(callback: types.CallbackQuery) -> None:
        dev_id = settings.developer_user_id
        handle = f"ID: {dev_id}"
        profile_url = f"tg://user?id={dev_id}"
        try:
            dev_chat = await bot.get_chat(dev_id)
            if dev_chat.username:
                handle = f"@{dev_chat.username}"
                profile_url = f"https://t.me/{dev_chat.username}"
            elif dev_chat.full_name:
                handle = dev_chat.full_name
        except Exception:
            pass

        await callback.answer(f"Developer: {handle}", show_alert=False)
        if callback.message:
            kb = InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text=f"💬 Contact {handle}", url=profile_url)],
                    [
                        InlineKeyboardButton(
                            text="⭐ QuoteXPro on GitHub",
                            url="https://github.com/Ryujin-Amane/QuoteXPro",
                        )
                    ],
                ]
            )
            await callback.message.answer(
                f"<b>Developer of QuoteXPro</b>\n"
                f"• Telegram: <a href=\"{profile_url}\">{handle}</a> (<code>{dev_id}</code>)\n"
                f"• Source: <a href=\"https://github.com/Ryujin-Amane/QuoteXPro\">Ryujin-Amane/QuoteXPro</a>",
                parse_mode="HTML",
                reply_markup=kb,
                disable_web_page_preview=True,
            )

    @router.message(Command("quant"))
    async def cmd_quant(message: types.Message) -> None:
        reply = message.reply_to_message
        if not reply or not reply.from_user:
            await message.reply("Reply to one of my quote messages with /quant to delete it.")
            return
        bot_id = await _get_bot_id()
        if reply.from_user.id != bot_id:
            await message.reply("I can only delete messages that I sent.")
            return
        try:
            await bot.delete_message(message.chat.id, reply.message_id)
            with contextlib.suppress(Exception):
                await bot.delete_message(message.chat.id, message.message_id)
        except Exception:
            await message.reply("I don't have permission to delete that message.")

    @router.message(Command("font"))
    async def cmd_font_top(message: types.Message, command: CommandObject) -> None:
        await _handle_font(message, (command.args or "").strip() or None)

    @router.message(Command("theme"))
    async def cmd_theme_top(message: types.Message, command: CommandObject) -> None:
        await _handle_theme(message, (command.args or "").strip() or None)

    @router.message(Command("q"))
    async def cmd_q(message: types.Message, command: CommandObject) -> None:
        parsed = parse_quote_args(command.args)
        chat_id = message.chat.id
        user_id = message.from_user.id if message.from_user else None

        if parsed.action == "help":
            await cmd_help(message)
            return

        if parsed.action == "font":
            await _handle_font(message, parsed.arg)
            return
        if parsed.action == "theme":
            await _handle_theme(message, parsed.arg)
            return
        if parsed.action == "mode":
            await _handle_mode(message, parsed.arg)
            return
        if parsed.action in {"on", "off"}:
            if not await _is_admin(message):
                await message.reply("Only group admins can toggle QuoteXPro.")
                return
            enabled = parsed.action == "on"
            async with session_factory() as session:
                await ensure_chat_and_settings(
                    session,
                    chat_id,
                    chat_type=str(message.chat.type),
                    title=message.chat.title or message.chat.full_name,
                    settings=settings,
                )
                await set_chat_enabled(session, chat_id, enabled)
                await session.commit()
            await message.reply(f"QuoteXPro is now <b>{'enabled' if enabled else 'disabled'}</b> in this chat.", parse_mode="HTML")
            return
        if parsed.action == "stats":
            await _handle_stats(message)
            return
        if parsed.action == "purge":
            if not await _is_admin(message):
                await message.reply("Only group admins can purge this chat's message cache.")
                return
            await writer_queue.flush_now()
            async with session_factory() as session:
                count = await purge_chat_cache(session, chat_id)
                await session.commit()
            await message.reply(f"Purged <b>{count}</b> cached messages for this chat.", parse_mode="HTML")
            return
        if parsed.action == "optout":
            if not message.from_user:
                return
            async with session_factory() as session:
                existing = await get_message(session, chat_id, message.message_id)
                current = existing.sender.opted_out if (existing and existing.sender) else False
                new_val = not current
                await set_sender_opted_out(
                    session,
                    message.from_user.id,
                    message.from_user.first_name,
                    new_val,
                    last_name=message.from_user.last_name,
                    username=message.from_user.username,
                )
                await session.commit()
            state = "opted OUT of" if new_val else "opted back INTO"
            await message.reply(f"You have {state} being quoted by QuoteXPro.")
            return
        if parsed.action == "diag":
            await _handle_diag(message)
            return

        # Quote rendering path
        async with session_factory() as session:
            chat_row, chat_cfg = await ensure_chat_and_settings(
                session,
                chat_id,
                chat_type=str(message.chat.type),
                title=message.chat.title or message.chat.full_name,
                settings=settings,
            )
            await session.commit()

        if not chat_row.quote_enabled:
            await message.reply("QuoteXPro is disabled in this chat. An admin can run <code>/q on</code>.", parse_mode="HTML")
            return

        if not rate_limiter.check(chat_id, user_id):
            await message.reply("Slow down a moment 🙂")
            return

        # Flush pending writes so any message just sent (including reply_to_message) is queryable
        if message.reply_to_message is not None:
            await writer_queue.enqueue(extract_message_snapshots(message.reply_to_message, is_edited=False))
        await writer_queue.flush_now()

        try:
            target_msgs, anchor_id, explicit_reply_parent, err_msg = await _resolve_target_messages(message, parsed)
            if err_msg:
                await message.reply(err_msg)
                return

            # Filter out opted-out senders
            if any(m.sender and m.sender.opted_out for m in target_msgs) or (
                explicit_reply_parent and explicit_reply_parent.sender and explicit_reply_parent.sender.opted_out
            ):
                await message.reply("One of the authors has opted out of being quoted (<code>/q optout</code>).", parse_mode="HTML")
                return

            # Prevent quoting our own quote stickers to avoid loops
            bot_id = await _get_bot_id()
            if all(
                m.sender_id == bot_id and m.media and m.media.get("type") == "sticker"
                for m in target_msgs
            ):
                await message.reply("I don't re-quote my own quote stickers.")
                return

            modes: list[Literal["sticker", "photo"]] = (
                ["sticker", "photo"]
                if chat_cfg.output_mode == "both"
                else [("photo" if chat_cfg.output_mode == "photo" else "sticker")]
            )

            for kind in modes:
                await _render_and_send(
                    message=message,
                    target_msgs=target_msgs,
                    anchor_id=anchor_id,
                    theme=chat_cfg.theme,
                    font_name=chat_cfg.font,
                    media_enabled=chat_cfg.media_enabled,
                    kind=kind,
                    include_reply_preview=(parsed.action == "reply_chain"),
                    explicit_reply_parent=explicit_reply_parent,
                )

            async with session_factory() as session:
                await increment_quote_count(session, chat_id)
                await session.commit()

        except Exception as exc:
            cid = new_correlation_id()
            logger.exception("Quote render failed (cid=%s): %s", cid, exc)
            await message.reply(f"Sorry, quote rendering failed (ref <code>{cid}</code>).", parse_mode="HTML")

    async def _resolve_target_messages(
        self_msg: types.Message,
        parsed: ParsedQuoteCommand,
    ) -> tuple[list[Message], int, Message | None, str | None]:
        chat_id = self_msg.chat.id
        reply = self_msg.reply_to_message

        if parsed.action == "single":
            if reply is None:
                return [], 0, None, "Reply to a message with <code>/q</code> to quote it."
            async with session_factory() as session:
                msg = await get_message(session, chat_id, reply.message_id)
            if msg is None:
                return [], 0, None, "I don't have that message cached — I can only quote messages sent while I was watching."
            return [msg], reply.message_id, None, None

        if parsed.action == "reply_chain":
            if reply is None:
                return [], 0, None, "Reply to a message with <code>/q r</code> to quote it and its reply."
            async with session_factory() as session:
                if settings.reply_mode == "command":
                    target = await get_message(session, chat_id, reply.message_id)
                    cmd_row = await get_message(session, chat_id, self_msg.message_id)
                    if target is None:
                        return [], 0, None, "I don't have that message cached — I can only quote messages sent while I was watching."
                    if cmd_row is not None:
                        return [cmd_row], reply.message_id, target, None
                    return [target], reply.message_id, None, None

                if parsed.count == 1:
                    parent, child = await get_connected_reply_pair(session, chat_id, reply.message_id)
                    if child is None:
                        return [], 0, None, "I don't have that message cached — I can only quote messages sent while I was watching."
                    return [child], child.message_id, parent, None

                chain = await get_reply_chain(session, chat_id, reply.message_id, depth=parsed.count)
            if not chain:
                return [], 0, None, "I don't have that message cached — I can only quote messages sent while I was watching."
            return chain, reply.message_id, None, None

        if parsed.action == "window":
            anchor = reply.message_id if reply is not None else None
            async with session_factory() as session:
                msgs = await get_window_messages(session, chat_id, anchor, parsed.count)
            if not msgs:
                return [], 0, None, "No cached messages found for that window yet."
            return msgs, msgs[-1].message_id, None, None

        if parsed.action == "link":
            if not parsed.arg:
                return [], 0, None, "Usage: <code>/q link https://t.me/c/.../123</code>"
            link_chat_id, link_msg_id = parse_tme_link(parsed.arg)
            if link_msg_id is None:
                return [], 0, None, "That doesn't look like a valid <code>t.me/...</code> message link."
            lookup_chat = link_chat_id if link_chat_id is not None else chat_id
            async with session_factory() as session:
                msg = await get_message(session, lookup_chat, link_msg_id)
            if msg is None:
                return [], 0, None, "That linked message isn't in my cache (or it was deleted / expired)."
            return [msg], link_msg_id, None, None

        return [], 0, None, "Unknown quote command."

    async def _render_and_send(
        *,
        message: types.Message,
        target_msgs: list[Message],
        anchor_id: int,
        theme: str,
        font_name: str,
        media_enabled: bool,
        kind: Literal["sticker", "photo"],
        include_reply_preview: bool = False,
        explicit_reply_parent: Message | None = None,
    ) -> None:
        hash_payload = {
            "msgs": [
                {
                    "id": m.message_id,
                    "text": m.text,
                    "caption": m.caption,
                    "entities": m.entities,
                    "edited": m.edited_at.isoformat() if m.edited_at else None,
                    "sender": m.sender.display_name if m.sender else m.sender_name_override,
                }
                for m in target_msgs
            ],
            "reply_parent_id": explicit_reply_parent.message_id if explicit_reply_parent else None,
            "include_reply": include_reply_preview,
            "theme": theme,
            "font": font_name,
            "media": media_enabled,
            "kind": kind,
        }
        content_hash = stable_hash(hash_payload)

        cached_bytes = await render_cache.get(message.chat.id, anchor_id, content_hash, kind)
        fell_back_to_photo = False
        out_format = "WEBP" if kind == "sticker" else "PNG"

        if cached_bytes is None:
            spec = await build_quote_spec_from_messages(
                messages=target_msgs,
                font_name=font_name,
                theme=theme,
                output_kind=kind,
                renderer=renderer,
                bot=bot,
                file_client=file_client,
                session_factory=session_factory,
                aiohttp_session=aiohttp_session,
                media_enabled=media_enabled,
                max_quote_chars=settings.max_quote_chars,
                include_reply_preview=include_reply_preview,
                explicit_reply_parent=explicit_reply_parent,
            )
            async with render_sem:
                rendered = await asyncio.to_thread(render_spec_sync, renderer, spec)
            cached_bytes = rendered.data
            fell_back_to_photo = rendered.fell_back_to_photo
            out_format = rendered.format
            try:
                await render_cache.set(
                    chat_id=message.chat.id,
                    anchor_message_id=anchor_id,
                    content_hash=content_hash,
                    kind=kind,
                    webp=cached_bytes,
                )
            except Exception:
                logger.debug("Failed to store render cache", exc_info=True)

        reply_to = message.reply_to_message.message_id if message.reply_to_message else message.message_id

        if kind == "sticker" and not fell_back_to_photo and out_format == "WEBP":
            await message.chat.do("choose_sticker")
            await bot.send_sticker(
                chat_id=message.chat.id,
                sticker=BufferedInputFile(cached_bytes, filename="quote.webp"),
                reply_to_message_id=reply_to,
            )
        else:
            await message.chat.do("upload_photo")
            await bot.send_photo(
                chat_id=message.chat.id,
                photo=BufferedInputFile(cached_bytes, filename="quote.png"),
                reply_to_message_id=reply_to,
            )

    async def _handle_font(message: types.Message, arg: str | None) -> None:
        if not arg:
            async with session_factory() as session:
                _, chat_cfg = await ensure_chat_and_settings(
                    session,
                    message.chat.id,
                    chat_type=str(message.chat.type),
                    title=message.chat.title or message.chat.full_name,
                    settings=settings,
                )
                await session.commit()

            async with render_sem:
                catalog = await asyncio.to_thread(renderer.render_font_catalog, chat_cfg.theme)

            names = ", ".join(f"<code>{f.name}</code>" for f in renderer.fonts.list_families())
            await bot.send_sticker(
                chat_id=message.chat.id,
                sticker=BufferedInputFile(catalog.data, filename="fonts.webp"),
                reply_to_message_id=message.message_id,
            )
            await message.reply(
                f"Current font: <b>{chat_cfg.font}</b>\nAvailable: {names}\nSet with <code>/q font &lt;name&gt;</code>",
                parse_mode="HTML",
            )
            return

        resolved = renderer.fonts.resolve_name(arg)
        async with session_factory() as session:
            await ensure_chat_and_settings(
                session,
                message.chat.id,
                chat_type=str(message.chat.type),
                title=message.chat.title or message.chat.full_name,
                settings=settings,
            )
            await update_chat_font(session, message.chat.id, resolved)
            await session.commit()
        await message.reply(f"Quote font set to <b>{resolved}</b>.", parse_mode="HTML")

    async def _handle_theme(message: types.Message, arg: str | None) -> None:
        if not arg:
            async with session_factory() as session:
                _, chat_cfg = await ensure_chat_and_settings(
                    session,
                    message.chat.id,
                    chat_type=str(message.chat.type),
                    title=message.chat.title or message.chat.full_name,
                    settings=settings,
                )
                await session.commit()
            lines = [f"• <code>{k}</code> — {v.description}" for k, v in THEMES.items()]
            await message.reply(
                f"Current theme: <b>{chat_cfg.theme}</b>\n\n"
                + "\n".join(lines)
                + "\n\nSet with <code>/q theme &lt;name&gt;</code>",
                parse_mode="HTML",
            )
            return

        key = arg.strip().lower()
        if key not in THEMES:
            await message.reply(
                f"Unknown theme <code>{arg}</code>. Available: {', '.join(THEMES.keys())}",
                parse_mode="HTML",
            )
            return
        async with session_factory() as session:
            await ensure_chat_and_settings(
                session,
                message.chat.id,
                chat_type=str(message.chat.type),
                title=message.chat.title or message.chat.full_name,
                settings=settings,
            )
            await update_chat_theme(session, message.chat.id, key)
            await session.commit()
        await message.reply(f"Quote theme set to <b>{key}</b>.", parse_mode="HTML")

    async def _handle_mode(message: types.Message, arg: str | None) -> None:
        if not arg or arg.strip().lower() not in {"sticker", "photo", "both"}:
            await message.reply("Usage: <code>/q mode sticker | photo | both</code>", parse_mode="HTML")
            return
        mode = arg.strip().lower()
        async with session_factory() as session:
            await ensure_chat_and_settings(
                session,
                message.chat.id,
                chat_type=str(message.chat.type),
                title=message.chat.title or message.chat.full_name,
                settings=settings,
            )
            await update_chat_output_mode(session, message.chat.id, mode)
            await session.commit()
        await message.reply(f"Output mode set to <b>{mode}</b>.", parse_mode="HTML")

    async def _handle_stats(message: types.Message) -> None:
        await writer_queue.flush_now()
        async with session_factory() as session:
            stats = await get_chat_stats(session, message.chat.id)
        await message.reply(
            "<b>Chat Quote Stats</b>\n"
            f"• Cached messages: <b>{stats.cached_messages}</b>\n"
            f"• Unique senders: <b>{stats.unique_senders}</b>\n"
            f"• Quotes generated: <b>{stats.quotes_generated}</b>\n"
            f"• Retention TTL: <b>{settings.chat_cache_ttl_days} days</b>",
            parse_mode="HTML",
        )

    async def _handle_diag(message: types.Message) -> None:
        db_ok = False
        total_cached = 0
        try:
            db_ok = await ping_db(session_factory)
            async with session_factory() as session:
                total_cached = await get_global_cached_count(session)
        except Exception:
            db_ok = False

        privacy_hint = (
            "OK (receiving group messages)"
            if observer.observed_non_command_group_msgs > 0
            else "No non-command group messages seen since boot — ensure BotFather /setprivacy is Disabled!"
        )
        await message.reply(
            "<b>QuoteXPro Diagnostics</b>\n"
            f"• DB: <b>{'ok' if db_ok else 'error'}</b>\n"
            f"• Global cached messages: <b>{total_cached}</b>\n"
            f"• Bundled fonts: <b>{len(renderer.fonts.list_families())}</b>\n"
            f"• Group privacy check: {privacy_hint}",
            parse_mode="HTML",
        )

    return router
