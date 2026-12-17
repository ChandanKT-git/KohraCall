# KohraCall

Fog delay alerts for overnight trains in India. Enter a train journey (or tap **Try live fog scenario**) and KohraCall checks fog upstream of your train, works out the knock-on delay and connection risk, and gives you a Green / Amber / Red verdict with a short English and Hindi audio briefing.

Built for the WeMakeDevs × AWS Winter Hacks (Dec 17–20, 2026).

> Status: scaffold. Handlers and the cascade model are stubs.

## Architecture

- **web/**: Next.js static export + Tailwind, hosted on AWS Amplify (`amplify.yml`)
- **infra/**: AWS CDK (TypeScript): API Gateway HTTP API, three Python Lambdas, DynamoDB, S3, SNS, EventBridge Scheduler
- **backend/**: Python 3.12 (`uv`): Strands Agents SDK + Amazon Bedrock, Amazon Polly (Kajal, en-IN + hi-IN)
- **contract/**: shared API types and fixtures (the handshake between web and backend)
- **data/**: curated train schedules, corridors, demo scenarios

```
Browser ─▶ API Gateway ─▶ api λ ─(async)▶ worker λ ─▶ Strands agent ─▶ Bedrock
                              │                 ├─▶ Polly ─▶ S3 (presigned audio)
                              └──── DynamoDB ◀──┘
EventBridge Scheduler ─▶ corridor-check λ ─▶ DynamoDB, SNS
```

## Local development

```bash
# backend
cd backend && uv sync && uv run pytest

# web (uses contract fixtures when NEXT_PUBLIC_API_URL is empty)
cd web && npm install && cp .env.example .env.local && npm run dev

# infra (needs Docker for Python bundling and AWS credentials to deploy)
cd infra && npm install && npx jest && npx cdk synth
npx cdk bootstrap && npx cdk deploy            # optional: -c modelId=<bedrock-model-or-profile-id>
```

## Data sources

- Visibility: [Open-Meteo](https://open-meteo.com/) hourly forecast (real).
- Schedules: hand-curated from public timetables in `data/trains.json`.
- Upstream train delays in demo mode are **simulated** and labelled as such in the UI.

## AI tools disclosure

This project was planned and scaffolded with help from the Antigravity coding agent (Claude). All generated code is reviewed by the team. This section will list every AI tool used before submission.
