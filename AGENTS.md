# AGENTS.md — KohraCall Agent Guide

Read **`PROGRESS.md`** first at the start of every session to see which phases are done, who owns which lane, and what live AWS resources exist. Update **`PROGRESS.md`** at the end of every phase before committing.

## Project Summary
**KohraCall** is a winter fog-delay copilot for overnight Indian rail travelers and their families (WeMakeDevs × AWS Winter Hacks, Dec 17–20, 2026).
- User taps **Try Live Fog Scenario** (no login wall) or enters a 1- or 2-leg train trip + pickup drive time + optional alert email.
- Backend checks upstream delay reports + corridor station visibility (Open-Meteo cached in DynamoDB), computes knock-on delay & connection risk deterministically (`cascade.py`), uses **Strands Agents SDK + Amazon Bedrock (`us.amazon.nova-pro-v1:0`)** to reason over the tools and write a concise **English + Hindi** script, synthesizes both tracks with **Amazon Polly (`Kajal` neural)** to S3 presigned URLs, and logs live `STEP#<nn>` items to DynamoDB so the browser reasoning timeline fills in real time.

## Hackathon Rules (Never Violate)
1. **Commit window:** Every commit in git history must fall strictly between **Dec 17, 2026 08:00 IST** and **Dec 20, 2026 23:59 IST**. Never rewrite history outside this window.
2. **AI disclosure:** Keep `README.md` (`## AI tools disclosure`) accurate with all AI coding assistants used by either teammate.
3. **Data honesty:** Open-Meteo visibility is real; schedules in `trains.json` are real curated IRCTC/NTES timetables; demo upstream train delays are **simulated** and must always be labeled simulated in UI copy and step details.

## Parallel Team Lanes (Avoid Merge Conflicts)
- **Contract (`contract/types.ts`, `contract/api.md`, `backend/kohracall/models.py`):** Locked 1:1 (`camelCase` on the wire). Do **not** change wire fields without coordinating across both lanes and updating both TypeScript and Pydantic models.
- **Backend lane (`backend/`, `infra/`):** Owns Phases 2–5. Only edit `backend/` (and `infra/` if an IAM/stack tweak is strictly required — `infra/lib/kohracall-stack.ts` is already wired). If `backend/kohracall/data/*.json` changes, copy it to top-level `data/` (`test_contract.py` enforces exact equality).
- **Frontend lane (`web/`):** Owns Phases 6–7. Develop against `NEXT_PUBLIC_USE_MOCK=1` (`contract/fixtures/*.json`) until Phase 5 outputs a live `ApiUrl`. Read `web/AGENTS.md` before writing Next.js 16.5 code (`output: "export"` static export; no Server Actions or dynamic server routes).

## Non-Negotiable Architecture Rules

### 1. Deterministic Numbers, Agentic Words (`backend/`)
- **Never let the LLM invent or alter numbers.** Delay minutes, predicted arrival timestamps, connection buffer minutes, pickup departure advice, and `GREEN` / `AMBER` / `RED` verdict levels **must** come from `kohracall.cascade` (`predict_arrival`, `connection_risk`, `verdict`, `compute_pickup_advice`, `evaluate_trip`).
- Expose deterministic functions to `strands.Agent` via `@tool` decorators. Each tool execution appends a live `Step` (`store.append_step`) so `GET /briefings/{id}` streams progress while polling.
- **Mandatory Bedrock fallback:** Wrap the Strands/Bedrock call in a try/except (and timeout guard). If Bedrock errors or times out, complete the briefing deterministically using `cascade.evaluate_trip()` + a clean bilingual template script (and log a timeline step noting fallback) so the live demo can never fail.

### 2. Lambda Environment Variables (Already Injected by `infra/lib/kohracall-stack.ts`)
- `TABLE_NAME` — DynamoDB table (`PK` string, `SK` string, TTL attribute `expiresAt` epoch seconds)
- `AUDIO_BUCKET` — private S3 bucket (1-day lifecycle; serve audio via 1-hour presigned `get_object` URLs)
- `ALERTS_TOPIC_ARN` — SNS Topic ARN for email alert subscriptions
- `MODEL_ID` — Bedrock inference profile ID (defaults to `us.amazon.nova-pro-v1:0` in `us-east-1`; `us.amazon.nova-lite-v1:0` also verified working)
- `WORKER_FUNCTION_NAME` — injected into `ApiFn` so `POST /briefings` invokes `WorkerFn` with `InvocationType="Event"`

### 3. DynamoDB Single-Table Key Layout (`TABLE_NAME`)
| `PK` | `SK` | Attributes & Purpose |
|---|---|---|
| `BRIEF#<id>` | `META` | `id`, `status` (`running`\|`done`\|`error`), `request`, `verdict`, `script`, `audioKeys` (`{en, hi}`), `error`, `createdAt`, `expiresAt` (24h TTL) |
| `BRIEF#<id>` | `STEP#<nn>` | Zero-padded step (`STEP#01`, `STEP#02`, …) matching `Step` schema (`n`, `kind`, `title`, `detail`, `source`, `ms`, `at`, `expiresAt`) |
| `CORRIDOR#<station>` | `FOG#<YYYY-MM-DDTHH>` | `visibilityM` (float), `fetchedAt`, `expiresAt` (+3h TTL) — Open-Meteo station-hour cache |
| `TRIP#<id>` | `WATCH` | `briefingId`, `request`, `lastVerdict`, `email`, `createdAt`, `expiresAt` (+24h TTL) |
| `ALERT#<id>#<level>` | `SENT` | Conditional-put (`attribute_not_exists(PK)`) deduplication record before `sns.publish`, `expiresAt` (+12h TTL) |

### 4. Polly Bilingual Audio (`backend/kohracall/voice.py`)
- Use `VoiceId="Kajal"`, `Engine="neural"`, `OutputFormat="mp3"`:
  - English track: `LanguageCode="en-IN"` → `s3://$AUDIO_BUCKET/audio/<id>/en.mp3`
  - Hindi track: `LanguageCode="hi-IN"` (Devanagari script) → `s3://$AUDIO_BUCKET/audio/<id>/hi.mp3`
- Store S3 keys in DynamoDB (or presigned URLs refreshed on `GET /briefings/{id}` with `ExpiresIn=3600`).

### 5. Frontend Design Rules (`web/`)
- Build phase-by-phase with `/design-taste-frontend` (`kind = software`, Next.js static export `out/`).
- High-contrast Indian railway departure-board aesthetic: dark board `#0d0f0c`, warm paper `#f3efe4`, amber `#f2a900` dot-matrix/mono numerals, emerald `#1f9d55` (`GREEN`), amber (`AMBER`), crimson `#c8102e` (`RED`), crisp Noto Sans Devanagari for Hindi transcript.
- **Anti-slop:** No login wall, no purple/violet/neon gradients, no generic AI SaaS hero fluff, no fake dashboard widgets. The hero `app-frame` **is** the working trip checker + 1-click "Try Live Fog Scenario".

## Verification Commands (Run Before Committing)
```bash
# Backend (Python 3.12 via uv)
cd backend && uv run pytest -q && uv run ruff check .

# Infra (CDK TypeScript)
cd infra && npm run build && npm test
cd infra && npm run preflight   # checks AWS creds, CDKToolkit, Polly Kajal, Bedrock Nova Pro

# Web (Next.js 16.5 static export)
cd web && npm run build && npm run lint
```
