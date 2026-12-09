# PostgreSQL migration audit

Audit date: 2026-12-03 (Asia/Kolkata). Scope: repository source, deployment manifests, migrations, tests, dependency metadata and historical reports. Audit only; no application code, database, production environment or infrastructure was changed. The six requested reports are the only intended additions.

## Decision

**ADDITIONAL VERIFICATION REQUIRED**

The application already uses standard PostgreSQL TCP through Python psycopg. Implementation can be planned without replacing the ORM, but production cutover is not approved by this audit. Target TLS, role privileges, production topology, aggregate connection bounds, final data freshness and rollback feasibility need evidence. The infrastructure specification and reported prior restore are supplied requirements/history, not independently verified results.

## Evidence and limits

Read repository file inventory including hidden deployment/configuration files, source and dependency searches; inspected central connection, startup, migrations, auth, scheduler and job claim implementations. Read local database-related environment **names only** without printing values. Inspected installed distribution metadata and performed an offline SQLAlchemy/psycopg connection-option parsing check using a documentation-only IP and fake password. No network database connections, migrations, builds, automated test suite, restores or live Vercel inspections were run. No AGENTS.md was found inside the repository; parent directory enumeration was denied, so ancestor-specific instructions could not be discovered that way. Historical NEON reports are not current runtime proof.

Existing working tree modifications were present in `app/saas/agents.py`, `app/saas/training.py`, `frontend/src/app/(app)/settings/page.tsx`, `tests/test_training.py`; left intact. Findings refer to this working tree, not an immutable production commit.

## 1. Dependencies and actual runtime

| Component | Declared version | Locally installed evidence | Implication |
|---|---|---|---|
| SQLAlchemy | `2.1.4` (`requirements.txt:4`) | 2.1.4 | Existing synchronous ORM; retain |
| psycopg with binary extra | `>=3.2,<4` (`requirements.txt:5`) | psycopg 3.3.6, psycopg-binary 3.3.6 | Standard TCP/libpq driver; deployment can drift because range is unlocked |
| libpq | bundled, not separately pinned | `psycopg.pq.version()=180006`, binary implementation | Local libpq 18.6; not proof of deployed binary |
| Alembic | `1.20.0` (`requirements.txt:12`) | 1.20.0 | Existing schema management; retain |
| FastAPI / uvicorn | 0.143.2 / 0.53.0 | Same locally | Python backend, not Node database code |
| APScheduler | 3.11.3 | Same locally | In-process scheduling is deployment-sensitive |
| Next / React / React DOM | 16.3.8 / 19.2.8 / 19.2.8 | Same in local node_modules | Static frontend; no PostgreSQL dependency |
| TypeScript | 5.9.3 | Same locally | Frontend build dependency |

`frontend/package.json` and `frontend/package-lock.json` contain no pg, postgres.js, @neondatabase/serverless, @vercel/postgres, Prisma, Drizzle, TypeORM, Sequelize or Kysely dependency. No other PostgreSQL driver, psycopg_pool, asyncpg or psycopg2 is declared in Python requirements. Production installed versions remain unverified. `requirements-dev.txt` adds pytest and respx; no PostgreSQL driver. There is an npm lockfile but no Python resolution lockfile.

## 2. Neon coupling

No executable Neon SDK/API/adapter import, Neon HTTP query, Neon WebSocket database transport, branching API, branch provisioning or Neon-specific ORM adapter was found. `app/db.py:128-146` accepts a PostgreSQL URL and normalizes its scheme to `postgresql+psycopg` while retaining query parameters. Historical `NEON_TLS_ROOT_CAUSE_AND_FIX.md` describes a Neon pooler endpoint and `sslmode=require`; this establishes historical endpoint-level pooling, not an application transport requirement. Do not carry `require` forward as identity verification. No branch dependency was found; removal of Neon endpoint pooling makes aggregate server connection control an explicit responsibility.

## 3. Initialization, lifecycle and pooling

- `app/db.py:124-169`: module-global engine and `SessionLocal`, `expire_on_commit=False`; lazy SQLAlchemy connection creation. PostgreSQL QueuePool defaults are size 5 + overflow 5 per process, pre-ping enabled, recycle 1,800 seconds. Pool timeout is not configured (SQLAlchemy default applies); no explicit connect timeout or TLS policy is enforced in code. URL options can supply them.
- `app/main.py:51-55`: `create_app()` calls `init_db()` immediately. `app/server.py:4` invokes this at import time. `MIGRATE_ON_START` defaults true (`app/config.py:133`), causing real connections/DDL on import. With it false, engine creation alone is lazy; requests/readiness/jobs still connect.
- `app/saas/auth.py:22-27`: request dependency always closes the Session in finally. Other workers predominantly use `with SessionLocal()` contexts. Session close returns connections to the pool and rolls back pending transactions; it does not close a retained pooled socket.
- `app/main.py:126-129`: shuts down scheduler and webhook worker but does not dispose the engine. `init_db()` replaces the global engine without disposing the previous one; repeated app construction can retain pools. Request/background Session ownership and provider I/O transaction duration need targeted review under faults; contexts alone do not establish absence of leaks.
- `app/webhooks.py:39-47,122-174`: up to four default worker threads plus polling thread; `app/service.py:30` uses a process-local RLock. Scheduler and HTTP threads share the engine, but do not share individual Sessions by design.

## 4. Database environment inventory

| Name | Use / reference |
|---|---|
| `DATABASE_URL` | Primary URL; `app/config.py:74`, `migrations/env.py:14`, `scripts/seed_demo.py:37`, `render.yaml:11`; defaults SQLite if absent |
| `DB_POOL_SIZE` | `app/db.py:144`, `.env.example:115`; default 5 |
| `DB_MAX_OVERFLOW` | `app/db.py:145`, `.env.example:116`; default 5 |
| `MIGRATE_ON_START` | `app/config.py:133`; true default; must be false for restricted production runtime |
| `DIDM_LOAD_DOTENV` | `app/config.py:14-25`; repository .env loaded unless false; real process values win |
| `TEST_POSTGRES_URL` | `tests/conftest.py:19-34`; test harness creates databases; forbidden for this audit/target |

`.env` contains DATABASE_URL, DB_POOL_SIZE, DB_MAX_OVERFLOW, MIGRATE_ON_START names. `.env.demo` is SQLite. No separate application POSTGRES_URL, NEON_DATABASE_URL, PGHOST, PGUSER, PGPASSWORD, PGDATABASE or SSL variable read was found. Libpq can consume its own PG* environment defaults externally; review deployed variable **names** for unexpected overrides without exporting secrets. `WEBHOOK_PROCESSING`, `WEBHOOK_WORKERS`, `WEBHOOK_MAX_ATTEMPTS`, `AUTO_DIAL_MINUTES`, `DRY_RUN`, training/provider/retention switches affect DB workload and side effects, but are not connection credentials. There is no existing environment switch wired to `start_scheduler` and no complete write-maintenance gate.

## 5. Runtime, middleware and builds

`vercel.json` declares frontend service rooted at `frontend` and backend `app.server:app`, routing `/api`, `/webhooks`, `/admin`, `/healthz`, `/readyz` to Python. `frontend/next.config.js:1-31` uses production `output: 'export'`, with development-only API proxy. `frontend/src/lib/api.ts:9-10` calls same-origin `/api/v1`. No frontend route handlers, Edge database code, runtime declarations or Next middleware were found. `app/saas/api.py:635-643` is Python response-security middleware and does not directly query DB; auth dependencies do.

Do not rewrite the Python backend in Node to satisfy a generic TCP-runtime recommendation. Keep DB access in Python, which supports TCP. Any future JavaScript DB access would need Node runtime and a separate driver review; Edge is unnecessary here. Vercel deployed service settings, region, Fluid Compute, concurrency, build hooks and scheduled invocations remain unknown. `Dockerfile` uses Node 22 only for the frontend build, then Python 3.12 with one uvicorn worker. `render.yaml` is an alternative Render blueprint that provisions another DB if applied: do not apply it in this migration.

No explicit DB use in `npm run build` or frontend source was found. Docker frontend build does not import the Python app. A Vercel build/discovery hook that imports `app.server` can connect and migrate through `create_app()`; inspect actual build logs and disable startup migration before any preview. A build was not run because backend discovery might violate audit restrictions.

## 6. Database-access map

| Exact files / code references | Responsibility and migration concern |
|---|---|
| `app/main.py:173-189,211,231,289,341,367` | Readiness, admin endpoints, webhook routing and DB-backed campaign operations |
| `app/saas/auth.py:22-27,38-42,102`; `app/saas/api.py:162-601` | Auth sessions, CSRF/access checks, users, organizations, invitations, audit and password-reset writes; login is a write |
| `app/saas/agents.py:624-1616`, especially `1068-1143` | Agent drafts/publish, assignments, validation; conditional updates and explicit transactions |
| `app/saas/knowledge_api.py:131-340`; `app/saas/models.py:722-1113` | Knowledge revisions, jobs, snapshots, immutable artifacts; preserve IDs and encrypted credentials |
| `app/saas/training_api.py:151-339`; `app/saas/training.py:207-217,403-839` | Training reservations, result webhooks, sweeps, capacity advisory lock |
| `app/saas/intelligence_api.py:263-769`; `app/saas/intelligence.py:542-612` | Evaluation/transcript/recording jobs and conditional claims |
| `app/saas/analytics.py`; `app/saas/readiness.py:79-113` | ORM reporting and DB/schema/queue health queries |
| `app/service.py:30,74-172,246-506`; `app/excel_leads.py:178-321` | Dialing, sheets, messages, queue imports, flags and claims; external side effects require fencing |
| `app/webhooks.py:52-118,122-174` | Durable intake, conditional claim, retry/backoff and thread pool |
| `app/saas/campaign_api.py:50-187`; `app/saas/campaign_sync.py:23-59` | Campaign controls and provider result synchronization |
| `app/saas/outbound_api.py:53-93`; `app/saas/outbound.py:44-141` | FastAPI BackgroundTasks and outbound history polling |
| `app/saas/recordings.py:175-306`; `app/saas/retention.py:93-151` | Recording metadata, retention and external store operations |
| `app/saas/cli.py:24-45`; `scripts/seed_demo.py:37-41` | Administrative writer/initialization; seeder refuses non-SQLite |
| `app/db.py`; `app/saas/models.py`; `app/migrate.py`; `migrations/env.py` | Engine, declarative schema, migration and schema status |

`app/main.py:99-123` starts stuck-call checks (5 min), outbound history (60 s), campaign sync (60 s), queue fill (30 s), daily reporting, training sweeps/jobs (1 min), retention (03:30), storage verification (04:15), optional auto-dial, and webhook retries. APScheduler max_instances is process-local. No repository Vercel cron configuration or CI workflow was found. Serverless suspension prevents assuming continuous polling; multiple instances can start duplicate schedulers.

## 7. Schema, transactions and concurrency

Fifteen linear Alembic revisions exist under `migrations/versions/0001_baseline.py` through `0015_outbound_history.py`; expected code head is `0015_outbound_history`. Baseline supports legacy tables. `migrations/env.py:8-39` registers SaaS models and compares types; `app/migrate.py:23-30` migrates inside one engine transaction using transaction advisory lock 7340212. This prevents simultaneous migrations on one DB, not migrations against the wrong DB. Live source/target revisions, actual DDL and extensions are unknown.

Models use standard SQLAlchemy JSON, strings, dates, foreign keys, unique/check constraints and partial indexes (`app/saas/models.py:122-123`), without a Neon-only type. Preserve all objects and sequence states; do not recreate schema from models alone.

Explicit commits/rollbacks occur throughout services. Training capacity uses PostgreSQL transaction advisory lock 7340211 (`app/saas/training.py:207-217`). Agent publishing conditionally updates drafts in one transaction (`app/saas/agents.py:1068-1143`). Webhook claims use a conditional UPDATE (`app/webhooks.py:68-78`); evaluation claims likewise (`app/saas/intelligence.py:558-566`). These coordinate only clients using the same database. Source and target have independent locks/claim rows after restoration, so two active deployments can both execute external effects. WhatsApp unique claims (`app/db.py:106-114`) do not fence two databases or guarantee exactly-once external delivery across a crash.

No explicit prepare_threshold/prepare override, pipeline API or shared-session parallel query API was found. Psycopg auto-preparation defaults apply; local default threshold is 5. Independent Sessions support concurrent work; queries on one connection are not parallel execution. Direct PostgreSQL supports prepared statements; a proposed transaction proxy must be tested separately. Current retry loops target webhook/job/provider failures rather than a bounded global DB-auth circuit breaker. `/readyz` can itself cause repeated failed connection attempts.

## 8. Ranked findings and acceptance

| Severity | Risk | Proposed resolution / acceptance |
|---|---|---|
| Critical | TLS identity not enforced by app; target not tested | verify-full with IP SAN and trusted CA; positive and wrong-identity/untrusted-CA negative tests in actual deployment |
| Critical | 10 connections/process exceeds shared 15 at two processes | Central admission bound or proven total process cap; see pooling plan |
| Critical | Two DBs active creates duplicate automations/lost divergence | Full write/worker fence and one authoritative DB through cutover/rollback |
| High | Import-time migration with restricted role | MIGRATE_ON_START=false; no DDL/import network work in build path |
| High | Stale target snapshot | Final frozen consistent dump/restore, full verification before writes |
| High | In-process locks/schedulers on serverless | Explicit single job owner and durable bounded trigger execution |
| High | Auth retries can invoke Fail2Ban | Fail closed, suppress probes/jobs on auth/TLS failure, bounded jittered transient retries |
| High | Rollback after new writes loses data if URL-only | Freeze and reverse-sync all target-era writes before switching |
| Medium | Driver version drift, no engine disposal/timeouts | Pin validated resolution; lifecycle and bounded timeouts |
| Unverified | Public server hardening and operations | Evidence for every target requirement in cutover checklist; DIDM-only scope |

See companion driver compatibility, pooling, implementation, cutover and rollback reports for concrete design and release gates.
