import time

from sqlalchemy import delete, select, text

from app.db.models import RateLimit


class RateLimitStore:
    """Per-IP request counters backed by SQLite/D1 using fixed time windows.

    Each (IP, rule, window) combination maps to one item whose sort key encodes
    the current window, so an expired window never blocks a fresh one. Items are
    purged periodically via cron (no native TTL in SQLite/D1).
    """

    def __init__(self, session_factory=None) -> None:
        self._session_factory = session_factory
        self._enabled = True  # Always enabled if DB is available

    @property
    def enabled(self) -> bool:
        return self._enabled

    async def _get_session(self):
        if self._session_factory:
            return self._session_factory()
        # Fallback - should not happen in normal operation
        from app.db.database import get_session_factory
        return get_session_factory()()

    async def increment(self, ip: str, rule_id: str, window_seconds: int) -> int:
        """Atomically increment the counter for the current window.

        Returns the new count. Creates the item on first hit in the window.
        """
        now = int(time.time())
        window_start = now // window_seconds * window_seconds
        pk = f"RATE#{ip}"
        sk = f"{rule_id}#{window_start}"
        expires_at = window_start + window_seconds

        async with await self._get_session() as session:
            stmt = text("""
                INSERT INTO rate_limits (pk, sk, requests, expires_at)
                VALUES (:pk, :sk, 1, :expires_at)
                ON CONFLICT(pk, sk) DO UPDATE SET
                    requests = requests + 1,
                    expires_at = :expires_at
            """)
            await session.execute(stmt, {"pk": pk, "sk": sk, "expires_at": expires_at})

            # Get the updated count
            result = await session.execute(
                select(RateLimit.requests).where(RateLimit.pk == pk, RateLimit.sk == sk)
            )
            count = result.scalar_one()

            await session.commit()
            return int(count)

    async def cleanup_expired(self) -> int:
        """Remove expired rate limit entries. Call from cron job."""
        now = int(time.time())
        async with await self._get_session() as session:
            stmt = delete(RateLimit).where(RateLimit.expires_at < now)
            result = await session.execute(stmt)
            await session.commit()
            return result.rowcount