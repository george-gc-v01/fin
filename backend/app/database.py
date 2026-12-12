"""SQLite database with lazy initialization."""

import os
from pathlib import Path

import aiosqlite

from db.schema import SCHEMA_SQL
from db.seed import DEFAULT_TICKERS, seed_defaults

# Project root is two levels above this file: <root>/backend/app/database.py.
# In the container that is /app, so the default lands in /app/db/finally.db,
# the mount point of the finally-data volume. Resolving it here keeps the path
# independent of the process working directory.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = str(PROJECT_ROOT / "db" / "finally.db")

DB_PATH = os.environ.get("DB_PATH") or DEFAULT_DB_PATH


async def get_db() -> aiosqlite.Connection:
    """Get a database connection."""
    db = await aiosqlite.connect(DB_PATH)
    db.row_factory = aiosqlite.Row
    await db.execute("PRAGMA journal_mode=WAL")
    return db


async def init_db():
    """Create schema and seed data if needed."""
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)

    db = await get_db()
    try:
        await db.executescript(SCHEMA_SQL)
        await seed_defaults(db)
    finally:
        await db.close()
