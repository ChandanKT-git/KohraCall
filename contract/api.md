# KohraCall API contract

Base URL: `NEXT_PUBLIC_API_URL` (API Gateway HTTP API). JSON in, JSON out. CORS open to the Amplify domain and `http://localhost:3000`.
Types: [types.ts](./types.ts). Python mirror: [backend/kohracall/models.py](../backend/kohracall/models.py).

| Method | Path | Body | Response |
|---|---|---|---|
| GET | `/trains` | none | `200 TrainCatalog` |
| POST | `/briefings` | `BriefingRequest` | `202 BriefingAccepted` |
| GET | `/briefings/{id}` | none | `200 BriefingResult` (poll about every 1 s until `status != "running"`) |
| POST | `/briefings/{id}/watch` | `{ "email": string }` | `202` (optional, SNS email subscription) |

Errors: `400 { "error": string }` for validation, `404` for an unknown id.

## Flow

1. `POST /briefings` writes `BRIEF#<id>/META` (status `running`), invokes the worker asynchronously and returns the id.
2. The worker appends `STEP#<nn>` items as each tool runs, then writes the verdict, scripts and audio keys and sets `status: "done"`.
3. `GET /briefings/{id}` returns everything written so far, so the reasoning timeline fills in live.

## Fixtures

`fixtures/` holds mock responses for building the frontend without a backend (`NEXT_PUBLIC_USE_MOCK=1`).
Values in fixtures are illustrative only, not real train data.
