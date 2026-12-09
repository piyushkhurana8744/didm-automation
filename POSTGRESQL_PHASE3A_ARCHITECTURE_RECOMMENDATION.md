> Status update — 2026-12-03: Operator direct Psycopg connectivity PASSED (PG18.7, verified TLS, required channel binding/SCRAM, read-only). Full standalone verification, schema/ownership inspection and deployed runtime verification remain PENDING. Phase 3B remains BLOCKED pending catalog evidence and explicit approval. The historical text below describes earlier evidence; statements that no endpoint or actual connectivity evidence exists are superseded. Use [runtime closure report](POSTGRESQL_PHASE3A_RUNTIME_CLOSURE_REPORT.md) for current findings and the ten-second explicit-CA command. No procedure below was executed.

# Phase 3A architecture recommendation

Date: 2026-12-03 (Asia/Kolkata). **No live database connection was attempted.** The operator has not supplied a confirmed endpoint and secure credentials in this session; no DIDM_VERIFY_HOST/DIDM_VERIFY_PASSWORD variables were present. Repository .env and historical endpoints were not used as credential sources. No Neon access, migrations, SQL ownership execution, provider work, worker startup, deployment or infrastructure mutation occurred.

## Recommendation and authorization

Continue to recommend **C: Vercel frontend with a bounded FastAPI web backend and one dedicated automation worker on existing owned capacity**, subject to verified capacity, security and operator approval. No option has been authorized or provisioned simply because it is recommended. Actual architecture closure is **BLOCKED**.

Phase 2 runtime changes were preserved; current vercel.json is deployment intent, not proof of deployed process bounds. The dedicated worker entry point exists, but was not started. Application API/auth contracts were not changed in this phase.

| Dimension | A: all Vercel with enforceable process bound | B: Vercel +approved pooler +separate worker | C: bounded owned web/worker +Vercel frontend |
|---|---|---|---|
| Connection bound | Must prove every warm/old/live web instance and worker allocation | Proxy backend cap plus all direct ownership/clients; avoid alias/replica multiplication | Supervisor can enforce web count/overlap; budget includes web3/worker4 |
| Continuous scheduling | Request suspension/termination does not establish persistent job ownership | Pooler does not run jobs; needs reliable worker elsewhere | Dedicated process fits existing continuous schedules |
| Same-origin routing | Existing same-origin services intent; actual config unverified | Same routing plus proxy DB endpoint | Existing frontend must proxy API/webhook paths to owned backend under browser origin |
| Cookies / CSRF / CORS | Preserve cookies and existing CSRF; verify deployed behavior | Same | Verify Set-Cookie, host/path/Secure/SameSite and CSRF forwarding; no permissive CORS workaround |
| Webhooks | Confirm callback routes/status/body and durable acceptance | Same | Preserve callback URL and exact raw request/status via routing; verified retry covers outages |
| Deployment overlap | Old warm pools can survive traffic switch; hard process limit required | Old clients/proxy queues/direct workers must count | Bound web rollout; stop/drain worker before replacement |
| Resource limits | Plan/runtime scaling evidence missing | Extra proxy RAM/FDs/queues plus worker and public TLS operation | Need actual CPU/RAM/FD/disk/network/provider-latency headroom on owned host |
| Recovery | Stop traffic/scale-outs on auth/TLS incidents; do not rely solely on local circuit | Proxy recovery and direct-worker reconciliation add complexity | Supervised bounded restarts/drain and provider receipt reconciliation |
| Security | Verified IP TLS, secret isolation, auth-storm controls and preview denial | Verify both TLS legs; direct session ownership cannot use transaction pooling | Harden exposed API/proxy, trusted forwarded headers, TLS, secrets, least privilege and monitoring |
| Cost / complexity | Existing plan only; no upgrade assumed | Highest complexity; no paid/installed pooler approved | Likely simplest reliable fit if spare owned capacity exists; no purchase assumed |

## Unresolved evidence and acceptance

No Vercel environment changes/deployments, owned-host inspection, new container, shared-service adjustment, routing test or live DB verification occurred. Need actual: project/runtime/regions; existing process supervisors and hard bounds; owned-host resource budget; backend exposure/TLS and proxy design; same-origin login/CSRF/tenant isolation; webhook persistence/redelivery; one continuous owner; connection and rollback/restart monitoring. Requests-per-instance limits alone do not prove a fleet socket ceiling.

Existing exact schedules and known lost-lock/external-success ambiguity are documented in POSTGRESQL_WORKER_OWNERSHIP_REPORT.md. They are not solved by choosing a hosting label. Do not claim exactly-once calls/messages or run source and target jobs concurrently. The separately proposed durable ledger still requires explicit schema approval if that guarantee is required.

Classification: comparison and 3/4 connection arithmetic **PASS — OFFLINE ONLY**; actual capacity/routing/ownership/load evidence **BLOCKED**; deployment/provisioning **NOT EXECUTED**. Tests executed: standalone 32 offline/mocked checks and repository preservation checks, not architecture runtime tests. Acceptance is an operator-approved bounded design that satisfies <=12 planned application backends/role15 and preserves auth/webhooks/schedules without paid or unrelated infrastructure changes.
