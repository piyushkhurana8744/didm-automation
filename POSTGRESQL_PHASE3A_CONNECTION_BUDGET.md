> Status update — 2026-12-03: Operator direct Psycopg connectivity PASSED (PG18.7, verified TLS, required channel binding/SCRAM, read-only). Full standalone verification, schema/ownership inspection and deployed runtime verification remain PENDING. Phase 3B remains BLOCKED pending catalog evidence and explicit approval. The historical text below describes earlier evidence; statements that no endpoint or actual connectivity evidence exists are superseded. Use [runtime closure report](POSTGRESQL_PHASE3A_RUNTIME_CLOSURE_REPORT.md) for current findings and the ten-second explicit-CA command. No procedure below was executed.

# Phase 3A connection budget

Date: 2026-12-03 (Asia/Kolkata). **No live database connection was attempted.** The operator has not supplied a confirmed endpoint and secure credentials in this session; no DIDM_VERIFY_HOST/DIDM_VERIFY_PASSWORD variables were present. Repository .env and historical endpoints were not used as credential sources. No Neon access, migrations, SQL ownership execution, provider work, worker startup, deployment or infrastructure mutation occurred.

## Accounted model

Phase 2 code remains unchanged: ordinary pool size2, overflow0; campaign/outbound coordination adds a separate one-slot pool per participating process; continuous worker ownership adds another one-slot pool. There is no psycopg_pool layer.

| Process | Maximum default backends | Classification |
|---|---:|---|
| One web process | 2 ordinary +1 coordination = 3 | PASS — OFFLINE ONLY |
| One active worker | 2 ordinary +1 coordination +1 owner = 4 | PASS — OFFLINE ONLY |
| At most two live web processes including rollout overlap +one active worker | 2×3+4=10 | PASS — OFFLINE ONLY (conditional arithmetic) |
| One Phase 3A harness | 1 NullPool connection, no retry or retained idle pool | PASS — OFFLINE ONLY |
| Conditional verification peak | 10+1=11 | PASS — OFFLINE ONLY (not an observed count) |
| Planned aggregate application ceiling | 12 | BLOCKED — enforcement/topology evidence missing |
| Role limit15 / server max100 | Required target settings | BLOCKED — not inspected |
| Actual connections, latency, cleanup and load behavior | Not measured | NOT EXECUTED |

The illustrative 11 leaves one session within the planned 12 and three reserved within role15. It is not proof that an existing deployment is inside budget. Old Vercel processes, warm pools, direct clients, probes, CLIs and worker contenders count. Worker replacement must drain the old worker; a contender can open schema-check/lock sessions before being rejected. Do not permit open-ended contenders or assume max request concurrency caps retained process pools.

## Runtime inspection and architecture constraints

The standalone harness inspects role connlimit, max_connections/reserved settings and counts in pg_stat_activity once, from the existing target only. This would be a point-in-time catalog observation, not a performance/load test or a fleet ceiling. No load/cold-start/rollout experiment was executed. A full role produces one failed connection attempt, not an automatic retry loop. Keep role/server limits unchanged.

A shared transaction pooler would require an independent direct ownership session, and all direct plus proxied backends must fit the same <=12 allocation. Session advisory ownership must never traverse transaction pooling. Multiple proxy aliases/replicas can multiply budgets. No proxy configuration is authorized or installed here.

Prefer an enforceably bounded owned backend/worker arrangement if existing resources are confirmed; see architecture recommendation. Vercel configuration/process evidence and server resource availability remain absent. Do not consume LMS/CRM capacity or alter shared server settings to satisfy a DIDM equation.

Tests/commands: 32 new offline/mocked tests, including single creator invocation and NullPool cleanup, plus offline version/option checks; exact commands in the runtime report. No actual role connections were measured. Acceptance requires real limits15/100, approved process inventory/overlap, monitoring of every ordinary/coordination/ownership/direct connection, <=12 planned backends with reserve preserved, measured latency/backlog SLOs and no effect on unrelated workloads. **Connection architecture closure is BLOCKED.**
