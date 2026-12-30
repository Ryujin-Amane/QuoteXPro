<div align="center">

# QuoteXPro

**Turn Telegram messages & reply chains into crisp Quotly-style stickers — with zero browser overhead.**

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![aiogram 3](https://img.shields.io/badge/aiogram-3.x-2CA5E0?logo=telegram&logoColor=white)](https://docs.aiogram.dev/)
[![PostgreSQL](https://img.shields.io/badge/Neon-Postgres-00E599?logo=postgresql&logoColor=black)](https://neon.tech/)
[![Render Ready](https://img.shields.io/badge/Deploy-Render%20Free-46E3B7?logo=render&logoColor=black)](https://render.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

</div>

---

QuoteXPro is an open-source Telegram quote bot built with **aiogram 3**, **SQLAlchemy + Alembic**, and a **2×-supersampled Pillow rendering engine**. It runs comfortably inside **Render's Free tier (512 MB RAM / 0.1 vCPU)** without needing headless Chromium/Playwright or Telegram `api_id` / `api_hash` credentials.

<p align="center">
  <img src="docs/assets/sample_quote.webp" alt="QuoteXPro Sample Quote Sticker" width="420" />
  &nbsp;&nbsp;
  <img src="docs/assets/font_catalog.webp" alt="QuoteXPro Font Catalog" width="420" />
</p>

---

## Features

- **Single & Reply-Chain Quoting**
  - `/q` — reply to any cached message to turn it into a 512 px WebP sticker
  - `/q r` — quote the message **and** its replied-to parent (or `/q r2`…`/q r5` for deeper chains)
  - `/q 5` / `/q n 5` — quote the last `N` cached messages in one multi-bubble card
  - `/q link <t.me url>` — quote any cached message by its `t.me` link
- **Postgres Message Cache (Neon-ready)**
  - Batched async `UPSERT` queue (`CacheWriterQueue`) caches messages, edits, embedded `reply_to_message` payloads, and media metadata (`file_id` + dimensions)
  - Automatic hourly retention pruning (`CHAT_CACHE_TTL_DAYS`, default `7` days) + `/q purge` + `/q optout`
- **Multi-Font & Multi-Theme Pillow Engine**
  - 6 bundled fonts (`Roboto`, `JetBrainsMono`, `Merriweather`, `Fredoka`, `Oswald`, `Caveat`) — drop any `.ttf`/`.otf` into `assets/fonts/` and it appears automatically in `/q font`
  - 6 built-in themes: `dark`, `light`, `telegram`, `midnight`, `sunset`, `emerald`
  - Full Telegram entity support: bold, italic, underline, strikethrough, inline code, pre blocks, spoilers, blockquotes, links, and Twemoji rendering
  - Media bubbles for photos, videos, stickers, voice waveforms, audio tracks, documents, and polls
- **Render Free Keep-Alive Stack**
  - Built-in `aiohttp` health server (`/healthz` with live DB check)
  - In-process self-ping loop to `RENDER_EXTERNAL_URL/healthz`
  - Ready-to-use GitHub Actions cron backup (`.github/workflows/keepalive.yml`) + UptimeRobot support

---

## Commands

| Command | Description |
|---|---|
| `/q` | Reply to a message to quote it as a sticker |
| `/q r` | Reply to a message to quote it + its parent reply |
| `/q 5` or `/q n 5` | Quote the last `N` cached messages (max 15) |
| `/q link <url>` | Quote a cached message by `t.me/c/...` link |
| `/quant` | Reply to a QuoteXPro sticker to delete it |
| `/q font [name]` | Render the live font catalog sticker or switch font |
| `/q theme [name]` | List themes or switch chat theme |
| `/q mode sticker\|photo\|both` | Choose output format |
| `/q stats` | Show cached message & quote stats for this chat |
| `/q diag` | Self-check DB health and BotFather privacy mode status |
| `/q optout` | Toggle personal opt-out from being quoted |
| `/q on` / `/q off` | Enable or disable QuoteXPro in a group (admins) |
| `/q purge` | Wipe this chat's cached messages (admins) |

---

## Architecture

```
Telegram Bot API ──(long polling)──▶ aiogram 3 Dispatcher
                                          │
          ┌───────────────────────────────┴───────────────────────────────┐
          ▼                                                               ▼
CacheObserverMiddleware                                         /q Command Router
(batches msgs & replies)                                        (rate limit + render)
          │                                                               │
          ▼                                                               ▼
    Neon Postgres ◀────────────────────────────────────────── Pillow 2x Renderer
  (messages, senders,                                        (fonts, Twemoji, themes,
   settings, renders)                                         512px WEBP / PNG)
```

---

## Free Hosting Setup (Render + Neon + UptimeRobot)

### 1. Telegram BotFather
1. Create a bot via [@BotFather](https://t.me/BotFather) and copy your `BOT_TOKEN` (no `api_id` / `api_hash` required).
2. **Important:** Run `/setprivacy` in BotFather → select your bot → **Disable** so the bot can receive and cache group messages.

### 2. Neon Postgres
1. Create a free project at [neon.tech](https://neon.tech) (unlike Render's free Postgres, Neon's free tier does not expire after 30 days).
2. Copy the **pooled** connection string (`DATABASE_URL`).

### 3. Render Web Service
1. Fork this repository and connect it on [render.com](https://render.com) as a **Web Service** (uses `render.yaml`).
2. Set the secret environment variables in Render:
   - `BOT_TOKEN`
   - `DATABASE_URL`
   - `RENDER_EXTERNAL_URL` (e.g. `https://your-service.onrender.com`)
3. Deploy — Render automatically runs `alembic upgrade head && python -m app.main`.

### 4. UptimeRobot Keep-Alive
1. Create a free HTTP(s) monitor on [uptimerobot.com](https://uptimerobot.com) pointing to `https://your-service.onrender.com/healthz` at a **5-minute** interval.
2. *(Optional backup)* Add `RENDER_HEALTH_URL` to your GitHub repo secrets to enable `.github/workflows/keepalive.yml`.

---

## Local Development

```bash
# 1. Clone & create virtualenv
git clone https://github.com/Ryujin-Amane/QuoteXPro.git
cd QuoteXPro
uv venv --python 3.12 .venv
uv pip install -r requirements.txt pytest pytest-asyncio ruff

# 2. Configure environment
cp .env.example .env
# Edit .env with your BOT_TOKEN (defaults to local SQLite if DATABASE_URL is omitted)

# 3. Run migrations & start bot
.venv/bin/alembic upgrade head
.venv/bin/python -m app.main
```

### Run Tests & Linter

```bash
.venv/bin/ruff check app tests
.venv/bin/pytest -v
```

### Render Sample Stickers Locally (No Bot Token Needed)

```bash
PYTHONPATH=. .venv/bin/python scripts/render_sample.py
```

---

## Contributing

Contributions, new fonts, themes, and bug reports are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md).

If you find QuoteXPro useful, consider giving it a ⭐ on GitHub!
