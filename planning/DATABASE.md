# Database (as implemented)

Source: `backend/app/database.py` (schema, seed, connection helper).

## Location and lifecycle

- SQLite file at `DB_PATH`, default `db/finally.db`, **relative to the process working directory** (see ENV.md).
- Each request opens its own `aiosqlite` connection with `row_factory = Row` and `PRAGMA journal_mode=WAL`.
- `init_db()` runs once at app startup (FastAPI lifespan). It creates the parent directory, runs
  `CREATE TABLE IF NOT EXISTS` for every table, and seeds the data below if `users_profile` is empty.
  There are no migrations.

## Schema

No foreign keys or indexes beyond the primary keys and `UNIQUE` constraints shown. IDs are UUID4 strings. Timestamps are ISO-8601 UTC strings from `datetime.now(timezone.utc).isoformat()`.

```sql
CREATE TABLE users_profile (
    id TEXT PRIMARY KEY DEFAULT 'default',
    cash_balance REAL DEFAULT 10000.0,
    created_at TEXT
);

CREATE TABLE watchlist (
    id TEXT PRIMARY KEY,
    user_id TEXT DEFAULT 'default',
    ticker TEXT,
    added_at TEXT,
    UNIQUE(user_id, ticker)
);

CREATE TABLE positions (
    id TEXT PRIMARY KEY,
    user_id TEXT DEFAULT 'default',
    ticker TEXT,
    quantity REAL,
    avg_cost REAL,
    updated_at TEXT,
    UNIQUE(user_id, ticker)
);

CREATE TABLE trades (               -- append-only
    id TEXT PRIMARY KEY,
    user_id TEXT DEFAULT 'default',
    ticker TEXT,
    side TEXT,                      -- 'buy' | 'sell'
    quantity REAL,
    price REAL,
    executed_at TEXT
);

CREATE TABLE portfolio_snapshots (
    id TEXT PRIMARY KEY,
    user_id TEXT DEFAULT 'default',
    total_value REAL,               -- rounded to 2 decimals on insert
    recorded_at TEXT
);

CREATE TABLE chat_messages (
    id TEXT PRIMARY KEY,
    user_id TEXT DEFAULT 'default',
    role TEXT,                      -- 'user' | 'assistant'
    content TEXT,
    actions TEXT,                   -- JSON or NULL
    created_at TEXT
);
```

`users_profile` has no `user_id` column: its `id` is the user id.

## Seed data

- `users_profile`: `('default', 10000.0, now)`
- `watchlist`: AAPL, GOOGL, MSFT, AMZN, TSLA, NVDA, META, JPM, V, NFLX, all with the same `added_at`.

## Write patterns

- **Trade** (`portfolio.py`): update or insert `positions` (deleted when quantity hits 0), adjust `users_profile.cash_balance`, insert `trades`, insert `portfolio_snapshots`, then commit once.
- **Snapshot loop** (`snapshots.py`): every 30 s, inserts a snapshot valued at cache prices (falling back to `avg_cost`).
- **Chat** (`chat.py`): stores the user row (`actions` NULL) and the assistant row. The two share one `created_at`.
  The assistant's `actions` is NULL when the reply had no actions, otherwise e.g.
  `{"trades": [{"ticker": "NVDA", "side": "buy", "quantity": 10.0, "price": 880.12}]}` or
  `{"watchlist_changes": [{"ticker": "PYPL", "action": "add"}]}` or `{"errors": ["..."]}`.
  Only executed actions are recorded; failures go in `errors`. Keys are omitted when null.
  Each chat trade runs the same Trade path as above (one commit and one snapshot per trade).

## Known gaps (code vs PLAN.md)

| Gap | Bead |
|-----|------|
| In Docker, `DB_PATH` resolves to `/app/backend/db/finally.db`, outside the `/app/db` volume, so data is lost when the container is recreated | fin-uqd.1 |
| Schema and seed live inline in `backend/app/database.py`, not in `backend/db/`. `backend/app/prices.py` is an unused duplicate price cache | fin-uqd.11 |
