# Worker ownership implementation

Scope: repository implementation and local tests only, dated 2026-12-03 (Asia/Kolkata). No production connection, deployment, environment update, server database creation, restore, ownership SQL execution, paid service or unrelated infrastructure change occurred. Actual PostgreSQL and deployment verification remain pending. Test evidence is centralized in `POSTGRESQL_PHASE2_TEST_REPORT.md`; unresolved items are release gates, not successful runtime results.

## Actual ownership and schedules

`app/worker.py` provides a dedicated no-listener process. `app/main.py:130-164` starts continuous work only when DIDM_EXECUTION_ROLE=worker, DIDM_WORKER_ENABLED=true, an owner ID is present, schema matches and `WorkerOwner.acquire()` succeeds. Web is the default even in development; opting into workers is explicit. Preview starts neither DB nor workers. `start_scheduler=False` remains available to local fixtures.

`app/worker_runtime.py:12-64` holds PostgreSQL **session** advisory lock 7340213 on an explicit separate 1-connection pool. A second owner fails startup rather than blocking indefinitely. Each guarded execution checks the original backend PID/connection; loss latches the owner off and requires a controlled process restart, not silent takeover. Owner labels are operational identifiers, not distributed security tokens. Use a direct PostgreSQL connection; transaction pooling is incompatible.

All existing `app/main.py:167-195` schedules remain:

| Job | Existing schedule / behavior |
|---|---|
| Stuck-call recovery | 5 minutes |
| Outbound history | 60 seconds when configured |
| Campaign result sync | 60 seconds when configured |
| Campaign queue refill/recovery | 30 seconds, even with auto-dial off |
| Daily report | configured hour/minute/timezone |
| Training sweep | 1 minute |
| Training/evaluation/transcript/recording/reconciliation jobs | 1 minute |
| Recording retention | 03:30 configured timezone |
| Storage verification | 04:15 configured timezone |
| Auto-dial | configured positive AUTO_DIAL_MINUTES |
| Webhook retries/queued processing | existing polling/thread pool, same attempt/backoff semantics |

The scheduler has one execution thread and coalesces overlapping due jobs. This intentionally trades throughput for bounded concurrent scheduling. Long jobs can delay others; measure backlog and misfire behavior before acceptance. Webhook worker threads retain their existing configurable count, sharing the bounded ordinary pool. Inline webhooks remain inline unless existing WEBHOOK_PROCESSING=queued is configured; web role excludes continuous retry polling, not request-bound work.

## Concurrency and shutdown

Campaign mutations/results/refills in `app/main.py:108-117` use `AutomationFence` transaction advisory lock 7340214, acquired nonblocking before side effects. Outbound/campaign sync use the same coordination fence. Nested calls in one thread reuse the scope; lock contention fails closed with 503 rather than unbounded waiting. One explicit extra pool connection per process is included in the architecture budget. Existing `app/webhooks.py:68-78` and `app/saas/intelligence.py:558-566` conditional claims, and training capacity advisory transaction lock 7340211, remain unchanged.

Shutdown stops webhook polling, waits for its thread/executor and scheduled work, then releases ownership and disposes engines. This favors completing active work before allowing replacement. It is **not a bounded serverless shutdown guarantee**: slow provider calls can exceed Vercel termination windows. Run the continuous worker on a host with an appropriate supervisor grace period; never release ownership early merely to meet a short kill window. Hard-killed/uncertain operations need reconciliation before replacement. PG releases advisory ownership on actual backend close/loss, not at an application-defined safe provider boundary.

## Remaining durable correctness proposal — approval needed

Advisory locks and existing claims do not solve a provider-success/database-failure window, stale job takeover after lease expiry, or a daily-report retry after a crash. Two independent databases never share these locks. Exactly-once external delivery is **not established**.

If automatic crash-safe side-effect replay is required, propose a separately approved Alembic revision for a DIDM execution ledger: unique business operation key, job/schedule identity, owner epoch/fencing token, requested/dispatching/confirmed/ambiguous state, provider request/idempotency key and receipt, timestamps and reconciliation outcome. Atomically reserve before dispatch; conditional epoch checks reject stale DB writes; ambiguous dispatch is not redelivered until provider reconciliation. Provider idempotency is required to close the external crash window; a fencing token stored only in PostgreSQL cannot cancel an in-flight phone/message call. A report schedule key must include date/timezone and target. No migration file was added, and no migration approval is inferred.

## Tests, limits and acceptance

Mock tests cover ownership prerequisites, duplicate-owner denial, backend loss without reacquisition, transaction-fence contention and reentrant calls. SQLite verifies webhook durable persistence and duplicate conditional claims; existing hardening regressions include concurrent deliveries. These do not verify PostgreSQL lock semantics, independent workers, signal timing or external delivery. Require actual two-client PG lock exclusion, lock loss, takeover/drain, queue age/throughput, provider ambiguity reconciliation and maintained schedules before enabling production. Status: **IMPLEMENTED BUT RUNTIME VERIFICATION PENDING**, with automatic crash-safe side-effect delivery **PARTIALLY IMPLEMENTED / ledger proposal BLOCKED pending approval**.

Reference for lock lifetimes: [PostgreSQL advisory locks](https://www.postgresql.org/docs/18/explicit-locking.html#ADVISORY-LOCKS). The mock tests do not prove those server semantics.
