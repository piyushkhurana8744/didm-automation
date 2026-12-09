# Phase 2 implementation report

Scope: repository implementation and local tests only, dated 2026-12-03 (Asia/Kolkata). No production connection, deployment, environment update, server database creation, restore, ownership SQL execution, paid service or unrelated infrastructure change occurred. Actual PostgreSQL and deployment verification remain pending. Test evidence is centralized in `POSTGRESQL_PHASE2_TEST_REPORT.md`; unresolved items are release gates, not successful runtime results.

## Implemented behavior

- `app/db_runtime.py:30-53,142-226` detects DIDM_ENV and VERCEL_ENV, preserves development SQLite, rejects production SQLite/missing URLs, normalizes PostgreSQL schemes to psycopg, validates URL query allowlist, rejects duplicate options and unexpected PG* overrides, enforces verify-full/system or configured CA trust production channel_binding=require, and gssencmode=disable so libpq cannot prefer a different encryption transport. For the DIDM production database the runtime identity must be didm_automation_user at an IPv4 host:5432. Neon hostname URLs remain supported using verified TLS; a legacy Neon sslmode=require URL is securely upgraded to verify-full before connecting. No Neon SDK or Node driver was added.
- `app/config.py:14-27,57-87` ignores repository dotenv in production/preview, adds environment/role/worker/maintenance settings, and excludes the URL from Settings repr. `requirements.txt:5` pins locally installed psycopg[binary] 3.3.6; local binary libpq is 18.6. This does not establish deployed versions.
- `app/db.py:138-243` uses bounded validated QueuePool settings (2/0/5s/5s/1800s), hide_parameters, shared per-configuration process circuit breakers, connection-attempt serialization, SQL/commit maintenance guards, disposal on failed initialization/replacement/shutdown, and reuse for identical no-migration initialization. There is no psycopg_pool layer. App-wide SessionLocal still assumes one database/application runtime per process; concurrent reconfiguration with active Sessions is unsupported and requires draining.
- `Dockerfile` now explicitly sets production/web mode with dotenv and startup migration disabled; no Docker build was run. `app/server.py:4` defers all DB work. `app/main.py:51-76,130-164` makes production startup nonmigrating and import/build database-independent; local create_app callers retain legacy initialization for existing tests. `app/migrate.py:22-72` and `migrations/env.py` retain advisory migration lock 7340212 and expose explicit operator execution. Production operator commands require DIDM_MIGRATION_APPROVED=true, a separate login, and (for the DIDM target) SET LOCAL ROLE didm_automation_owner. No schema revision or production migration was created/run.
- `app/worker.py`, `app/worker_runtime.py:12-119`, `app/main.py:107-195` separate web/worker roles. Default web processes never start continuous workers. All original schedules remain. Worker startup requires enablement, owner ID, current schema and a PostgreSQL session advisory lock. Campaign start/refill/results plus outbound/campaign synchronization use a separate transaction advisory coordination lock. Existing job claims and capacity locks remain.
- `app/main.py:199-234,278-286`, `app/db_runtime.py:45-53`, `app/worker_runtime.py:67-79`, `app/webhooks.py:160-181`, `app/saas/cli.py`, `app/integrations.py` enforce fail-closed maintenance/preview and background rechecks. Maintenance blocks all business routes, including GETs, DB execution/commit and registered service methods. Health stays available; readiness fails. Failed webhook persistence cannot return accepted.
- `app/db_runtime.py:55-128`, DB hooks and HTTP exception handlers classify/sanitize connection/auth/TLS/schema/transaction/pool failures. Auth/TLS circuits do not automatically reset; transient circuits cool down five seconds. An opt-in safe_read helper permits two total independent read attempts, with 5–7 seconds of jitter before the second; it is deliberately not applied to commits or provider work. Existing business retries remain; no new ambiguous-write replay was introduced.
- `app/saas/training.py:499-506` releases the read transaction after its durable preparing claim and before phone-provider I/O. `app/saas/outbound.py` releases read transactions before page/transcript fetches. Existing preparation, provider IDs and cursor commit behavior remain. Additional slow transactions are documented below rather than blindly refactored across business atomicity boundaries.
- `scripts/postgresql_verify.py` implements explicit read-only repeatable-read manifests, keyed aggregate content/tenant hashes, counts, sequence state, schema fingerprints, extension/revision checks and offline comparison. It never outputs records, credentials or password hashes. Collection requires explicit identity inputs and an acknowledgement flag; it has not been connected to PostgreSQL.
- `POSTGRESQL_ROLE_HARDENING.sql` is a fail-closed operator review template, default ROLLBACK, not execution-ready approval. It handles only DIDM public schema, aborts for unexpected schemas/extensions/types/memberships/cross-database dependencies, and avoids REASSIGN OWNED or global privilege revocation.

## Remaining limitations and blockers

1. Fleet/process caps and owned-server capacity are unverified. Pool size alone cannot prove a 12-backend aggregate budget. Separate coordination connections now need explicit budgeting: web up to 3; active worker up to 4 at defaults. See architecture decision.
2. Session ownership requires a direct PostgreSQL backend session; do not route worker ownership through a transaction pooler. No pooler was installed. Advisory locks coordinate one database only. Source/target dual execution remains prohibited.
3. Lost-lock/provider-success ambiguity and per-schedule crash replay are not exactly-once delivery. A future durable execution-ledger/fencing proposal is documented; no new revision was authorized. Worker restart must follow drain/reconciliation.
4. Maintenance is a per-process deployment setting. It cannot instantly stop other deployments, open transactions or an already executing provider request. Fleet-wide freeze requires stop/drain and operator verification. No remote gate endpoint or distributed maintenance-store guarantee was invented.
5. `app/saas/recordings.py:174-240` can hold a transaction while downloading/uploading; `app/saas/intelligence.py:752-804` holds DB context while evaluating and meters in another Session; campaign sheet/message paths can hold transactions during external I/O. These are reviewed performance risks. Changing their durable state boundaries safely needs measured PostgreSQL contention/crash tests; not silently changed. The two-slot pool is a starting allocation, not a proven throughput solution.
6. PostgreSQL IP certificate verification, channel binding, grants, ownership SQL, real advisory exclusion, manifest SQL and deployment cookies/scaling are not runtime-tested. The SQL template cannot deny PUBLIC CONNECT on unrelated databases without changing their ACLs; that requirement is blocked on the shared infrastructure owner, not “solved” here.

## Acceptance and execution gate

Final local verification: **367 passed, 1 warning** (68 new cases; 299 existing). Local unit/mocked/SQLite tests and safe regressions pass; imports must make no DB calls, the existing edits/migration history must remain intact, and no secrets may appear in reports. The final matrix below distinguishes those checks from external evidence.

| Area | Final status |
|---|---|
| Production config/TLS option forwarding, bounded local pools, import isolation | IMPLEMENTED AND TESTED |
| Maintenance HTTP/DB/background guards and webhook failed-acceptance behavior | IMPLEMENTED AND TESTED |
| Auth/TLS suppression, safe retry boundaries, error sanitization | IMPLEMENTED AND TESTED |
| Engine lifecycle and explicit migration gates (local SQLite/mocks) | IMPLEMENTED AND TESTED |
| Actual IP TLS/SCRAM compatibility and runtime pool behavior | IMPLEMENTED BUT RUNTIME VERIFICATION PENDING |
| Worker/campaign PostgreSQL advisory ownership | IMPLEMENTED BUT RUNTIME VERIFICATION PENDING |
| Complete distributed freeze and external crash fencing | PARTIALLY IMPLEMENTED |
| Fleet deployment topology and aggregate bound | BLOCKED |
| Ownership SQL execution and unrelated-database isolation | BLOCKED |
| Manifest collection SQL on PostgreSQL | IMPLEMENTED BUT RUNTIME VERIFICATION PENDING |
| Neon SDK replacement / Node DB adapter / new ORM | NOT APPLICABLE |
| Production deployment/cutover | BLOCKED |

Decision: **READY FOR CONTROLLED POSTGRESQL RUNTIME VERIFICATION**, with the authorization and isolation gates in the Phase 3 plan. This is not production readiness or deployment approval.
