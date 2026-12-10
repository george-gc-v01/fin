# SPEC.md verification (fin-uqd.7)

Final walkthrough of SPEC.md against a Docker build of `main` at `f59e0fd`,
run 2026-12-10 on Linux (WSL2, Docker 29.7) with `LLM_MOCK=true`, no
`MASSIVE_API_KEY` (simulator) and no OpenRouter key.

Port 8000 on the test host was held by an unrelated service, and an existing
`finally` container, image and volume belonged to the user. The start/stop
scripts now accept `FINALLY_PORT`, `FINALLY_CONTAINER`, `FINALLY_IMAGE` and
`FINALLY_VOLUME` (defaults unchanged), so the run used
`FINALLY_PORT=8010 FINALLY_CONTAINER=finally-verify FINALLY_IMAGE=finally-verify FINALLY_VOLUME=finally-verify-data`.
The UI was driven by a throwaway Playwright script (Chromium, 1600×900 and
900×1000) on top of the E2E suite.

Legend: ✅ pass · 🔧 failed, fixed in this change · ⚠️ gap, bead filed · ➖ not verifiable here

## 1. Docker and scripts (§11)

- ✅ `scripts/start_mac.sh --build` builds the multi-stage image and runs the container; `/` serves the Next.js export, `/api/*` the API
- ✅ `start_mac.sh` run again with the image present: skips the build and replaces the container (exit 0)
- ✅ `stop_mac.sh` twice: both exit 0; the second is a no-op
- ✅ Stopping keeps the named volume
- ✅ DB persists across container recreation: positions, cash, watchlist additions and snapshots survived three stop/start cycles. `finally.db` is in `/app/db`, the volume.
- 🔧 Port, container, image and volume names were hardcoded, so the scripts could not run beside another service on :8000 or another copy. They are now env-overridable with the same defaults, in both the bash and PowerShell scripts.
- 🔧 `start_mac.sh` called `open` whenever it existed. On Linux that is often `openvt`, which fails and, under `set -e`, made the script exit non-zero after a successful start. The script now uses `open` on macOS only, `xdg-open` elsewhere, and ignores failures.
- 🔧 The container's `CMD uv run …` synced the default `dev` group on every start, installing pytest and friends into the production container (it logged "Installed 4 packages"). It is now `uv run --no-sync`.
- ➖ `start_windows.ps1` / `stop_windows.ps1`: no PowerShell on the test host; edited only to read the same env overrides.

## 2. First launch and user experience (§2)

- ✅ Fresh volume: 10 default tickers (AAPL GOOGL MSFT AMZN TSLA NVDA META JPM V NFLX), $10,000.00 cash, $10,000.00 portfolio
- ✅ Dark theme: body `rgb(13,17,23)` = `#0d1117`
- ✅ Prices stream; rows flash green (`flash-up`, rgba(63,185,80,.3)) and red (`flash-down`, rgba(248,81,73,.3)), then fade (`background-color 0.5s ease-out`). All three classes were seen within 3s.
- 🔧 **Sparklines fill in progressively**: they were stuck at 2 points. Recharts 3 freezes the `data` array it is given and `useMarketData` pushed onto that same array, so every SSE event threw `Cannot add property 2, object is not extensible` (550 page errors in 25s) and history stopped growing. History is now built immutably. Regression test: `frontend/src/__tests__/useMarketData.test.tsx`.
- 🔧 **Click a ticker for the main chart**: the chart title switches, but the line froze at the moment of the click (same root cause, plus `priceHistory` kept one object identity so the chart's effect never re-ran). Fixed by the same change. `MainChart` now also keeps one point per second, because Lightweight Charts rejects duplicate times and ticks arrive every ~500ms.
- ✅ Buy/sell via the trade bar: instant fill at the cached price, cash and positions update, and there is no confirmation dialog
- ⚠️ Trade bar status: an earlier trade's 3s timer clears a newer message, so an error such as "Insufficient shares" can vanish at once. Fractional quantities are truncated by `parseInt`. → **fin-uqd.12**
- ✅ Heatmap: one tile per position, sized by weight, green for profit and red for loss (E2E checks both colours)
- ⚠️ P&L chart plots `portfolio_snapshots` but only refetches every 30s, so it says "Waiting for data..." after the first trades on a fresh DB. Y-axis ticks all read "$10.0k" for small ranges. → **fin-uqd.13**
- ✅ Positions table: ticker, qty, avg cost, current price, unrealized P&L, %
- ✅ Header: live portfolio total, cash, connection dot (green `bg-green` when connected; E2E checks yellow on disconnect and green on reconnect)
- ✅ Chat with `LLM_MOCK=true`: "buy META" shows "Bought 10 META" inline and the position appears
- 🔧 Chat watchlist change: "Added PYPL to watchlist" showed inline, but the watchlist panel did not update until a page reload. It now re-fetches after chat actions (`refreshKey`).
- ✅ Manual watchlist add/remove, persisted across reload
- ⚠️ Added tickers never get a price (`--`), so they cannot be traded → **fin-uqd.9** (already filed)
- ⚠️ Chat trades fill at a hardcoded $150 (buy) or avg_cost (sell) and skip the snapshot; e.g. META bought by chat showed +233% → **fin-uqd.8** (already filed)
- ⚠️ "Chg%" is tick-over-tick, so it hovers around ±0.01% → **fin-uqd.10** (already filed)
- ⚠️ Tablet width (900px): the main chart collapses to ~25px and the chat overlays the portfolio column. At 1600px the Positions "%" column is clipped. → **fin-uqd.14**
- ➖ Live LLM (OpenRouter/Cerebras structured outputs): no API key on the test host. Covered by unit tests only.

## 3. API endpoints (§8), checked with curl against the container

| Endpoint | Result |
|---|---|
| `GET /api/health` | ✅ `{"status":"ok"}` |
| `GET /api/stream/prices` | ✅ `text/event-stream`, `event: price`, data `{ticker, price, previous_price, timestamp, direction}` per ticker every ~500ms |
| `GET /api/portfolio` | ✅ `{cash_balance, total_value, positions:[{ticker, quantity, avg_cost, current_price, unrealized_pnl, pnl_percent}]}` |
| `POST /api/portfolio/trade` | ✅ 200 `{id, ticker, side, quantity, price, executed_at}`. Fractional 0.5 accepted. 400 for oversell, insufficient cash, bad side, quantity ≤ 0 and unknown ticker. |
| `GET /api/portfolio/history` | ✅ `[{total_value, recorded_at}]`, oldest first. A snapshot is written after each trade and every 30s (confirmed in the logs). |
| `GET /api/watchlist` | ✅ `[{ticker, price, previous_price, change_percent}]` |
| `POST /api/watchlist` | ✅ 200 (ticker upper-cased), 409 duplicate, 400 empty |
| `DELETE /api/watchlist/{ticker}` | ✅ 200 `{"ok":true}`, 404 if absent |
| `POST /api/chat` | ✅ `{message, trades, watchlist_changes}`, both arrays or `null`; actions run and are stored in `chat_messages.actions` |

All shapes match `planning/API.md`. Note: `/api/portfolio` has no top-level
unrealized P&L total (only per position); SPEC §8 is ambiguous on this and the
UI does not need it.

## 4. Test suites

- ✅ Backend: `cd backend && uv run pytest`, 172 passed
- ✅ Frontend: `cd frontend && npm test`, 71 passed (69 before plus 2 new `useMarketData` tests). `npm run lint` and `tsc --noEmit` are clean.
- ✅ E2E: `docker compose -f test/docker-compose.test.yml up --build --exit-code-from playwright`, 10/10 passed (fresh start, watchlist CRUD, buy, sell, heatmap colours ×2, P&L chart, chat trade, chat collapse, SSE reconnect)

## Open gaps after this change

| Bead | Priority | Gap |
|---|---|---|
| fin-uqd.8 | P1 | Chat trades fill at hardcoded $150 / avg_cost |
| fin-uqd.9 | P2 | Added watchlist tickers never receive prices |
| fin-uqd.10 | P3 | Chg% is tick-over-tick, not daily |
| fin-uqd.11 | P3 | Schema/seed not in `backend/db/`; dead `app/prices.py` |
| fin-uqd.12 | P3 | Trade bar status timers and fractional quantities |
| fin-uqd.13 | P3 | P&L chart refresh after trades; y-axis labels |
| fin-uqd.14 | P3 | Tablet layout; clipped Positions column |
