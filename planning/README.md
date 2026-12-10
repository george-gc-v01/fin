# planning/

The shared contract for agents working on FinAlly (SPEC §4).

| File | What it holds |
|------|---------------|
| [PLAN.md](PLAN.md) | The project specification. Kept **identical** to the root `SPEC.md`: change both together, in the same commit. |
| [API.md](API.md) | REST endpoints and JSON shapes, as implemented. |
| [SSE.md](SSE.md) | The `/api/stream/prices` event format. |
| [DATABASE.md](DATABASE.md) | SQLite schema, seed data, where the file lives. |
| [ENV.md](ENV.md) | Environment variables the code reads. |
| [VERIFICATION.md](VERIFICATION.md) | SPEC walkthrough checklist from the final Docker verification (fin-uqd.7). |

## Rules for these docs

- PLAN.md says what the app **should** do. The other files say what the code **does today**.
- When the code and PLAN.md disagree, file a bead and record the gap under
  "Known gaps" in the relevant file. Do not quietly change either the doc or the spec to match.
- When you change behaviour covered here, update the doc in the same commit.

Last verified against the code: 2026-12-10 (commit `3410fa0`).
