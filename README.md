# fin
A new version of FinAlly for Gastown to work on

The specification is [SPEC.md](SPEC.md). Agent reference docs live in [planning/](planning/README.md):
the spec copy ([PLAN.md](planning/PLAN.md)), the API contract, SSE format, DB schema and environment variables.

## Running

```bash
cp .env.example .env          # add OPENROUTER_API_KEY, or set LLM_MOCK=true
./scripts/start_mac.sh        # builds on first run; --build forces a rebuild
./scripts/stop_mac.sh         # removes the container, keeps the finally-data volume
```

The app is served at http://localhost:8000. To run on another port or side by
side with another copy, override any of `FINALLY_PORT`, `FINALLY_CONTAINER`,
`FINALLY_IMAGE` and `FINALLY_VOLUME`, e.g. `FINALLY_PORT=8010 ./scripts/start_mac.sh`
(the Windows scripts read the same environment variables).

## Testing

### End-to-end (Playwright)

The E2E suite lives in `test/` with its own `test/docker-compose.test.yml`,
which starts the app (with `LLM_MOCK=true` and the market simulator) plus a
Playwright container, so no browsers are needed on the host or in the
production image. From the repo root:

```bash
docker compose -f test/docker-compose.test.yml up --build --exit-code-from playwright
docker compose -f test/docker-compose.test.yml down -v   # clean up afterwards
```

The command exits with Playwright's status code. Each run starts with a fresh
database inside the app container.

To run the tests against an app you already have running on
`http://localhost:8000` (it must use `LLM_MOCK=true` and a fresh database):

```bash
cd test
npm ci
npx playwright install chromium
BASE_URL=http://localhost:8000 npx playwright test
```
