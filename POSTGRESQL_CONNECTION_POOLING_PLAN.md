# PostgreSQL connection pooling plan

Date: 2026-12-03. Proposed only; no pooling configuration was changed.

## Constraint and present risk

Application role `didm_automation_user` has a shared limit of 15; server max_connections is 100 across all applications. PostgreSQL role limit is a safety backstop that rejects excess sessions, not a queue. `app/db.py:144-145` currently permits 5 retained + 5 overflow per Python process. Two processes can attempt 20; old/new deployments, previews, workers and administrative clients add to this. QueuePool pre-ping and recycle do not bound the fleet. NullPool or a per-instance pool of one also does not impose a fleet-wide bound.

For direct connections require:

```text
sum over all live processes [pool_size + max_overflow]
 + other connections under didm_automation_user <= 15
```

Count warm idle sockets, deployment overlap and every project/environment using the role. Other database roles also consume the server's 100; retain operator, backup, monitoring and other-application headroom without changing LMS/CRM allocations.

## Preferred architecture decision

First establish actual backend hosting, process counts and Vercel scaling controls. Do not assume a plan's request concurrency setting is a hard cap on live processes retaining pools. Vercel's [pooling guidance](https://vercel.com/kb/guide/connection-pooling-with-functions) explains module-scoped pools and concurrent execution, but its Node attachDatabasePool integration is not automatically applicable to this Python service.

Two acceptable designs, selected before implementation:

| Design | Bounded strategy | Release condition |
|---|---|---|
| Direct TCP | Keep SQLAlchemy QueuePool with an enforceable fleet process cap, including rollout overlap | Operator demonstrates a hard live-process bound and reliable single job owner |
| Shared existing/self-hosted proxy | A dedicated DIDM pool on already owned infrastructure queues clients and caps all DIDM backend sessions | Capacity, operational ownership, TLS on both public paths and isolation from unrelated services approved; no paid service or existing shared-service modification implied |

For genuinely elastic Vercel backend instances with no enforceable live-process cap, direct TCP is **not an accepted final design**. Evaluate an isolated self-hosted PgBouncer service on existing capacity, subject to later infrastructure authorization. Use transaction pooling and a global backend budget of 12 for this role/database with reserve pool disabled, leaving 3 direct sessions for controlled checks/operations. Ensure per-database, per-user and aggregate configuration cannot multiply the limit across aliases, pooler replicas, forced users or alternate routes. One pooler/one budget; a second independent pooler would multiply it. Keep client queues/timeouts/file descriptors bounded. Preserve the specified IP:5432 PostgreSQL endpoint; a proxy requires a separately approved endpoint/port and matching IP certificate, not silent replacement. PostgreSQL direct access remains verify-full. Public proxy client TLS must also enforce CA and IP identity; backend TLS must be verified, too. If installed pooler cannot verify IP identity on either relevant leg, reject that design. No proxy was installed or validated during this audit.

If neither design can be proven without new infrastructure or changes outside DIDM scope, implementation must pause at that architecture gate. An arbitrary small local pool is not a solution.

## Illustrative direct budget (conditional)

Use `DB_POOL_SIZE=2`, `DB_MAX_OVERFLOW=0` only after demonstrating at most six live Python processes across production HTTP, jobs and old/new deployments: 6 × 2 = 12 plus three reserved role sessions = 15. Preview/test clients must not be added to this budget; run sequentially while production is fenced, or use a separately authorized nonproduction resource. A seventh process invalidates the model. Tune concurrency and query duration using measurements; two is an initial capacity allocation, not a performance guarantee. SQLAlchemy pool_size=0 means an unbounded-size pool and must not be used as a disable-pooling trick.

Proposed `app/db.py:136-169` changes: validate nonnegative/positive bounded pool settings; explicit pool_timeout initially 5 seconds, connect_timeout 5 seconds, application_name; retain pre-ping and 1800-second recycle initially, avoid synchronized forced reconnects. Add per-session statement_timeout (initial candidate 15 seconds), lock_timeout (3 seconds), idle_in_transaction_session_timeout (30 seconds) only after checking actual long operations; controlled restore/migration sessions need separate settings. Values are proposals requiring workload validation, not current env variables.

Avoid nested checkout deadlocks. Inspect external provider calls while a transaction holds a connection in `app/service.py`, `app/saas/training.py`, `app/saas/agents.py`, `app/saas/outbound.py`, `app/saas/recordings.py`. Release DB transactions before slow network operations where semantics allow, preserving claims and durable results. Never share Sessions across threads. Ensure background tasks own their Sessions, independent of request dependencies.

## Worker ownership and lifecycle

`app/main.py:99-123` starts APScheduler and webhook polling per instance. Introduce an explicit scheduler/worker role setting and default web/preview instances to no continuous worker. Use one bounded DIDM worker on approved existing capacity, or bounded authenticated scheduled invocations with durable claims and a proven reliable trigger. Vercel lifespan support does not guarantee an always-running daemon: see [FastAPI deployment](https://vercel.com/docs/frameworks/backend/fastapi). Preserve every existing schedule and recovery function, not only optional auto-dial. Do not assume AUTO_DIAL_MINUTES=0 or DRY_RUN=true disables queue fill, emails, retention or provider lookups.

Preserve conditional job claims and add cross-instance fencing for campaign side effects currently protected only by `Automation._lock`. Prevent overlapping source/target workers independently of SQL locks. Drain active work before disposing the engine; account for short serverless termination windows rather than relying on a 10-second worker join completing. `app/main.py:126-129` needs bounded shutdown/engine disposal, and `app/db.py:157-169` must safely handle engine replacement.

## Failure behavior and Fail2Ban

Treat invalid credentials, invalid authorization specification and TLS validation failures as configuration incidents: no in-request automatic retry, circuit open, readiness fails without continuously reconnecting, workers/probes suppressed until configuration is corrected and a controlled check succeeds. Per-process breakers alone cannot protect against endless new cold starts: stop deployment traffic/scale-outs using an operational runbook and enforce central admission/rate bounds.

Transient connection loss may receive at most two total attempts for an idempotent read with full-jitter backoff (initial proposal 0.5–2 seconds), within the HTTP deadline. Do not replay an ambiguous commit or external side effect automatically. Pool exhaustion returns a bounded sanitized 503; never create overflow as a fallback. Webhook intake must not acknowledge durable acceptance when recording failed. Preserve provider redelivery and replay semantics.

Coordinate connection rate limits and Fail2Ban thresholds with actual cold-start/reconnect bursts. No static client allowlist is assumed. Avoid globally banning shared Vercel egress due to one stale credential. Never disable Fail2Ban as the solution. Rotate credentials in a controlled deployment, prevent stale previews from reconnecting, and retain sanitized auth failure counters without logging credentials.

## Acceptance and observability

Record role sessions and active/idle-in-transaction counts via authorized pg_stat_activity inspection, pool checked-out/overflow/wait timings, SQLSTATE categories, connect rate, auth failures, proxy queue depth if used, latency, 503 rate and scheduler ownership. Alert at 12 application role sessions, any unexpected overflow, repeated auth failure, rising backlog or long transaction. Validate existing other-app headroom read-only; do not adjust their configurations.

Run a bounded ramp including cold starts, expected peak concurrency, old/new rollout overlap, worker overlap, disconnect recovery and preview isolation. Pass requires <=12 planned persistent application backends, <=15 total role sessions, no normal-operation role-limit failures/auth failures, bounded waits, no monotonic retained-connection growth, no lost accepted webhooks, no duplicate external effects, and agreed latency/backlog SLOs. Establish numeric latency/backlog SLOs from production baseline before test approval. No such runtime validation has been performed.

**Decision: ADDITIONAL VERIFICATION REQUIRED**
