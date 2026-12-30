# Security & Privacy Policy

## Reporting a Vulnerability

If you discover a security vulnerability in QuoteXPro, please **do not** open a public issue with exploit details. Instead, report it privately to the repository maintainer via GitHub Security Advisories.

## Data & Privacy Posture

Because the Telegram Bot API does not allow bots to read past chat history, QuoteXPro caches incoming messages in PostgreSQL (Neon) for a configurable retention period (`CHAT_CACHE_TTL_DAYS`, default `7` days):

- **Opt-out:** Any user can run `/q optout` to prevent their messages from being quoted.
- **Chat purge:** Group admins can run `/q purge` to immediately delete all cached messages and rendered quotes for their chat.
- **Automatic expiry:** An hourly retention job prunes messages older than `CHAT_CACHE_TTL_DAYS` and rendered stickers older than 24 hours.
- **No secrets in repo:** `BOT_TOKEN` and `DATABASE_URL` are supplied strictly via environment variables.
