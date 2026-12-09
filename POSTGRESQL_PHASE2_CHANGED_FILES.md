# Phase 2 changed files

Scope: repository implementation and local tests only, dated 2026-12-03 (Asia/Kolkata). No production connection, deployment, environment update, server database creation, restore, ownership SQL execution, paid service or unrelated infrastructure change occurred. Actual PostgreSQL and deployment verification remain pending. Test evidence is centralized in `POSTGRESQL_PHASE2_TEST_REPORT.md`; unresolved items are release gates, not successful runtime results.

## Baseline preservation

Initial working tree already modified `app/saas/agents.py`, `app/saas/training.py`, `frontend/src/app/(app)/settings/page.tsx`, `tests/test_training.py`. Initial binary diff was captured locally in `/tmp/didm-phase2-original.patch`. Existing agents/frontend/settings/test changes remain; the training file additionally received a narrowly scoped transaction-release insertion. Six Phase 1 reports remain as the implementation baseline. No commit, push, generated migration revision, frontend change or production configuration update was made in Phase 2.

## Application and tooling changes

| File | Actual change / evidence | Verification |
|---|---|---|
| `app/db_runtime.py` (new) | Environment/TLS/URL policy; pool config; circuit; maintenance; bounded safe_read | Configuration, encoding, override, failure and retry tests |
| `app/db.py` | Lazy engines, 2/0 default pool, timeouts, SQL/commit guards, shared circuit hooks, serialized init/reuse/disposal | Mock PostgreSQL hooks; temporary SQLite lifecycle tests |
| `app/config.py` | Explicit runtime/roles/maintenance; production dotenv disabled; URL hidden from repr | Import/config/preview tests |
| `app/main.py` | Deferred hosted initialization, no production auto-DDL, exception handlers, all-route gate, explicit guarded schedules, coordination wiring | Regression and new HTTP/lifespan tests |
| `app/server.py` | create_app(defer_database=True) | Subprocess import with engine/connect traps |
| `app/worker_runtime.py` (new) | Session worker owner, transaction campaign fence, execution-time guards | Mock ownership/loss/duplicate/reentrancy tests; real PG pending |
| `app/worker.py` (new) | Explicit signal-driven worker process without HTTP listener | Compile/import review; owned-host signal/runtime test pending |
| `app/webhooks.py` | Drain workers before shutdown; stop continuous polling on maintenance/permanent auth/TLS failure | Existing webhook regression plus durable-intake/claim tests; real shutdown timing pending |
| `app/integrations.py` | Maintenance guard before provider request helper and SMTP | Existing mocked integration regressions; no actual delivery |
| `app/saas/training.py` | Release read transaction before phone-provider request, after durable preparing claim | Existing training regression; preserves user edits |
| `app/saas/outbound.py` | Release read transaction before page and transcript provider calls | Outbound regression |
| `app/saas/cli.py` | CLI maintenance check and no automatic production migration | Shared guard tests; no real CLI write |
| `app/saas/readiness.py` | Fail without probing if maintenance/preview/circuit open; handle absent engine | Readiness/schema/circuit tests |
| `app/security.py` | PostgreSQL URL and libpq password log redaction | Redaction tests; existing security regressions |
| `app/migrate.py` | Explicit production operator approval/login/SET ROLE; disposal; migration lock retained | Gate tests and existing temporary SQLite command test |
| `migrations/env.py` | Same explicit operator gate, owner role and advisory lock for online Alembic CLI; dispose | Existing migration/schema regression; PG branch pending |
| `requirements.txt` | Pin psycopg[binary]==3.3.6 | Installed metadata 3.3.6; no dependency installation |
| `Dockerfile` | Production/web mode, no dotenv or startup migrations; corrected worker comments | Static diff review; Docker image build not run |
| `.env.example` | 2/0 pool defaults and documented new controls | Diff/config tests; real .env untouched |
| `scripts/postgresql_verify.py` (new) | Read-only identity-checked manifest collector and offline comparison | HMAC/compare tests; PostgreSQL collection pending |
| `tests/no_network.py` (new) | Opt-in pytest plugin denies actual IPv4/IPv6 socket connects | Used for post-change regression runs |
| `tests/test_postgresql_runtime.py` (new) | Offline/mocked/SQLite safety tests | See test report for final results |

New deliverables: this file, `POSTGRESQL_PHASE2_IMPLEMENTATION_REPORT.md`, `POSTGRESQL_PHASE2_TEST_REPORT.md`, `POSTGRESQL_RUNTIME_ARCHITECTURE_DECISION.md`, `POSTGRESQL_ROLE_HARDENING_PLAN.md`, `POSTGRESQL_ROLE_HARDENING.sql`, `POSTGRESQL_WORKER_OWNERSHIP_REPORT.md`, `POSTGRESQL_MAINTENANCE_GATE_REPORT.md`, `POSTGRESQL_PHASE2_ENVIRONMENT_MATRIX.md`, `POSTGRESQL_PHASE3_RUNTIME_VERIFICATION_PLAN.md`.

## Limits and acceptance

File-level local tests do not certify SQL syntax/permissions, IP TLS or PostgreSQL advisory lock behavior. Accept only if git diff --check passes, Phase 1 reports and existing user edits are preserved, no migration revision changes exist, local suite passes and the external verification gates remain explicit. No runtime claim is made for the unexecuted SQL or collector PostgreSQL path.
