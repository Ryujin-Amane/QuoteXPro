from __future__ import annotations

from app.bot.handlers.quote import parse_quote_args, parse_tme_link
from app.services.rate_limit import RateLimiter


def test_parse_quote_args() -> None:
    assert parse_quote_args(None).action == "single"
    assert parse_quote_args("").action == "single"
    assert parse_quote_args("r").action == "reply_chain"
    assert parse_quote_args("r").count == 1
    assert parse_quote_args("r3").count == 3
    assert parse_quote_args("5").action == "window"
    assert parse_quote_args("5").count == 5
    assert parse_quote_args("n 7").count == 7
    assert parse_quote_args("font JetBrainsMono").action == "font"
    assert parse_quote_args("font JetBrainsMono").arg == "JetBrainsMono"
    assert parse_quote_args("theme sunset").action == "theme"
    assert parse_quote_args("https://t.me/c/123456/789").action == "link"

    # Inline color parsing
    p_white = parse_quote_args("white")
    assert p_white.action == "single" and p_white.color == "white"

    p_black = parse_quote_args("black")
    assert p_black.action == "single" and p_black.color == "black"

    p_rw = parse_quote_args("r crimson")
    assert p_rw.action == "reply_chain" and p_rw.color == "crimson"

    p_nw = parse_quote_args("5 #1e90ff")
    assert p_nw.action == "window" and p_nw.count == 5 and p_nw.color == "#1e90ff"

    p_sky = parse_quote_args("sky blue")
    assert p_sky.action == "single" and p_sky.color == "skyblue"


def test_parse_tme_link() -> None:
    cid, mid = parse_tme_link("https://t.me/c/1987654321/42")
    assert cid == -1001987654321
    assert mid == 42

    cid2, mid2 = parse_tme_link("https://t.me/quotexpro_chat/99")
    assert cid2 is None
    assert mid2 == 99


def test_rate_limiter_cooldown_and_bucket() -> None:
    rl = RateLimiter(rate_per_min=2, cooldown_sec=0)
    assert rl.check(1, 10) is True
    assert rl.check(1, 10) is True
    assert rl.check(1, 10) is False

    rl_cd = RateLimiter(rate_per_min=10, cooldown_sec=60)
    assert rl_cd.check(1, 20) is True
    assert rl_cd.check(1, 20) is False
    rl_cd.reset_user(20)
    assert rl_cd.check(1, 20) is True
