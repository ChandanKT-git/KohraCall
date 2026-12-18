# KohraCall — Build Progress & Context Handover

> **Purpose:** Single source of truth across chat sessions and teammates. Update this file at every phase checkpoint before committing.

## Hackathon Context & Constraints
- **Event:** WeMakeDevs × AWS Winter Hacks (Dec 17, 08:00 IST – Dec 20, 23:59 IST, 2026).
- **Commit window rule:** Repo must **only** contain commits between Dec 17 08:00 IST and Dec 20 23:59 IST.
- **AI disclosure rule:** Disclose all AI coding tools used in `README.md` and final submission writeup.
- **Owner split:** Current lane = **Backend & AWS Infra** first; **Frontend** (`/design-taste-frontend` departure-board UI in `web/`) follows against `contract/`.

## Verified AWS Environment (`npm --prefix infra run preflight`)
- **Account / IAM:** `325054522331` (`arn:aws:iam::325054522331:user/kohracall`)
- **Region:** `us-east-1`
- **CDK Bootstrap:** `CDKToolkit` stack present in `325054522331/us-east-1`
- **Amazon Polly:** Neural bilingual voice `Kajal` (`en-IN` + `hi-IN`) verified `OK`
- **Amazon Bedrock:**
  - `us.amazon.nova-pro-v1:0` — **OK** (~660 ms latency; set as default `MODEL_ID` in `infra/lib/kohracall-stack.ts`)
  - `us.amazon.nova-lite-v1:0` — **OK** (fast fallback)
  - `us.anthropic.claude-haiku-4-5-20251001-v1:0` — unavailable unless Anthropic FTU form is submitted
- **Lambda Bundling:** `Architecture.X86_64` (`python3.12`) via `@aws-cdk/aws-lambda-python-alpha` (host is `x86_64` Linux without `aarch64` binfmt).

## Core Architectural Invariants
1. **Deterministic numbers, agentic reasoning:** All delay minutes, predicted arrival timestamps, connection buffers, pickup times, and `GREEN`/`AMBER`/`RED` verdict levels come from `backend/kohracall/cascade.py`. The Strands agent calls deterministic tools and writes the explanation + bilingual (`en-IN` + `hi-IN`) script; it never invents times.
2. **Async worker + live step timeline:** `POST /briefings` returns `202 { briefingId }` and invokes `worker` asynchronously. `worker` appends `STEP#<nn>` items to DynamoDB as tools run so `GET /briefings/{id}` renders a live reasoning timeline and avoids API Gateway's 29 s timeout.
3. **Data honesty:** Visibility comes live from Open-Meteo (cached in DynamoDB per station-hour), schedules are curated real IRCTC/NTES timetables, and demo upstream train delays are scenario-injected and explicitly labeled simulated.
4. **Contract lock:** `contract/types.ts` and `backend/kohracall/models.py` must stay 1:1 compatible (`camelCase` on wire).

---

## Backend Phase Roadmap & Checkpoints

- [x] **Phase 0 — Monorepo Scaffold & AWS Preflight**
  - Initial commit `6efe270` (`contract/`, `backend/`, `infra/`, `web/`, `data/`, `amplify.yml`).
  - AWS CLI v2 installed (`~/.local/bin/aws`), `infra/scripts/aws-preflight.sh` added, default `MODEL_ID` set to `us.amazon.nova-pro-v1:0`.
- [x] **Phase 1 — Curated Rail Data + Deterministic Cascade Engine**
  - Bundled 6 real IRCTC/NTES trains (`12417`, `12451`, `12301`, `12559`, `12011`, `12925`), 16 trunk stations with lat/lon coordinates, and 3 demo scenarios (`kanpur-fog-night` RED 2-leg, `rajdhani-corridor-fog` RED 2-leg, `shiv-ganga-amber` AMBER 1-leg) in `backend/kohracall/data/` (mirrored to `data/`).
  - Implemented `backend/kohracall/catalog.py` + `backend/kohracall/cascade.py` (FSD visibility speed caps `<50m -> 60 km/h`, `<200m -> 75 km/h`, `<500m -> 100 km/h`, slack recovery, next-day boarding resolution, 2-leg connection buffer & risk, deterministic pickup advice).
  - Synced `contract/fixtures/{trains,briefing-red,briefing-running}.json` verbatim with deterministic output.
  - Verified: `13 passed` in `pytest`, `ruff check` clean, `infra` Jest `2 passed`, `web` static export build clean.
- [ ] **Phase 2 — DynamoDB Single-Table Store + Open-Meteo Fog Client** *(NEXT)*
  - Files: `backend/kohracall/store.py`, `backend/kohracall/fog.py`, `backend/tests/test_store_and_fog.py`.
- [ ] **Phase 3 — Strands Agent (Bedrock Nova Pro) + Polly `Kajal` Bilingual Voice**
  - Files: `backend/kohracall/agent.py`, `backend/kohracall/voice.py`, `backend/tests/test_agent_and_voice.py`.
- [ ] **Phase 4 — Lambda Handlers (`api`, `worker`, `corridor_check`)**
  - Files: `backend/handlers/api.py`, `backend/handlers/worker.py`, `backend/handlers/corridor_check.py`, `backend/tests/test_handlers.py`.
- [ ] **Phase 5 — Live AWS Deploy (`cdk deploy`) & End-to-End Smoke Verification**
  - Deploy `KohraCallStack`, record stack outputs (`ApiUrl`, `TableName`, `AudioBucketName`, `AlertsTopicArn`) below, verify live `POST /briefings` -> `GET /briefings/{id}` -> Polly `.mp3` playback + CloudWatch logs + `corridor_check`.

## Live Deployed Stack Outputs
*(Populated in Phase 5)*
- `ApiUrl`: TBD
- `TableName`: TBD
- `AudioBucketName`: TBD
- `AlertsTopicArn`: TBD
