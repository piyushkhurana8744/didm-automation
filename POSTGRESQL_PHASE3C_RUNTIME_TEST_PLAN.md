# Phase 3C runtime tests and connection budget

Prepared; no live probes, workers or provider requests executed. Existing code inspected narrowly: app/db.py, worker_runtime.py, worker.py, main.py, service.py and claim/dispatch paths in training.py/intelligence.py.

## Budget and process behavior

| Allocation | Maximum runtime backends |
|---|---:|
| Each web process: ordinary pool2/overflow0 + campaign coordination1 | 3 |
| Each active worker: ordinary2 + coordination1 + continuous owner1 | 4 |
| Two web processes + one worker | 10 |
| Planned reserve inside application ceiling12 | 2 |
| Additional reserve to runtime role limit15 | 3 |

These are pool ceilings, not a measured process/fleet limit. PostgreSQL evidence confirms role15/server100 and one observed role client; not load capacity. Worker contender startup can open ordinary schema-check and ownership sessions before being rejected. AutomationFence has its own one-slot pool; ownership has a different one-slot pool. Healthz performs no DB query; readiness/schema checks consume ordinary slots rather than creating a new engine per request. Session advisory locks require direct sessions, not a transaction pooler.

A full third web process adds3 =>13, exceeding application ceiling12. A second worker may add up to4 =>14 with two web processes; old and new full topology overlap =>20. **No rolling/surge overlap is allowed.** Stop/drain replacements before starting them; count existing Vercel backend functions, shells/CLIs, probes and previous revisions. Two web processes and worker are a proposed ceiling, not authorization to launch them. Existing Dockerfile defaults to one web process.

One single-connection verification alongside steady topology =>11; one further runtime operator =>12; reserve3 is not routine spare capacity. Migrations use a separate login and add to server capacity (not runtime role15), but run under maintenance with workers/writers drained. Measure other database workloads and reserved3/max100; do not treat 97 as DIDM entitlement. OS/cgroup limits and supervisor process counts enforce topology; pools alone do not. Takeover follows physical closure of old owner and reconciliation, with one controlled replacement; no contender loop.

## Prepared real PostgreSQL probes

`tests/test_postgresql_phase3c_live.py` contains three opt-in probes: actual WorkerOwner exclusion/loss/no reconnect after own connection invalidation; independent-backend AutomationFence exclusion then recovery; pool exhaustion/recovery and checkout leak assertions. They patch only lock keys to dedicated negative probe keys, never touch production ownership keys, use two one-slot engines maximum, read-only startup and physical/session cleanup. This exercises lock semantics without business records, provider imports/startup or termination of other backends. It does not prove real process shutdown or synthetic durable job behavior.

Default offline command includes these tests as SKIPPED. For an approved maintenance-window run only, inject DIDM_VERIFY_HOST, DIDM_VERIFY_PASSWORD and DIDM_VERIFY_CA_BUNDLE through the approved secret manager (no shell password assignment/history), clear PG*/implicit SSL overrides, set DIDM_LOAD_DOTENV=false, then:

```sh
DIDM_PHASE3C_READONLY_PROBES_APPROVED=true DIDM_LOAD_DOTENV=false \
  .venv/bin/python -m pytest tests/test_postgresql_phase3c_live.py -q --tb=no
```

Do not use the Python socket-blocking plugin on approved real PG probes: psycopg's C libpq uses its own sockets. Use an isolated process/network policy allowing only the existing approved PG endpoint and denying all provider endpoints for any future application-level probes. No broad automatic connection retry; test failure stops the run. Run without xdist/parallelism, no retained sessions between cases. Probe keys must be operator-reserved first. Tests intentionally do not run app startup or workers.

## Further acceptance tests requiring separate approval

| Test | Boundary and acceptance |
|---|---|
| Graceful worker SIGTERM / lock loss mid-flight | Controlled isolated subprocess, fake providers, no scheduler pointed at production due jobs. SIGTERM stops new claims, waits bounded jobs and physically closes locks/pools. Kill only own test backend/process. No new worker until old external outcomes reconciled. Current entry-point check is not continuous external-call fencing. |
| Concurrent campaign fencing | Rollback-only lock probe exists; full dispatch requires synthetic committed rows and separate permission. Prove second backend never enters fake dispatch, including nested calls and lock loss during dispatch. |
| Durable claims / process crash | Committed uniquely tagged synthetic org/job records in existing approved DB, explicit record allowlist and deletion order. Race independent processes; one winner; crash/restart; no stale worker overwrites successor. Current completion predicate lacks lease-generation fencing. |
| Duplicate callbacks/dispatch | Fake transport counts requests; duplicate callbacks, response before commit, commit failure after fake success, restart and lease expiry. Required reconciliation state must prevent redispatch while outcome unknown. |
| External success ambiguity | Fake accepts then raises timeout; provider ID callback may arrive first/later/not at all. Reconcile durable client request ID/provider evidence. Never assume timeout means not sent. Manual unresolved quarantine must not become a retry queue. |
| Leaks and recovery under load | Bounded synthetic requests, at most two web processes/one worker, role session samples by application_name/PID; return to baseline after success/error/cancellation and pool exhaustion. Assert ceiling12 and no old process retained. |

No fixture writes are hidden in rollback-only tests. Actual code commits durable claims, so application-level concurrency tests cannot honestly be labeled rollback-only. Integer IDs/nextval advance sequences even if transactions roll back: approve exact sequences and accept gaps; never rewind concurrent production sequences. Capture synthetic IDs and clean only tagged test rows in FK order; never broad TRUNCATE or reset sequences. No new database/container is proposed. These tests remain designed/pending, not claimed passed.

## Explicit automation release gate

`service.py::_claim_whatsapp` reclaims stale sending claims after ten minutes and failures become retryable; a provider may have accepted before timeout. That can duplicate a message. `intelligence.py` commits leases but final updates check status=running without a claim generation, allowing an expired claimant to finalize a successor's running job. WorkerOwner.check runs at entry; lock loss during an external operation cannot undo the request. Training queues reconciliation on provider_unreachable, but that is not proof of exactly-once dispatch or all recovery paths.

Keep production worker disabled, WHATSAPP_ENABLED=false, AUTO_DIAL_MINUTES=0, DRY_RUN=true and real dispatch endpoints blocked during acceptance. DRY_RUN alone does not cover every training/provider route: keep maintenance/access restrictions and provider egress denied too. No live configuration was changed. Webhook callbacks may invoke follow-up/queue paths, so do not re-enable callback processing that can dispatch until gates pass. Durable ambiguity handling, stale completion fencing and process loss tests must pass before affected automation is enabled; this phase makes no exactly-once delivery claim and does not broaden an untested fix into Phase 2 code.
