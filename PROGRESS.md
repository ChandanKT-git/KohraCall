# KohraCall — Master Progress & Team Handover Tracker

> **Single source of truth across chat sessions and teammates.**
> Read [`AGENTS.md`](./AGENTS.md) for architecture & coding rules, and update this checklist at every phase checkpoint before committing.

## Hackathon Context & Constraints
- **Event:** WeMakeDevs × AWS Winter Hacks (Dec 17, 08:00 IST – Dec 20, 23:59 IST, 2026; feature freeze target **Dec 20, 18:00 IST**).
- **Commit window rule:** Repo must **only** contain commits made between Dec 17 08:00 IST and Dec 20 23:59 IST.
- **AI disclosure rule:** Disclose all AI coding tools used by both teammates in [`README.md`](./README.md) and the submission writeup.
- **Parallel team split (active after Phase 1):**
  - **Backend & AWS Deploy Lane (Phases 2–5):** `backend/` + `cdk deploy` in `infra/`
  - **Frontend Departure-Board UI Lane (Phases 6–7):** `web/` (using `/design-taste-frontend` against `contract/fixtures/`)
  - **Convergence & Ship (Phases 8–9):** Both teammates

## Verified AWS Environment (`cd infra && npm run preflight`)
- **Account / Region:** `325054522331` / `us-east-1` (`CDKToolkit` already bootstrapped)
- **Amazon Polly:** Neural bilingual voice `Kajal` (`en-IN` + `hi-IN`) — **OK**
- **Amazon Bedrock:**
  - `us.amazon.nova-pro-v1:0` — **OK** (~660 ms; set as default `MODEL_ID` in `infra/lib/kohracall-stack.ts`)
  - `us.amazon.nova-lite-v1:0` — **OK** (fast fallback)
  - `us.anthropic.claude-haiku-4-5-20251001-v1:0` — unavailable unless Anthropic FTU form is submitted
- **Lambda Bundling:** `python3.12` on `Architecture.X86_64` via Docker (`@aws-cdk/aws-lambda-python-alpha`).

---

## Full 10-Phase Project Roadmap (Phases 0–9)

### Foundation (Completed)

- [x] **Phase 0 — Monorepo Scaffold & AWS Preflight**
  - Initial commit `6efe270` (`contract/`, `backend/`, `infra/`, `web/`, `data/`, `amplify.yml`).
  - Installed AWS CLI v2, added `infra/scripts/aws-preflight.sh`, configured `MODEL_ID` default to `us.amazon.nova-pro-v1:0`.
- [x] **Phase 1 — Curated Rail Data + Deterministic Cascade Engine**
  - Added 6 real IRCTC/NTES schedules (`12417`, `12451`, `12301`, `12559`, `12011`, `12925`), 16 stations with lat/lon coordinates, and 3 fog scenarios (`kanpur-fog-night` RED 2-leg, `rajdhani-corridor-fog` RED 2-leg, `shiv-ganga-amber` AMBER 1-leg) in `backend/kohracall/data/` (mirrored in `data/`).
  - Implemented `backend/kohracall/catalog.py` and `backend/kohracall/cascade.py`.
  - Synced `contract/fixtures/{trains,briefing-red,briefing-running}.json` verbatim with deterministic cascade output.
  - Verified: `13 passed` in `pytest`, `ruff` clean, `infra` Jest `2 passed`, `web` static export build clean.

---

### Backend & AWS Infra Lane (Phases 2–5 — Teammate Handover)

> **Handover instructions for Backend Teammate:**
> 1. Read [`AGENTS.md`](./AGENTS.md) + [`contract/api.md`](./contract/api.md) + [`backend/kohracall/models.py`](./backend/kohracall/models.py).
> 2. Only edit files under `backend/` (and `PROGRESS.md`). Do **not** alter wire field names in `models.py` so `web/` integrates cleanly.
> 3. Run `cd backend && uv sync && uv run pytest -q && uv run ruff check .` after every phase and commit phase-by-phase.

- [x] **Phase 2 — DynamoDB Single-Table Store + Open-Meteo Fog Client**
  - **`backend/kohracall/store.py`:** Implement `boto3` DynamoDB helpers against `os.environ["TABLE_NAME"]` using the exact `PK`/`SK` schema in `AGENTS.md`:
    - `create_briefing(briefing_id, request_dict)` → writes `BRIEF#<id> / META` (`status="running"`, `expiresAt` +24h).
    - `append_step(briefing_id, step: Step)` → writes `BRIEF#<id> / STEP#<nn>` (`STEP#01`, `STEP#02`, …).
    - `complete_briefing(briefing_id, verdict, script, audio_keys)` and `fail_briefing(briefing_id, error_msg)`.
    - `get_briefing(briefing_id)` → single `Query` on `PK = BRIEF#<id>`, assembling `META` + sorted `STEP#*` into `BriefingResult`.
    - `get_cached_fog(station_code, hour_iso)` / `put_cached_fog(station_code, hour_iso, visibility_m)` (`CORRIDOR#<station> / FOG#<YYYY-MM-DDTHH>`, +3h TTL).
    - `save_watch(briefing_id, request_dict, last_verdict, email)`, `list_watches()`, and `try_record_alert(briefing_id, level)` (conditional `PutItem` with `ConditionExpression="attribute_not_exists(PK)"` for SNS dedup).
  - **`backend/kohracall/fog.py`:**
    - If `scenario_id` is set, return `get_scenario(scenario_id).visibility_overrides` (falling back to live/default for stations not overridden).
    - For custom trips, check DynamoDB fog cache first; on miss, fetch Open-Meteo (`https://api.open-meteo.com/v1/forecast?latitude=...&longitude=...&hourly=visibility&timezone=Asia/Kolkata`, `httpx` timeout `3.0s`), cache in DynamoDB, and fall back to `2000.0` m clear visibility if Open-Meteo errors so custom requests never crash.
  - **Tests:** `backend/tests/test_store_and_fog.py` (mocked `boto3` / `httpx`).
  - **Implemented extras for later phases:** `get_briefing_meta`, `update_watch_verdict`, `verdict_level`, expired-item filtering in `list_watches`, `fog.stations_for_legs`, `fog.corridor_visibility`, `fog.visibility_for_legs`, `fog.visibility_for_request` (per-station scheduled passage hour; ±3h nearest-hour guard before clear-air fallback).
  - **Verified:** `backend` `uv run pytest -q` → `32 passed`; `uv run ruff check .` clean.

- [x] **Phase 3 — Strands Agent (Bedrock Nova Pro) + Polly `Kajal` Bilingual Voice**
  - **`backend/kohracall/agent.py`:**
    - Build a Strands `Agent(model=BedrockModel(model_id=os.environ.get("MODEL_ID", "us.amazon.nova-pro-v1:0"), temperature=0.2), tools=[...])`.
    - Expose 5 `@tool` functions wrapping `catalog.py`, `fog.py`, and `cascade.py`: `get_schedule`, `get_corridor_fog`, `get_upstream_reports`, `compute_cascade`, `assess_connection`. Each tool logs its execution duration (`ms`) via `store.append_step(...)`.
    - Request structured output (`headline`, `script_en` ≤ 70 words, `script_hi` Devanagari ≤ 70 words) instructing the model to quote exact times/delays from `compute_cascade` / `assess_connection`.
    - Re-compute final `VerdictResult` from `cascade.evaluate_trip(...)` (replacing `headline` only if the LLM's headline contains the exact predicted arrival `HH:MM`, else keeping `cascade.default_headline(...)`).
    - **Fallback:** If Bedrock raises any exception, log a fallback `reasoning` step and generate clean deterministic English + Hindi scripts from `TripEvaluation`.
  - **`backend/kohracall/voice.py`:**
    - Call `polly.synthesize_speech(Engine="neural", VoiceId="Kajal", OutputFormat="mp3", LanguageCode="en-IN" | "hi-IN", Text=...)` for both scripts.
    - Upload MP3 bytes to `s3://$AUDIO_BUCKET/audio/<briefing_id>/en.mp3` and `hi.mp3`.
    - Helper `presign_audio_urls(audio_keys)` returning 1-hour presigned `get_object` URLs (`{"en": url, "hi": url}`).
  - **Tests:** `backend/tests/test_agent_and_voice.py` (verify tool step logging, Bedrock failure fallback, and Polly/S3 calls).
  - **Implemented extras:** 45 s agent timeout guard (`AGENT_TIMEOUT_SECONDS`); LLM scripts are only kept if they quote the exact deterministic predicted arrival, pickup departure, and delay minutes (English) plus Devanagari (Hindi), otherwise the deterministic template is used; simulated delay labels enforced in both fallback templates; tools expose scenario-simulated vs Open-Meteo sources.
  - **Verified:** `backend` `uv run pytest -q` → `50 passed`; `uv run ruff check .` clean.

- [x] **Phase 4 — Lambda Handlers (`api.py`, `worker.py`, `corridor_check.py`)**
  - **`backend/handlers/api.py`:**
    - `GET /trains` → `200` `get_train_catalog().model_dump(by_alias=True)`.
    - `POST /briefings` → parse & validate `BriefingRequest` (scenario mode fills omitted `legs` and `pickup` from the scenario defaults; provided legs are validated for train/station/order/date), generate `briefing_id` (`uuid4().hex[:12]`), `store.create_briefing(...)`, if `alert.email` provided save watch + `sns.subscribe`, async-invoke `WORKER_FUNCTION_NAME` (`InvocationType="Event"`), return `202 {"briefingId": briefing_id}`. Worker invoke failure marks briefing `error` and returns `500`.
    - `GET /briefings/{id}` → `store.get_briefing(id)` (`404` if missing), attach fresh presigned audio URLs if `audioKeys` exist (done briefings always include `audio` with `en`/`hi`, empty strings if Polly failed), return `200` `BriefingResult.model_dump(by_alias=True, exclude_none=True)`.
    - `POST /briefings/{id}/watch` → validate `{"email": ...}`, `404` for missing briefing, save watch with existing verdict + `sns.subscribe(TopicArn=ALERTS_TOPIC_ARN, Protocol="email", Endpoint=email)`, return `202 {"subscribed": True}` (`502` if SNS subscribe fails, watch still saved).
  - **`backend/handlers/worker.py`:**
    - Structured JSON logs to stdout (CloudWatch) with `briefingId`, step count, and latencies (`agentMs`, `voiceMs`, `totalMs`).
    - Run `agent.run_briefing(...)` (which already logs tool steps and any fallback reasoning step); on success append the `reasoning` synthesis step, the deterministic `verdict` step, then run `voice.synthesize(...)`. If Polly fails, still mark briefing `done` with empty `audioKeys` and an `audio` step noting audio unavailable; `store.complete_briefing(...)` and refresh any watch `lastVerdict`; on unhandled error call `store.fail_briefing(...)`.
  - **`backend/handlers/corridor_check.py`:**
    - Triggered every 15 min by EventBridge Scheduler: re-resolve visibility with `force_refresh=True` (skips DynamoDB fog cache, fetches live Open-Meteo for custom trips; scenarios keep overrides), re-run `cascade.evaluate_trip` (no LLM cost) on active `TRIP#* / WATCH` items, and if verdict worsened (`store.LEVEL_RANK` increases) and `store.try_record_alert(id, new_level)` succeeds, publish a JSON alert (marked simulated for scenario trips) to `ALERTS_TOPIC_ARN`; always refresh changed watch verdicts.
  - **Extras / supporting changes:** `agent.run_briefing` now returns `"fallback": bool` so the worker doesn't duplicate the fallback reasoning step; `fog.py` adds `force_refresh` support used by corridor checks.
  - **Tests:** `backend/tests/test_handlers.py` covering every route response parsed with `kohracall.models`, scenario defaults, email watch/SNS subscribe, presigned audio, worker success/fallback/Polly-failure/crash paths, and corridor worsening/dedup/improvement; plus `force_refresh` tests in `test_store_and_fog.py`.
  - **Verified:** `backend` `uv run pytest -q` → `99 passed`; `uv run ruff check .` clean.

- [x] **Phase 5 — Live AWS Deploy & End-to-End Backend Smoke Test**
  - Ran `cd infra && npm run build && npm test` (`2 passed`), `npm run preflight` (account `325054522331`, `us-east-1`, Polly `Kajal`, Bedrock `us.amazon.nova-pro-v1:0` OK), and `npm run deploy` (`KohraCallStack` deployed cleanly in 107s).
  - Recorded `ApiUrl`, `TableName`, `AudioBucketName`, `AlertsTopicArn` in **Live Deployed Stack Outputs** below; added `cdk-outputs.json` to `infra/.gitignore`.
  - Smoke-tested live endpoints:
    1. `GET /trains` returned `200` with 6 trains & 3 scenarios.
    2. `POST /briefings` (`kanpur-fog-night`, `f4d67927fcec`) returned `202` and polled live `0 -> 5 -> 7 -> 8` steps to `done`: `RED`, `07:00 -> 09:15`, `+135m`, connection `12011` (`-115m`, `HIGH`), `fallback: false`, Devanagari Hindi script, and presigned `audio.en` (77 KB) / `audio.hi` (92 KB) 24 kHz MPEG Layer III MP3s.
    3. Custom Open-Meteo trip (`12451` `CNB -> NDLS`, `cac694dddf5f`) completed `done` with 8 steps, `get_corridor_fog` source `open-meteo`, `GREEN`, `fallback: false`, and presigned EN/HI MP3s.
    4. Verified structured JSON logs in CloudWatch `/aws/lambda/KohraCallStack-WorkerFn847949AF-ZUYv05AtWw2z` (`agentMs: 5542`, `voiceMs: 837`, `totalMs: 6710`, `maxMem: 142–159 MB`) and invoked `KohraCallStack-CorridorCheckFn70017CF7-U2AQOWGaLTDY` (`StatusCode: 200`, `{"checked": 0, "worsened": 0, "alerts": 0, "errors": 0}`).

---

### Frontend Departure-Board UI Lane (Phases 6–7)

- [x] **Phase 6 — Frontend Departure-Board UI (`/design-taste-frontend`)**
  - Redesigned `web/` in obsidian (`#0d0f11`), warm sandstone (`#f3efe4`), and signal crimson (`#d62839`) with Plus Jakarta Sans, IBM Plex Mono, and Noto Sans Devanagari.
  - Added bespoke Indian Railways winter fog photography (`web/public/images/`), dark centered nav, full-bleed misty locomotive hero, obsidian Live Train Dashboard (`Dashboard` / `Search` / `Alerts` tabs, route track, quick-pick scenarios), interactive 3D fog corridor (`CorridorFog3D.tsx`), warm sandstone **Ask KohraCall** bilingual voice banner, dark **AI-Powered Insights** reasoning timeline, **Know before you go** 3D topographic corridor fog map (`CorridorMap3D.tsx`) with 4-step AWS strip, and **Built for every traveller** misty platform section.
  - Pruned unused kit demo files from `web/public/assets/` (38 MB → 412 KB, 14 runtime files kept) and ignored `.taste-skill/` in `.gitignore`.
  - Verified: `next build` static export clean, `eslint` clean, `node lib/api.test.mjs` (`3/3`), screenshots reviewed at `1440`, `768`, and `390` (`heights 1 1 1 1 1 1` desktop, `1 2 2 2 1 1` mobile).

- [x] **Phase 7 — Design Gate Verification & Live API Wiring**
  - Fixed live-API integration bugs in `web/components/KohraApp.tsx`: complete 2-leg `SCENARIO_PRESETS` (so `kanpur-fog-night` and `rajdhani-corridor-fog` keep their connection risk on live runs), `DEFAULT_DATE = "2026-12-20"` for live Open-Meteo checks, editable/auto-advancing `leg2Date`, and `<audio key={audioSrc}>` lifecycle with safe `play()` promise handling.
  - Restored missing kit runtime file `web/public/assets/ui/ui.js` (fixed `layout.js` 404).
  - Resolved all fixable `/design-taste-frontend` findings (from 27 open FAILs down to 0 open FAILs with 3 documented 16px card-padding waivers in `web/.taste-skill/waivers.json`): unified pill button system matching `system.css` specificity, flush `.wrap` hero strip & mobile nav, domain-noun headings, compact `#board` and `#briefing` vertical rhythm fitting within 900px, `.kc-others-card` hole cleared, `#pipeline` `align-items: start` without horizontal rule, and 3D canvas badges moved off `<canvas>`.
  - Added 640px mobile JPEG variants (`web/public/images/*-640.jpg`) + `srcSet`/`sizes` so `perf.mjs` passes cleanly (`0 FAIL, 5 WARN`; mobile transfer `428.6 KiB`, images `67.9 KiB`, CLS `0.000`, LCP `128–180 ms`).
  - Verified: `copy-lint.mjs` `0 FAIL, 1 WARN`; `gate.mjs out/index.html` **`GATE: PASS`** (round 2/3, 3 waivers); `next build`, `eslint`, and `node lib/api.test.mjs` (`3/3`) clean.
  - Wired `web/.env.local` (gitignored) to live `ApiUrl` (`NEXT_PUBLIC_USE_MOCK=0`) and verified end-to-end in browser (`http://127.0.0.1:3005`):
    - Initial load: `0` console/CORS/network errors (`OPTIONS /trains` `204`, `GET /trains` `200`).
    - 1-click **Try live fog scenario** (`542bd0483b30`): `DONE · 8 steps · 6778 ms`, `RED`, `+135 min` (`07:00 -> 09:15`), `12011 · -115m · HIGH`, EN MP3 played (`14.33s`, `readyState: 4`), HI MP3 loaded (`16.01s`, `readyState: 4`).
    - Custom live Open-Meteo trip (`12451` `CNB -> NDLS`, `57864d5a95b5`): `DONE · 8 steps · 11021 ms`, `Open-Meteo live` (`ETW 3540 m`, `Clear`), `GREEN`, `On time` (`05:55 -> 05:55`). Note: generated Hindi wording for `12451` was awkward — optional prompt polish for Phase 8.

---

### Shared Convergence & Submission (Phases 8–9)

- [x] **Phase 8 — AWS Amplify Hosting & Production Hardening**
  - Created Git-connected AWS Amplify Hosting app `KohraCall` (`d17gwotjhqtmo5`, branch `main` with auto-build enabled, `AMPLIFY_MONOREPO_APP_ROOT=web`, `NEXT_PUBLIC_API_URL=https://7v8n7o6jwf.execute-api.us-east-1.amazonaws.com`, `NEXT_PUBLIC_USE_MOCK=0`, Node 22).
  - Build #1 (`BUILD`, `DEPLOY`, `VERIFY`) succeeded at **https://main.d17gwotjhqtmo5.amplifyapp.com**.
  - Tightened `BriefingNarrative.script_hi` prompt guidance in `backend/kohracall/agent.py` and locked down API Gateway CORS via `npx cdk deploy -c "allowOrigins=https://main.d17gwotjhqtmo5.amplifyapp.com,http://localhost:3000"`.
  - Verified live public Amplify URL end-to-end in browser:
    - Initial load: no login wall, `0` console/CORS/network errors (`OPTIONS /trains` `204`, `GET /trains` `200`).
    - **Try live fog scenario** (`c76d43e38d50`): `DONE · 8 steps · 9189 ms`, `RED`, `+135 min` (`07:00 -> 09:15`), `12011 · -115m · HIGH`, crisp EN + HI transcripts, EN MP3 played (`29.4s`, `readyState: 4`), HI MP3 loaded (`30.0s`, `readyState: 4`).
    - Custom live Open-Meteo trip (`12451` `CNB -> NDLS`, `d7cc849ab9ba`): `DONE · 8 steps · 10116 ms`, `Open-Meteo live` (`ETW 3540 m`, `Clear`), `GREEN`, `On time` (`05:55 -> 05:55`), EN + HI MP3s loaded. (Note: Nova Pro still produced awkward Hindi phrasing on the short `GREEN` run — optional follow-up to prefer the deterministic Hindi template.)
    - **Alerts** tab inline email validation confirmed (`"Write an email address with an @."`, no request fired).

- [ ] **Phase 9 - Freeze, Demo Video & Final Submission (by Dec 20, 22:00 IST)**
  - Feature freeze by **Dec 20, 18:00 IST**.
  - [x] Demo QA fixes before recording:
    - Nav and footer **Try live fog scenario** buttons now share `web/components/ScenarioCta.tsx`, dispatching `kohracall:run-scenario`; `KohraApp` listens, resets to the live Dashboard scenario, and scrolls to `#board` (locally verified: click → `Checking` → `Dashboard` / `12417`).
    - `extractCorridorVisibility` only falls back to labelled scenario fixtures when a scenario id is present; custom Open-Meteo trips return parsed station readings or an empty state. `CorridorFog3D` no longer invents `PRYJ 140m / CNB 40m` points, and the clear-corridor fog step now lists every station reading so the 3D corridor renders real Open-Meteo values.
    - GREEN Hindi always uses deterministic `_fallback_script_hi`, avoiding awkward Nova Pro "on time" wording while keeping exact numbers; delayed Hindi must also quote the scheduled arrival time or it falls back to the clean template.
    - Fixed `cascade.predict_arrival` worst-visibility tracking so clear corridors report the real live minimum (e.g. `ETW 3540m`) instead of the `2000m` fallback; added regression assertion.
    - Header verified at `420/390/360/320px`: full wordmark, CTA pill, and menu toggle fit with no horizontal overflow.
    - Verified: backend `105 passed` + ruff clean; web `npm run lint`, `next build`, `node lib/api.test.mjs` (`3/3`); infra `npm run build`, `npm test` (`2/2`).
  - [x] Full pre-submission QA against the live deployment (`https://main.d17gwotjhqtmo5.amplifyapp.com`, Dec 20):
    - Local suites: backend `105 passed` + ruff clean; infra `npm run build` + `2 passed`; web eslint + `next build` + `node lib/api.test.mjs` (`3/3`).
    - Live API suite **108/108**: `GET /trains` (6 trains, 3 scenarios) + CORS locked to Amplify origin and rejects disallowed origins, `OPTIONS` 204 preflight, 7 invalid-payload `400`s + `404`s, all 3 scenarios match deterministic fixtures (`RED +135`, `RED +168`, `AMBER +57`) with 8 timeline steps, no Bedrock fallback, clean EN/HI scripts, and presigned EN/HI MP3s fetched as `audio/mpeg`; custom Open-Meteo GREEN `12451` reports real `ETW 3540m` consistently across fog step, cascade summary, Hindi script, and 3D data; watch validation + SNS subscribe.
    - Live browser E2E **78/78** (headless Edge CDP at 1440×900, 390×844, 320px): hero/nav/footer CTAs, all 3 scenario cards, custom single-leg GREEN and 2-leg `12417 + 12011` custom on-time connection, inline form validation, EN + HI audio playback/pause with track switch, Ask KohraCall chips/query routing, Alerts watch flow, 3D canvas render + pause toggle + `Open-Meteo live` label with no fake fog points, 390/320px nav + forms + footer no horizontal overflow, zero console errors/exceptions/failed requests.
    - Live DOM/accessibility audit **16/16**: `lang=en`, responsive viewport, single `h1`, all images `alt`, labelled controls, named buttons/links, no duplicate ids, all 18 in-page anchors resolve, mobile menu opens/Escape closes/navigates and closes, all images loaded.
    - Live AWS health: CorridorCheckFn invoke `200` (`checked: 12, worsened: 0, alerts: 0, errors: 0`), Lambda `0` errors/throttles, API Gateway `0` 5xx, CloudWatch structured Worker logs, DynamoDB briefing `fc0f00a0bc4a` has `META` + `STEP#01`–`STEP#08` + `audioKeys` + `expiresAt` (+24h) with table TTL enabled on `expiresAt`, S3 bucket private (anonymous GET `403`, public-access block all true, 1-day lifecycle), EventBridge Scheduler enabled (`rate(15 minutes)`).
  - [ ] Record 90-second demo video + screenshots (Amplify UI + CloudWatch/DynamoDB trace proof for judges).
  - [x] Finalized `README.md` (live Amplify URL, API URL, architecture diagram, deterministic-math rule, verification results, data honesty note, and complete **AI tools disclosure**).
  - [x] Audited `git log --format="%h %ad %an: %s" --date=iso` — all commits fall within `2026-12-18 01:37 IST` – `2026-12-20 23:59 IST` (strictly inside Dec 17 08:00 IST – Dec 20 23:59 IST) and include both teammates (**Chandan K T** and **Arkesh N Raj**).

---

## Live Deployed Stack Outputs
*(Populated in Phase 5 after `npx cdk deploy` and Phase 8 after Amplify setup)*
- `AmplifyAppId`: `d17gwotjhqtmo5`
- `AmplifyUrl`: `https://main.d17gwotjhqtmo5.amplifyapp.com`
- `ApiUrl`: `https://7v8n7o6jwf.execute-api.us-east-1.amazonaws.com`
- `TableName`: `KohraCallStack-TableCD117FA1-DMWQU96T928D`
- `AudioBucketName`: `kohracallstack-audiobucket96beecba-c4qwjrcoy9be`
- `AlertsTopicArn`: `arn:aws:sns:us-east-1:325054522331:KohraCallStack-AlertsTopic3414BE91-pU4aZTsSPT8j`
- `ApiFn`: `KohraCallStack-ApiFnE0725F78-GwFNtpOo6e4k`
- `WorkerFn`: `KohraCallStack-WorkerFn847949AF-ZUYv05AtWw2z`
- `CorridorCheckFn`: `KohraCallStack-CorridorCheckFn70017CF7-U2AQOWGaLTDY`
