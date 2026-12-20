# KohraCall

Fog delay copilot for overnight trains in India. Enter a 1- or 2-leg rail journey (or tap **Try live fog scenario**) and KohraCall checks fog visibility upstream of your train, computes the knock-on delay and onward connection risk deterministically, and returns a **Green / Amber / Red** verdict with a live reasoning trace and English + Hindi audio briefings.

Built for **WeMakeDevs × AWS Winter Hacks** (Dec 17–20, 2026).

## Live Demo

- **Web App (AWS Amplify Hosting):** https://main.d17gwotjhqtmo5.amplifyapp.com
- **API Base URL (API Gateway HTTP API):** `https://7v8n7o6jwf.execute-api.us-east-1.amazonaws.com`

No login gate. Tap **Try live fog scenario** to watch live Strands tool steps stream from DynamoDB, compute the exact deterministic delay cascade, and play Amazon Polly (`Kajal` neural) English and Hindi audio briefings.

## Architecture

- **`web/`:** Next.js 16.5 static export (`output: "export"`) + Tailwind CSS + interactive 3D fog corridor & topographic corridor map, hosted on **AWS Amplify Hosting** (`amplify.yml`).
- **`infra/`:** AWS CDK (TypeScript) deploying API Gateway HTTP API (CORS locked to the Amplify domain + `http://localhost:3000`), three Python 3.12 Lambdas (`ApiFn`, `WorkerFn`, `CorridorCheckFn`), DynamoDB single-table store with TTL, private S3 bucket (1-day lifecycle, 1-hour presigned audio URLs), EventBridge Scheduler (15-minute corridor watch), and SNS email alerts.
- **`backend/`:** Python 3.12 (`uv`) running **Strands Agents SDK** + **Amazon Bedrock** (`us.amazon.nova-pro-v1:0`) over 5 deterministic `@tool` wrappers with a guaranteed fallback template, plus **Amazon Polly** (`Kajal` neural, `en-IN` + `hi-IN`).
- **`contract/`:** Shared TypeScript/Pydantic wire contract (`camelCase`) and fixtures.
- **`data/`:** Curated IRCTC/NTES schedules (`trains.json`), 16 northern trunk stations (`corridors.json`), and 3 fog scenarios.

```text
Browser ─▶ API Gateway ─▶ ApiFn λ ─(async)▶ WorkerFn λ ─▶ Strands Agent ─▶ Bedrock (Nova Pro)
                              │                  ├─▶ Polly (Kajal EN/HI) ─▶ S3 (presigned URLs)
                              └──── DynamoDB ◀───┘  (live STEP#<nn> + Open-Meteo cache)
EventBridge Scheduler (15m) ─▶ CorridorCheckFn λ ─▶ DynamoDB, SNS (email alerts)
```

### Deterministic Numbers, Agentic Words

The LLM never invents or alters numbers. All delay minutes, predicted arrival timestamps, connection buffer minutes, pickup departure advice, and `GREEN` / `AMBER` / `RED` verdicts come strictly from `backend/kohracall/cascade.py`. If Bedrock errors or times out, the worker falls back seamlessly to a deterministic bilingual script so the live app never fails.

## Local Development

```bash
# backend (Python 3.12 via uv)
cd backend && uv sync && uv run pytest -q && uv run ruff check .

# web (uses contract fixtures when NEXT_PUBLIC_USE_MOCK=1 or NEXT_PUBLIC_API_URL is empty)
cd web && npm install && cp .env.example .env.local && npm run dev

# infra (requires Docker for Python bundling and AWS credentials)
cd infra && npm install && npm run build && npm test && npm run preflight
npx cdk deploy -c "allowOrigins=https://main.d17gwotjhqtmo5.amplifyapp.com,http://localhost:3000"
```

## Verification

- **Backend:** `uv run pytest -q` (`105 passed`), `uv run ruff check .` (clean)
- **Infra:** `npm run build && npm test` (`2 passed`), live stack deployed in `us-east-1`
- **Web:** `npm run build && npm run lint`, `node lib/api.test.mjs` (`3/3`), `copy-lint.mjs` (`0 FAIL`), `gate.mjs` (`GATE: PASS`, 3 documented card-padding waivers), `perf.mjs` (`0 FAIL`)

## Data Sources & Honesty

- **Visibility:** [Open-Meteo](https://open-meteo.com/) hourly forecast (**real**, cached in DynamoDB for 3 hours per station-hour).
- **Schedules:** Hand-curated from public IRCTC/NTES timetables (`data/trains.json`, 6 overnight trains across 16 stations).
- **Demo upstream train delays:** **Simulated** for the hackathon scenarios (`kanpur-fog-night`, `rajdhani-corridor-fog`, `shiv-ganga-amber`) and explicitly labeled simulated in the UI and step trace.

## AI Tools Disclosure

This project was built with assistance from AI coding agents during planning, scaffolding, implementation, design review, and verification:

- **Antigravity** (Google DeepMind coding agent) — architecture planning, monorepo scaffolding, backend/frontend implementation, CDK deployment, and browser verification.

All generated code, infrastructure, data, and copy were reviewed and tested by the team (**Chandan K T** and **Arkesh N Raj**).
