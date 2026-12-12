# SSE price stream (as implemented)

Source: `backend/app/market/stream.py`, `backend/app/market/cache.py`, `backend/app/market/models.py`.
Client: `frontend/src/hooks/useMarketData.ts`.

## Endpoint

`GET /api/stream/prices` → `200`, `Content-Type: text/event-stream; charset=utf-8`.
Long-lived; served with `sse-starlette`'s `EventSourceResponse`. No query parameters.

## Events

Every ~500 ms the server sends one event **per ticker** in the price cache (not a batch):

```
event: price
data: {"ticker":"AAPL","price":190.02,"previous_price":190.01,"timestamp":"2026-12-10T22:53:32.964076+00:00","direction":"up","change_percent":0.86}

```

| Field | Type | Meaning |
|-------|------|---------|
| `ticker` | string | Upper-case symbol |
| `price` | number | Latest price, rounded to 2 decimals |
| `previous_price` | number | The price before the latest update, rounded to 2 decimals. Equal to `price` on a ticker's first update |
| `timestamp` | string | ISO-8601 UTC time of the latest update, set when the cache was written (not when the event was sent) |
| `direction` | string | `"up"`, `"down"` or `"flat"`: the new unrounded price compared with the stored (already rounded) previous price. It can therefore be `up`/`down` while `price == previous_price` |
| `change_percent` | number | Daily change in percent, rounded to 2 decimals: `price` against the ticker's baseline (below). Independent of `previous_price` and `direction` |

The `change_percent` baseline depends on the provider:

- **Massive**: the previous day's close (`prevDay.c` in the snapshot). If the snapshot has none, the first price cached for the ticker.
- **Simulator**: the first price cached for the ticker, i.e. its seed price. There is no market day, so the change runs since the backend started (or since the ticker was last added).

Other stream behaviour:

- Events have no `id:` field, so a reconnecting `EventSource` gets no replay. It simply receives the current prices on the next cycle.
- The stream re-sends every cached ticker each cycle, whether or not it changed. Under the Massive provider (15 s polls) most events repeat the same values.
- Every 15 s `sse-starlette` also sends a keep-alive comment (`: ping - <utc datetime>`), its default. `EventSource` ignores it.

## Which tickers appear

All tickers in the in-memory cache, written by the active provider. The provider tracks the union of the watchlist and held positions (`app/market/tracking.py`):
- At startup it is built with the tickers in the `watchlist` and `positions` tables.
- Watchlist adds and removes (REST or chat) and trades re-sync it. A newly tracked ticker starts streaming; an untracked one is removed from the cache and its events stop. A ticker removed from the watchlist keeps streaming while a position in it is held.
- **Simulator** (default): updates every 0.5 s. The 10 seeded tickers use `TICKER_CONFIG`; any other symbol gets a plausible random seed price and volatility, the same for a given symbol each time, and appears in the stream immediately.
- **Massive** (`MASSIVE_API_KEY` set): polls the tracked tickers every `MASSIVE_POLL_INTERVAL` seconds. A newly added ticker appears after the next poll.

## Client behaviour

`useMarketData` opens `new EventSource("/api/stream/prices")` and listens for the `price` event type. It also accepts an array payload, which the server never sends today.
- `onopen` → status `connected`; `onerror` → `reconnecting`. The browser's built-in retry handles reconnects. Before the first open the status is `disconnected`.
- It keeps up to 500 points of `{price, time}` per ticker for sparklines and the main chart. This history is in memory only and starts empty on each page load.
