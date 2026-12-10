# Deploying SkillOS

This guide is for platform teams running SkillOS for a large organization. For identity
setup (SSO, SCIM) see [identity.md](identity.md).

## What runs

| Component | Image | Scales | Notes |
|---|---|---|---|
| Web | `frontend/Dockerfile` (nginx) | horizontally, stateless | Serves the app and forwards `/api` and `/scim` to the API, so browsers see one origin. |
| API | `backend/Dockerfile` | horizontally, stateless | FastAPI. Probes: `/health` (liveness), `/ready` (readiness). |
| Worker | same image, `rq worker skillos --url $REDIS` | horizontally | Video extraction jobs. |
| Migrations | same image, `alembic upgrade head` | run once per release | Run before new API pods start (Kubernetes Job, Helm pre-upgrade hook, ECS one-off task). |
| PostgreSQL 14+ | managed (RDS, Cloud SQL, Azure Database) | vertical + read replicas | The only system of record. Turn on automated backups and point-in-time recovery. |
| Redis 6+ | managed (ElastiCache, Memorystore, Azure Cache) | | Rate limits shared across replicas, live-session fan-out, job queue. Holds nothing that must survive a restart. |
| Storage | shared volume at `SKILLOS_STORAGE_DIR` | | Uploaded videos and evidence frames. Must be shared by API and worker (EFS, Azure Files, Filestore). |

With several API replicas, Redis is required: without it, rate limits and live updates are per process.

## Release procedure

1. Build and push both images, tagged with the commit SHA.
2. Run the migration job with the new image: `alembic upgrade head`. Migrations are written to be
   additive, so the old API version keeps working against the new schema during the rollout.
3. Roll out API, worker and web. API pods become ready only when `/ready` returns 200.

Roll back by redeploying the previous images. Downgrade the schema (`alembic downgrade -1`) only if a
release notes says so.

### Upgrading a database created before migrations existed

Versions up to 0.1 created tables on startup. Mark that schema as the baseline once, then upgrade:

```bash
alembic stamp 0001
alembic upgrade head
```

## Production settings

`SKILLOS_ENV=production` refuses to start unless:

- `SKILLOS_JWT_SECRET` is at least 32 random characters;
- `SKILLOS_DATABASE_URL` is PostgreSQL (`postgresql+psycopg://...`);
- `SKILLOS_SEED_DEMO_DATA=false` and `SKILLOS_AUTO_CREATE_SCHEMA=false`;
- `SKILLOS_PUBLIC_WEB_URL` is `https://`.

Also set:

| Setting | Why |
|---|---|
| `SKILLOS_ENCRYPTION_KEY` | Encrypts SSO client secrets. Without it the key is derived from the JWT secret, so rotating that secret makes stored client secrets unreadable. |
| `SKILLOS_PUBLIC_API_URL` | Usually the same as the web URL (nginx forwards `/api`). The SSO redirect URI is built from it. |
| `SKILLOS_ALLOW_SELF_REGISTRATION=false` | For a single-company deployment. |
| `SKILLOS_LOG_FORMAT=json` | One JSON object per line, with `request_id`, route, status, latency and user id. |
| `FORWARDED_ALLOW_IPS` | The load balancer's addresses, so client IPs in logs, audit entries and rate limits are real. The default `*` trusts any proxy; keep it only if the API is reachable solely through the load balancer. |

Keep secrets in your secret manager (Vault, AWS Secrets Manager, Azure Key Vault, Kubernetes
Secrets) and inject them as environment variables.

### Sizing

Each API process holds up to `SKILLOS_DB_POOL_SIZE + SKILLOS_DB_MAX_OVERFLOW` (default 30) database
connections. Keep `replicas × WEB_CONCURRENCY × 30` below PostgreSQL's `max_connections`, or put
PgBouncer (transaction mode) in front. Prefer `WEB_CONCURRENCY=1` and more replicas: each process
keeps its own metrics.

A starting point for ~10,000 learners: 3 API replicas (1 vCPU, 1 GB each), 2 workers (2 vCPU, 4 GB
each, for FFmpeg), 2 web replicas (0.25 vCPU), PostgreSQL with 2 vCPU / 8 GB, Redis 1 GB.
Video extraction is the heaviest work; scale workers on the queue length.

## Observability

- **Logs**: JSON to stdout. Every response carries `X-Request-ID`; the same id is in the log
  lines and in audit entries, so a support ticket quoting it leads straight to the trace. An incoming
  `X-Request-ID` from your load balancer is kept.
- **Metrics**: Prometheus at `/metrics` on the API port:
  `skillos_http_requests_total{method,route,status}`, `skillos_http_request_duration_seconds`,
  `skillos_http_requests_in_flight`, `skillos_websockets_open`, plus process metrics. Routes are
  templates (`/api/v1/sessions/{session_id}`), so label cardinality stays bounded. The web
  container doesn't forward `/metrics`; scrape the API service directly.
- **Suggested alerts**: 5xx rate above 1% for 5 minutes; p95 latency above 1 s; `/ready` failing;
  RQ queue length growing for 15 minutes; spike in `auth.locked` or `sso.failed` audit events.

## Security

- TLS ends at your load balancer or ingress; HSTS is sent in production.
- The API sends `nosniff`, `DENY` framing, `no-referrer` and a restrictive CSP. The web
  container sends a CSP that allows only this origin (plus Google Fonts) and the camera.
- Sign-in sessions are stored server-side. Deactivating a user, changing their role, a password
  change or SCIM deprovisioning ends their sessions immediately. Refresh tokens rotate, and reusing
  an old one ends the session.
- Passwords are hashed with Argon2id. Accounts lock after `SKILLOS_MAX_FAILED_LOGINS` failures for
  `SKILLOS_LOCKOUT_MINUTES`.
- SSO client secrets are encrypted at rest; SCIM tokens are stored only as SHA-256 hashes.
- Every organization's data is isolated by `org_id` in each query; objects from another
  organization are reported as not found.

## Data protection

- **Retention**: evidence frames (`SKILLOS_EVIDENCE_FRAME_RETENTION_DAYS`, default 30) and audit
  entries (`SKILLOS_AUDIT_RETENTION_DAYS`, default keep forever) are purged every 6 hours by each
  API replica; the purge is idempotent.
- **Audit export**: admins download the audit log as CSV or JSON Lines
  (`GET /api/v1/audit-logs/export`) for a SIEM or an auditor. Exports are themselves audited.
- **Backups**: PostgreSQL backups plus the storage volume are the complete state. Test restores.
- **Leavers**: deprovisioning (admin, SCIM or SSO) deactivates the account rather than deleting
  it, because assessments and audit records refer to it.
