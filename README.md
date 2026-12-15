# SkillOS

Capture how experts perform practical tasks, turn that into executable skill graphs, guide learners through them with camera and measurement evidence, and verify competency from that evidence.

First domain: **low-voltage (12 V) solar lighting installation and troubleshooting** on isolated training rigs.

> ⚠️ The seeded solar procedures are demo content and **have not been reviewed by a qualified solar technician**. Have them reviewed before anyone uses them on real equipment. SkillOS is scoped to isolated low-voltage DC training systems; the validator rejects procedures that mention mains voltage.

## Status

| Area | State |
|---|---|
| Skill graph schema, validator, NetworkX graph | ✅ working, tested |
| Session state machine + orchestrator | ✅ working, tested |
| Deterministic evidence validation (VERIFIED / UNCERTAIN / FAILED) | ✅ working, tested |
| Competency scoring + progression levels | ✅ working, tested |
| REST API (auth, RBAC, org isolation, skills, videos, sessions, assessments) | ✅ working, tested |
| Video → skill extraction pipeline (FFmpeg + OpenAI or Hugging Face) | ✅ implemented; needs AI provider config and FFmpeg to run. Not yet tested against a real video |
| AI providers: OpenAI, Hugging Face Inference Providers; local Whisper transcription | ✅ implemented; Hugging Face path tested with a fake client, not yet against live models |
| Camera observation (vision model) | ✅ implemented; needs AI provider config. Tests use a stub |
| YOLO detector | interface only; needs weights trained on solar components |
| React web app (landing, sign-in with SSO, dashboards, library, workspace with camera, capture, review/graph editor, reports, competency, org, admin console, account) | ✅ builds and runs against the API; camera flow needs a real browser + OpenAI config |
| Android app (Kotlin) | ⏳ planned |
| Alembic migrations | ✅ versioned schema; CI checks the models match |
| Enterprise identity: OIDC single sign-on, SCIM 2.0 provisioning, server-side sessions, lockout | ✅ working, tested against a fake identity provider; see [docs/identity.md](docs/identity.md) |
| Audit log with CSV / JSON Lines export | ✅ working, tested |
| Operations: JSON logs, request ids, Prometheus metrics, readiness probe, production config checks | ✅ working, tested; see [docs/deployment.md](docs/deployment.md) |

## How it decides things

AI proposes, deterministic code decides. The model drafts skill graphs and describes camera frames. Rules in `backend/app/validation/evidence.py` decide every verdict, `backend/app/sessions/orchestrator.py` is the only code that moves a session, and every score in a report is computed from the session's event log. See [docs/architecture.md](docs/architecture.md).

Key guarantees, each covered by tests:

- A safety-critical step never passes on learner confirmation alone, and polarity must be measured, not just photographed.
- If the camera can't see something, the result is UNCERTAIN, never VERIFIED.
- Object detection alone never verifies a step.
- Clients cannot submit visual evidence directly. It is produced on the server from an uploaded frame.
- A reversed-polarity reading blocks the session (`BLOCKED_BY_SAFETY`) until a correct reading is submitted.
- Generated skills are saved as drafts. Publishing needs zero validator errors and an expert who acknowledges every warning.

## Run locally (no Docker)

Requires Python 3.12+.

```bash
cd backend
python -m venv .venv
.venv/Scripts/activate          # Windows; use `source .venv/bin/activate` elsewhere
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open http://localhost:8000/docs for the interactive API docs. By default this uses SQLite and seeds a demo organization:

| Account | Role |
|---|---|
| admin@demo.skillos.dev | admin |
| expert@demo.skillos.dev | expert |
| learner@demo.skillos.dev, learner2@demo.skillos.dev | learner |

Password for all: `skillos-demo-2026`

## Run the web app

Requires Node 20+. With the API running on port 8000:

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. The dev server proxies `/api` (including WebSockets) and `/scim` to the API.

## Run with Docker

```bash
cp .env.example .env    # fill in values
docker compose up --build
```

This starts PostgreSQL, Redis, a one-off migration job, the API on port 8000, an RQ worker for video jobs (FFmpeg included), and the web app at **http://localhost:8080**, which serves the app and forwards `/api` and `/scim` to the API on the same origin.

With Redis configured, rate limits and live session updates are shared through Redis, so you can run several API replicas behind a load balancer. Without Redis they work per process, which is fine for a single API server.

## Running in production

See [docs/deployment.md](docs/deployment.md) for the release procedure, production settings, sizing, monitoring and data protection, and [docs/identity.md](docs/identity.md) for connecting Microsoft Entra ID, Okta, Google Workspace and other identity providers. With `SKILLOS_ENV=production` the API refuses to start with unsafe settings.

## Tests

```bash
cd backend
python -m pytest -q
```

CI (`.github/workflows/ci.yml`) runs the suite on SQLite and PostgreSQL, checks migrations against the models, builds the web app and both Docker images. Set `SKILLOS_TEST_DATABASE_URL` to run the suite against your own PostgreSQL.

To change the database schema, edit the models, then run `alembic revision --autogenerate -m "what changed"` in `backend/` and review the generated file.

## Configuration

See [.env.example](.env.example). Without AI settings, extraction returns `503 AI is not configured`, camera observation returns 503, and the assistant shows the approved step text with a label saying so. `GET /api/v1/system/capabilities` reports what is configured.

### AI provider

`SKILLOS_AI_PROVIDER` picks who handles chat and vision calls:

| Provider | Settings | Notes |
|---|---|---|
| `openai` (default) | `OPENAI_API_KEY`, `OPENAI_MODEL` | Responses API with strict structured outputs |
| `hf` | `HF_TOKEN`, `SKILLOS_HF_MODEL` (e.g. `Qwen/Qwen2.5-VL-72B-Instruct`) | Hugging Face Inference Providers via the OpenAI-compatible router. The model must accept images |

Every structured reply is checked against its JSON schema, whichever provider is used. Open models don't always follow a schema, so on the `hf` provider a reply that fails the check gets one retry that names the problem; if it fails again the call errors instead of passing bad data on.

Transcription is set separately. `SKILLOS_WHISPER_MODEL=small` runs Whisper locally with `faster-whisper` (install it with `pip install faster-whisper`); otherwise `OPENAI_TRANSCRIPTION_MODEL` is used if set.

Live session updates use a WebSocket at `/api/v1/sessions/{id}/ws`. The client sends `{"type": "auth", "token": "<access token>"}` as its first message (the token is never put in the URL, where it would end up in logs) and receives `{"type": "ready"}` once accepted.

Camera frames uploaded as evidence are deleted after `SKILLOS_EVIDENCE_FRAME_RETENTION_DAYS` days (default 30, `0` keeps them). Verdicts and scores derived from them are kept.

## Repository layout

```
backend/app/
  core/         config, db, request context, observability, rate limit
  identity/     account rules (passwords, lockout, people), sign-in sessions and tokens, OIDC, secret encryption
  compliance/   audit log, retention purges
  models/       SQLAlchemy models (org, identity, audit, skill, session, video, assessment)
  api/v1/       routers
  api/schemas/  request and response models, one module per router
  api/deps.py   auth dependencies (current user, roles, org scoping)
  api/system.py health, readiness, metrics, capabilities
  api/scim.py   SCIM 2.0 provisioning
  skillgraph/   schema, validator, graph, publish service
  sessions/     state machine, orchestrator, websocket hub
  validation/   evidence evaluation
  assessment/   scoring and competency
  ai/           AI gateway (OpenAI or Hugging Face), extraction, observation, instruction
  video/        FFmpeg processing, extraction pipeline
  cv/           detector interface
  seed/         demo data and the three solar modules
frontend/src/
  api/          typed client with token refresh
  auth/         auth context
  components/   app shell and UI primitives
  features/     page sections: learning workspace panels, admin console tabs
  hooks/        data, camera and live-session hooks
  pages/        one file per route
docs/           architecture, deployment, identity (SSO/SCIM)
backend/migrations/  Alembic migrations
.github/workflows/   CI
```
