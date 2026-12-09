# Runtime architecture decision

Scope: repository implementation and local tests only, dated 2026-12-03 (Asia/Kolkata). No production connection, deployment, environment update, server database creation, restore, ownership SQL execution, paid service or unrelated infrastructure change occurred. Actual PostgreSQL and deployment verification remain pending. Test evidence is centralized in `POSTGRESQL_PHASE2_TEST_REPORT.md`; unresolved items are release gates, not successful runtime results.

## Recommendation

Recommend **C: Vercel static frontend with bounded FastAPI web backend and one dedicated automation worker on existing owned capacity**, conditional on available resources and operational approval. This matches the application's continuous scheduling more simply than trying to keep serverless background threads alive. Do not provision/deploy it now. The architecture gate remains **BLOCKED** because actual hosting evidence and spare owned-server capacity are unavailable.

`vercel.json` currently routes the static frontend and Python backend as Vercel services. `Dockerfile` assumes one persistent uvicorn worker. `app/main.py:167-195` now retains the schedules only for an explicit worker; `app/worker.py` is the dedicated process entry point. The frontend/API contracts and auth implementation are preserved. No runtime topology was changed.

## Comparison

| Dimension | A: all Vercel with proven bounds | B: Vercel + authorized pooler + reliable worker | C: Vercel static frontend + bounded owned web/worker |
|---|---|---|---|
| Process lifecycle | Request instances may scale, remain warm, overlap or suspend; hard live-process cap must be proven | Same frontend/API elasticity; proxy queues connections; worker must still be reliable | Supervisor controls exact web/worker processes and restarts |
| Background reliability | Current continuous APScheduler design unsuitable unless separately proven/persistent job owner | Dedicated worker required; proxy does not execute jobs | One dedicated worker matches continuous schedules |
| Aggregate connections | 3/web +4/active worker at default allocation; cap all warm/overlap pools | Sum proxy server budget plus all direct owner/probe/migration clients; aliases/replicas cannot multiply cap | Explicit process equation can be enforced by supervisor and rollout procedure |
| Cold starts | Burst auth/TLS attempts; process breaker cannot stop new instances | Bounded server sessions but client auth/connection storm still needs admission | Controlled starts and backoff; fewer simultaneous handshakes |
| Deployment overlap | Old pools and URLs survive until instances terminate | Include old proxy clients/direct workers and client queue occupancy | Bound web overlap; stop/drain old worker before replacement |
| Webhooks | Existing Vercel Python rewrites | Same routing; durable DB intake retained | Vercel same-origin rewrite to owned API must preserve exact paths/body/status and provider callback URLs |
| Cookies/auth | Existing same-origin cookies retained | Same | Keep browser at frontend origin via proxy; backend sets existing cookie flags/path; verify Set-Cookie forwarding |
| CSRF/CORS | Existing cookie CSRF checks retained; no new CORS origin | Same | Same-origin proxy avoids broad CORS; direct browser cross-origin access is not proposed |
| Existing env compatibility | DATABASE_URL still psycopg; explicit role/worker controls required | Proxy URL differs; verified TLS both legs; ownership connection must remain direct | Same DATABASE_URL and integration secrets on web/worker; VERCEL_ENV absent on owned backend means DIDM_ENV=production mandatory |
| Resources | Concurrency/instance policy verification needed | Extra process RAM/FDs/socket queues; worker CPU/memory; cert/monitoring | Must measure CPU/RAM/disk/network/Tesseract/provider latency without starving shared DB/LMS/CRM |
| Expenditure | Existing plan only; no paid upgrade approved | Existing capacity only if authorized; no managed paid pooler | Existing owned capacity only; no purchase/provisioning authorized |
| Complexity | Looks minimal but hard fleet bound and reliable background execution unresolved | Highest: proxy operation, TLS, dual direct/proxied budgets, worker hosting | Simpler fixed topology; supervisor/reverse proxy/TLS monitoring still required |
| Failure recovery | Stop traffic/scaleout and drain old instances before config repair | Queue/timeouts and direct-worker reconciliation plus proxy recovery | Supervisor stops/restarts after drain; ambiguous external operations require reconciliation |

## Revised explicit connection arithmetic

`app/db.py:138-196` has one ordinary SQLAlchemy pool (default capacity 2). `app/worker_runtime.py:95-115` uses a separate, lazy 1-connection SQLAlchemy pool for transaction campaign/outbound coordination. `WorkerOwner.acquire()` uses another explicit 1-connection pool for the session lock. These are separate purposes, not nested psycopg_pool layers.

- Web: at most 2 ordinary +1 campaign coordination = **3** retained backends.
- Active worker: 2 ordinary +1 campaign coordination +1 ownership = **4**.
- Planned bound: at most **two live web processes including rolling overlap** plus **one active worker**: 2×3+4=10. Two further sessions may be allocated for controlled validation/operations within the planned 12; three of the role's 15 remain reserved. Actual workload/availability must be measured before acceptance.
- Worker deployments must drain/stop the old owner first. A contender can briefly open a schema-check and lock connection before rejection; include that peak if allowed. Do not permit open-ended contenders or extra preview pools.
- DB_POOL_SIZE/overflow changes alter this equation. More web workers, old deployments or independently running CLIs invalidate it. Server max_connections=100 also covers unrelated roles; do not change those allocations.

A transaction pooler cannot preserve WorkerOwner's session advisory lock. Design B needs a verified direct owner connection, plus transaction proxy backend sessions and direct clients all summing to <=12. An initial proxy server cap of 12 is therefore **not** automatically safe with the new direct coordination budget. No proxy settings are approved here. If any proxy cannot enforce public IP certificate verification on each required TLS leg, reject it.

## Verification, blockers and acceptance

Evidence: 299-test baseline; local post-change unit/mocked/SQLite tests in the test report; source/runtime path inspection. Neither Vercel live instance caps nor owned-host resource budgets have been inspected. Required: actual process inventory, old-deployment shutdown proof, one worker supervisor, same-origin routing/cookie/CSRF smoke tests, health/alert routing, stable connection ceiling during rollout/cold start, bounded queue waits and baseline-derived latency SLOs. Preview presently fails closed for live DB/API access; nonproduction PostgreSQL testing needs a separately authorized isolated arrangement. No paid infrastructure or unrelated service modifications are part of this decision.

Status: **BLOCKED for production architecture approval; repository supports controlled verification of C.**
