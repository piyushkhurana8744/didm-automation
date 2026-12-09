# Phase 3 controlled runtime verification plan

Scope: repository implementation and local tests only, dated 2026-12-03 (Asia/Kolkata). No production connection, deployment, environment update, server database creation, restore, ownership SQL execution, paid service or unrelated infrastructure change occurred. Actual PostgreSQL and deployment verification remain pending. Test evidence is centralized in `POSTGRESQL_PHASE2_TEST_REPORT.md`; unresolved items are release gates, not successful runtime results.

## Decision and prerequisites

The repository is ready to enter **controlled PostgreSQL runtime verification**, not production deployment/cutover. Obtain explicit authorization for the exact existing database/environment, read/write scope, maintenance window and operator actions first. This phase performed no actual PostgreSQL connection. No new database or paid service is required/authorized by this plan.

Required inputs: sanitized existing target identity/IP certificate chain, actual deployment/owned-capacity evidence, migration/runtime role grants, frozen-clone status, job/provider safety controls and measured baseline SLOs. Resolve architecture C capacity and process budget before enabling live work. If no isolated approved PostgreSQL environment exists, limit initial checks to authorized read-only target checks; do not run the pytest database-creating fixture or restore over the existing target.

## Verification order and acceptance

| Gate | Exact code/configuration evidence to exercise | Required result |
|---|---|---|
| Artifact/runtime | requirements.txt, app/db_runtime.py, actual Python/psycopg/libpq/OpenSSL/CA paths | Record deployed versions; local 3.3.6/libpq18.6 evidence is insufficient |
| Import/build | app/server.py:4 and deferred create_app | No DB socket/DDL during actual build/discovery |
| Identity/TLS | connection_policy, SQLAlchemy connect args | Correct didm database/user/IP:5432, verify-full trust and exact IP SAN; wrong-IP/untrusted-CA/expired fixture fails; no bypass |
| SCRAM/channel binding | actual deployed psycopg/libpq and server hostssl rules | Successful required channel binding, non-TLS rejected by operator check; no repeated invalid-password production attempts |
| Least privilege | ownership plan/template and explicit operator migration gate | Restricted runtime required DML/sequence access; no owner/DDL/role/db access; no unrelated-database access; template not executed without separate approval |
| Schema | schema_status and migration catalogs | Expected head 0015_outbound_history; normalized objects match intended source/target; no automatic migration |
| Manifests | scripts/postgresql_verify.py | Identity-checked read-only snapshot, exact counts/HMACs/tenants/sequences/extensions/constraints; source frozen when parity asserted |
| Ordinary pool | app/db.py | 2 retained /0 overflow, bounded 5s wait/connect, recycle; no leak after reuse/shutdown/errors |
| Fleet allocation | architecture equation | Total planned application backends<=12, role total<=15, no impact on shared max100 capacity; include 1-slot campaign and worker-owner pools |
| Worker | app/worker.py and WorkerOwner | Two real contenders cannot both own lock; lock-loss stops execution without silent reacquire; direct backend session; shutdown drains before owner release |
| Claims/fence | webhook/evaluation conditional updates, training capacity, AutomationFence | Independent PG clients demonstrate exclusion; provider operation IDs preserved; lock-loss ambiguous dispatch goes to reconciliation |
| Maintenance | HTTP, commit, background, CLI, scheduler, provider guards | Every fleet writer stopped/drained; GET/POST/login/admin/import/webhook blocked; no false accepted callback; health live/readiness fails |
| Failures | shared Circuit and exception handlers | One local auth/TLS attempt per configuration then open; stop traffic/cold starts fleet-wide; transient reads bounded; no ambiguous commit replay |
| Auth/routing | Vercel proxy to owned API, existing cookies/CSRF | Same-origin cookies and Set-Cookie preserved, secure flags, tenant access correct, no broad CORS exception; exact webhook paths/bodies/status retained |
| Business smoke | existing API contracts and mocked/synthetic fixtures | Auth, agent publish, knowledge, training, recording metadata, outbound/campaign, usage and job flows verified without accidental live external effects |
| Operations | server/operator evidence | Backups daily/compressed, strict maximum seven days, restore validation, cert renewal/reload, Fail2Ban/rate limits, health/alerts verified |

## Manifest procedure (not run here)

Use an approved read-only operator connection from a controlled verification process; the collector sets a read-only REPEATABLE READ transaction, UTC/date/interval/bytea formatting and stable search_path. Provide DATABASE_URL securely, DIDM_LOAD_DOTENV=false, and a secret shared DIDM_VERIFY_HMAC_KEY of >=32 characters to both collections. Never pass a password literal in command arguments/history.

```text
python -m scripts.postgresql_verify collect --allow-existing-readonly --expected-database didm_automation_db --expected-user didm_automation_user --expected-major 18 --output target-manifest.json
python -m scripts.postgresql_verify compare source-manifest.json target-manifest.json
```

Source identity arguments must use its actually verified database/role/version. Collector output is exclusively created with mode 0600; it includes aggregate keyed hashes and pseudonymous tenant keys, not raw rows, passwords or ciphertext. Use identical HMAC key and formatting/version assumptions. Keyed whole-row hashing covers encrypted columns without publishing guessable password hashes. Decryption-key usability must be checked separately by an authorized operator/application test returning only success/failure, never plaintext. Hash equality proves byte/content representation parity, not that a secret can decrypt correctly.

Compare all section differences; missing keys fail comparison. Review intentional differences such as extension versions/ownership/RLS roles separately, not by deleting unknown mismatches. Schema fingerprints include columns/defaults, constraints, indexes, views, functions/procedures, triggers and RLS; they do not replace an operator pg_dump schema-only comparison for custom types, extension-owned objects, sequence ownership, grants/default ACLs and collation/version semantics. Capture those separately under the Phase 1 checklist. Sequence values are non-MVCC: freeze all nextval writers before comparing. Row streaming avoids collecting customer records in output, but full canonical-row sorting can use significant DB temp space/CPU; bound workload and use an operator-approved timeout, no production peak scan. PostgreSQL collector SQL has not been runtime-tested here.

## Isolation and failure recovery

Disable real phone, messaging, SMTP, paid evaluator and destructive storage calls independently; DRY_RUN alone is inadequate. Preview currently rejects PostgreSQL/live API traffic; use an approved existing isolated integration resource or a deliberately fenced target window for later PostgreSQL tests. Existing SQLite tests do not grant permission to run production mutations. Preserve signing/encryption keys securely for compatibility checks without copying them to preview.

Run read-only connectivity/TLS/schema checks first, then authorized rollback-only writes and committed synthetic fixtures only where safe. Keep jobs off until real lock/fence tests pass. On auth/TLS failure, halt attempts, deployment traffic and new cold starts; do not disable Fail2Ban. On an ambiguous provider operation, keep it stopped for receipt reconciliation. No production env change, ownership SQL execution, restore, cutover or additional schema revision is included in verification authorization by default.

Tests already executed and their limits are in POSTGRESQL_PHASE2_TEST_REPORT.md. Release remains **BLOCKED** until actual runtime evidence, architecture/fleet budget, role isolation, data freshness and crash-recovery/cutover gates are satisfied.
