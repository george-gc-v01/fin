# fin
A new version of FinAlly for Gastown to work on

The specification is [SPEC.md](SPEC.md). Agent reference docs live in [planning/](planning/README.md):
the spec copy ([PLAN.md](planning/PLAN.md)), the API contract, SSE format, DB schema and environment variables.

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
