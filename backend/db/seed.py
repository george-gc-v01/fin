"""Default data for a fresh database."""

import uuid
from datetime import datetime, timezone

import aiosqlite

DEFAULT_TICKERS = ["AAPL", "GOOGL", "MSFT", "AMZN", "TSLA", "NVDA", "META", "JPM", "V", "NFLX"]


async def seed_defaults(db: aiosqlite.Connection) -> None:
    """Insert the default user and watchlist if there is no user yet."""
    cursor = await db.execute("SELECT COUNT(*) FROM users_profile")
    row = await cursor.fetchone()
    if row[0] == 0:
        now = datetime.now(timezone.utc).isoformat()
        await db.execute(
            "INSERT INTO users_profile (id, cash_balance, created_at) VALUES (?, ?, ?)",
            ("default", 10000.0, now),
        )
        for ticker in DEFAULT_TICKERS:
            await db.execute(
                "INSERT INTO watchlist (id, user_id, ticker, added_at) VALUES (?, ?, ?, ?)",
                (str(uuid.uuid4()), "default", ticker, now),
            )
        await db.commit()
