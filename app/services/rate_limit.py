from __future__ import annotations

from dataclasses import dataclass
from time import monotonic


@dataclass(slots=True)
class _Bucket:
    tokens: float
    last: float


class RateLimiter:
    """
    Per-chat token bucket + per-user cooldown guard for /q commands.

    - `check(chat_id, user_id)` returns True if allowed, else False.
    - Bucket refills at `rate_per_min` tokens per minute up to a burst equal to rate.
    - Cooldown blocks the same user for `cooldown_sec` after any quote.
    """

    def __init__(self, *, rate_per_min: int, cooldown_sec: int) -> None:
        self._rate_per_min = rate_per_min
        self._cooldown_sec = cooldown_sec
        self._chat_buckets: dict[tuple[int, int | None], _Bucket] = {}
        self._user_cooldown: dict[int, float] = {}

    def check(self, chat_id: int, user_id: int | None) -> bool:
        now = monotonic()
        uid = user_id if user_id is not None else -1

        # Cooldown: same user cannot quote twice within cooldown_sec
        last = self._user_cooldown.get(uid)
        if last is not None and now - last < self._cooldown_sec:
            return False

        # Token bucket per chat
        key = (chat_id, uid)
        bucket = self._chat_buckets.get(key)
        if bucket is None:
            burst = max(float(self._rate_per_min), 1.0)
            bucket = _Bucket(tokens=burst, last=now)
            self._chat_buckets[key] = bucket

        elapsed = now - bucket.last
        bucket.last = now
        bucket.tokens = min(
            float(self._rate_per_min),
            bucket.tokens + elapsed * (self._rate_per_min / 60.0),
        )

        if bucket.tokens < 1.0:
            return False
        bucket.tokens -= 1.0
        self._user_cooldown[uid] = now
        return True

    def reset_user(self, user_id: int) -> None:
        self._user_cooldown.pop(user_id, None)
