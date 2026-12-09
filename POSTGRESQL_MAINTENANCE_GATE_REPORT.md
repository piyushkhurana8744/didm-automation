# Maintenance gate implementation

Scope: repository implementation and local tests only, dated 2026-12-03 (Asia/Kolkata). No production connection, deployment, environment update, server database creation, restore, ownership SQL execution, paid service or unrelated infrastructure change occurred. Actual PostgreSQL and deployment verification remain pending. Test evidence is centralized in `POSTGRESQL_PHASE2_TEST_REPORT.md`; unresolved items are release gates, not successful runtime results.

## Controls and evidence

DIDM_MAINTENANCE=true fails closed. `app/db_runtime.py:45-53` also supports the in-memory Settings.maintenance value for tests/application-owned control. There is deliberately no unauthenticated HTTP toggle. Disabling worker execution is independent: DIDM_WORKER_ENABLED=false prevents continuous scheduler ownership on restart; web role never starts it.

| Surface | Actual enforcement |
|---|---|
| Public API, login/session writes, imports and admin routes | `app/main.py:222-234` rejects **all** business paths regardless of HTTP method; only health/readiness bypass middleware |
| GET routes with hidden provider/DB mutations | Same all-business-route gate; not an unsafe-method-only list |
| Webhook intake | Gate before parsing/persistence; returns 503 rather than accepted; no in-memory acknowledgement buffer |
| SQL and commit already inside a request | `app/db.py:155-178` checks maintenance before cursor execution and commit, including cached connections |
| Queued BackgroundTasks | Guarded outbound run and training launch recheck when executed; SQL/commit guards also apply |
| Scheduled/provider sync/automation methods | `protect_methods()` wrappers in `app/main.py:119-127,143-155`, plus campaign fence and owner checks |
| CLI writers | `app/saas/cli.py` checks gate before initialization/writes; direct SQL checks protect initialized runtime; SQLite-only seeder remains SQLite-only |
| SMTP/provider request helper | `app/integrations.py` checks gate before transport; no new retry is added |
| Continuous webhook polling | `app/webhooks.py` stops on maintenance or permanent auth/TLS failure |
| Health/readiness | `/healthz` stays live without DB; `/readyz` returns 503 disabled without connecting in maintenance/preview |
| Preview | VERCEL_ENV=preview overrides DIDM_ENV; live PostgreSQL URLs are rejected; lifespan starts no DB/jobs; business traffic fails closed |

Explicit operator migration/verification tools use `operator=True` intentionally and are not maintenance-controlled application writers. Production migrations additionally require approval and a separate login. Operators must not invoke them during a freeze except within the approved synchronization/verification procedure. No such command was executed against PostgreSQL here.

## Operational freeze protocol

1. Inventory all live deployment/process writers including old Vercel instances, workers, CLI sessions and on-demand background tasks. Stage the maintenance-enabled artifact/configuration under later deployment authorization.
2. Stop new business traffic and worker triggers; set gate consistently across every live runtime, or stop those runtimes. Environment changes do not update an already running process. Pause CLI writers separately.
3. Drain HTTP requests, BackgroundTasks, scheduled jobs, webhook handlers and external operations. Existing provider requests cannot be recalled by toggling a Boolean. Check provider receipts and database activity; reconcile ambiguous outcomes.
4. Keep webhook responses non-success until verified provider redelivery/buffering is available. If provider retry cannot span the window, postpone the freeze. No new durable external queue was provisioned.
5. Have the DB/operator verify no application writes/transactions remain and enforce the scoped source write fence. This repository's local gate is defense in depth, not fleet-wide database access control. Then final consistent synchronization may proceed under separate authorization.
6. Reopen one authoritative target only, then callbacks and one worker, with connection monitoring. Never run source and target automation simultaneously.

## Tests and limitations

Tests cover business GET/login/admin/webhook 503s, liveness/readiness behavior, direct SQL, a commit after flush, background execution-time recheck, guarded campaign/outbound methods, preview isolation, actual SQLite webhook persistence, duplicate claims and failure-to-persist returning no acceptance. Existing regression suite remains passing as recorded in the test report.

Not implemented as a global freeze service: remote maintenance propagation, process termination, rollback of already committed writes, cancellation of outbound provider requests or an independent durable callback buffer. Custom external scripts bypassing this application are outside its guard. A real freeze is **PARTIALLY IMPLEMENTED** until the operational stop/drain/database fence is verified. Acceptance requires every writer inventoried and drained, no acknowledged callback lost, no SQL commit after gating in tested paths, and one authoritative database before reopening.
