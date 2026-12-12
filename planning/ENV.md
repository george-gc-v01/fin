# Environment variables (as implemented)

The backend reads these from the process environment with `os.environ`. It does **not** load `.env` itself:
Docker passes it in (`--env-file .env`, or `env_file: .env` in `docker-compose.yml`). For local runs, export the variables yourself.
Template: `.env.example`.

| Variable | Default | Read in | Effect |
|----------|---------|---------|--------|
| `OPENROUTER_API_KEY` | none | LiteLLM (implicitly) | Auth for live chat calls to OpenRouter. Not needed when `LLM_MOCK=true`. If it is missing in live mode, `/api/chat` returns 500. |
| `MASSIVE_API_KEY` | empty | `market/provider.py`, `market/massive.py` | Non-empty (after trimming whitespace) → Massive/Polygon REST poller. Empty or unset → built-in simulator. |
| `LLM_MOCK` | unset | `chat.py` | `true` (case-insensitive) → deterministic canned replies, no LLM call. Any other value → live LLM. |
| `MASSIVE_POLL_INTERVAL` | `15` | `market/massive.py` | Seconds between Massive polls (float). Not in PLAN.md. |
| `DB_PATH` | `db/finally.db` | `database.py` | SQLite file path, relative to the working directory. Used by tests (`tests/conftest.py`) and `docker-compose.test.yml`. Not in PLAN.md. |

## Massive provider details

- Polls `GET https://api.polygon.io/v2/snapshot/locale/us/markets/stocks/tickers?tickers=<csv>&apiKey=<key>`
  and uses `tickers[].lastTrade.p` as the price.
- HTTP errors are logged and skipped. The poll loop keeps running.
- It polls the tracked tickers (watchlist plus held positions), re-synced on every watchlist change and trade. An empty set skips the poll, because an empty `tickers` parameter would return every symbol.

## Start/stop scripts

`scripts/start_mac.sh`, `stop_mac.sh` and the Windows `.ps1` equivalents read these from the shell
environment (not from `.env`). They are not passed into the container.

| Variable | Default | Effect |
|----------|---------|--------|
| `FINALLY_PORT` | `8000` | Host port mapped to the container's 8000. |
| `FINALLY_CONTAINER` | `finally` | Container name to create and remove. |
| `FINALLY_IMAGE` | `finally` | Image tag to build and run. |
| `FINALLY_VOLUME` | `finally-data` | Named volume mounted at `/app/db`. |

## Known gaps (code vs PLAN.md)

None. (fin-uqd.1, where the DB was written outside the `/app/db` volume, is fixed: verified in fin-uqd.7.)
