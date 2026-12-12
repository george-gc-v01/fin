# API contract (as implemented)

All routes are served by FastAPI on port 8000 under `/api`. Requests and responses are JSON.
Source: `backend/app/{main,portfolio,watchlist,chat}.py`, `backend/app/market/stream.py`.
Frontend client and TypeScript types: `frontend/src/lib/api.ts`.

Single user: every query is hardcoded to `user_id = 'default'`.

## Errors

| Status | When | Body |
|--------|------|------|
| 400 | Business-rule failure (bad side, quantity ≤ 0, no price, insufficient cash/shares, empty ticker) | `{"detail": "<message>"}` |
| 404 | Removing a ticker that is not in the watchlist | `{"detail": "<message>"}` |
| 409 | Adding a ticker that is already in the watchlist | `{"detail": "<message>"}` |
| 422 | Request body fails Pydantic validation (missing/wrongly typed field) | FastAPI default: `{"detail": [{"type", "loc", "msg", "input"}, ...]}` |

Tickers in bodies and paths are upper-cased and trimmed before use.

## System

### `GET /api/health`
```json
{"status": "ok"}
```

## Portfolio

### `GET /api/portfolio`
```json
{
  "cash_balance": 9619.96,
  "total_value": 10000.26,
  "positions": [
    {
      "ticker": "AAPL",
      "quantity": 2.0,
      "avg_cost": 190.02,
      "current_price": 190.15,
      "unrealized_pnl": 0.26,
      "pnl_percent": 0.07
    }
  ]
}
```
- `total_value` = cash + Σ quantity × current price.
- `current_price` comes from the price cache; falls back to `avg_cost` when the ticker has no cached price.
- `pnl_percent` is `(current_price − avg_cost) / avg_cost × 100`.
- Money values are rounded to 2 decimals in the response (not in the DB).

### `POST /api/portfolio/trade`
Request:
```json
{"ticker": "AAPL", "quantity": 2, "side": "buy"}
```
- `side`: `"buy"` or `"sell"` (case-insensitive). `quantity`: number > 0, fractional allowed.
- Fills instantly at the cached price. 400 if the ticker has no cached price.
- Buy: 400 if cash < quantity × price. Updates weighted `avg_cost`.
- Sell: 400 if held quantity < requested. Position row is deleted when quantity reaches exactly 0. `avg_cost` is unchanged by sells.
- Appends a `trades` row and a `portfolio_snapshots` row, then commits.

Response (200):
```json
{
  "id": "bf8fe13c-d52a-4f30-ad60-5a5f31949cf3",
  "ticker": "AAPL",
  "side": "buy",
  "quantity": 2.0,
  "price": 190.02,
  "executed_at": "2026-12-10T22:53:33.062878+00:00"
}
```

### `GET /api/portfolio/history`
All snapshots, oldest first:
```json
[{"total_value": 10000.0, "recorded_at": "2026-12-10T22:53:33.064348+00:00"}]
```
Snapshots are written every 30 s by a background task (`backend/app/snapshots.py`) and after each trade made through `/api/portfolio/trade`. A fresh DB returns `[]` until the first one.

## Watchlist

### `GET /api/watchlist`
```json
[
  {"ticker": "AAPL", "price": 190.02, "previous_price": 190.01, "change_percent": 0.01},
  {"ticker": "PYPL", "price": null, "previous_price": null, "change_percent": null}
]
```
- Ordered by `added_at`. The 10 seeded tickers share one timestamp, so their relative order is not guaranteed.
- `price`, `previous_price` and `change_percent` are `null` when the ticker has no cached price yet (under Massive, until the next poll after it was added).
- `change_percent` is computed against the previous tick, rounded to 2 decimals (see Known gaps).

### `POST /api/watchlist`
Request: `{"ticker": "pypl"}` → 200:
```json
{"ticker": "PYPL", "price": 21.74, "previous_price": 21.74, "change_percent": 0.0}
```
The market data provider starts tracking the ticker before the response is built. The simulator prices it at once (tickers outside its built-in 10 get a plausible seed price, the same one each time for a given symbol), so `price` is set and `previous_price` equals it. Under Massive the price fields are `null` until the next poll. 400 for an empty or malformed ticker, 409 if already present.

### `DELETE /api/watchlist/{ticker}`
200 `{"ok": true}`; 404 if not present. The ticker stops streaming and leaves the price cache, unless a position in it is still held.

## Chat

### `POST /api/chat`
Request: `{"message": "buy NVDA"}`

Response (200):
```json
{
  "message": "Buying 10 shares of NVDA for you.",
  "trades": [{"ticker": "NVDA", "side": "buy", "quantity": 10.0, "price": 880.12}],
  "watchlist_changes": null,
  "errors": null
}
```
- `trades`, `watchlist_changes` and `errors` are arrays or `null` (never omitted).
- Actions are executed automatically, trades first, then watchlist changes.
- Chat trades go through the same code as `POST /api/portfolio/trade`
  (`execute_trade_in_db` in `portfolio.py`): same validation, fill at the live cached price,
  post-trade snapshot. `price` is the fill price.
- `trades` / `watchlist_changes` list only the actions that actually executed. Failed actions
  are listed in `errors` and also appended to `message` as `"\n\n(Errors: <err>; <err>)"`.
- The LLM is sent the portfolio context: cash, positions with current price and unrealized P&L,
  total portfolio value, and the watchlist with live prices.
- Both the user message and the reply are stored in `chat_messages` (see DATABASE.md).
- The last 20 stored messages are sent to the LLM as history.
- `LLM_MOCK=true` returns keyword-driven canned replies (`_mock_response` in `chat.py`):
  `hi|hello|hey` → greeting; `portfolio|positions|holdings` → summary text;
  `buy` → buy 10 of the first default ticker named (else AAPL); `sell` → sell 10 likewise;
  `watch|add` → add PYPL; `remove` → remove NFLX; anything else → help text.
  Checks run in that order and match substrings, so e.g. "this" matches `hi`.
- Live mode calls LiteLLM `openrouter/openai/gpt-oss-120b` with JSON mode. LLM or parse failures are not caught and surface as HTTP 500.

## Static frontend

`/` serves the Next.js export from `/app/static` (repo-relative `static/`, next to `backend/`) when that directory exists, i.e. inside the Docker image. In local backend-only runs `/` returns 404.

## Known gaps (code vs PLAN.md)

| Gap | Bead |
|-----|------|
| Chat uses JSON mode, not Structured Outputs, and has no Cerebras provider routing | fin-uqd.2 |
| `change_percent` is tick-over-tick, not daily | fin-uqd.10 |
