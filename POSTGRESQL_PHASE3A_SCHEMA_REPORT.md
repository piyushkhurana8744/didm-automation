> Status update — 2026-12-03: Operator direct Psycopg connectivity PASSED (PG18.7, verified TLS, required channel binding/SCRAM, read-only). Full standalone verification, schema/ownership inspection and deployed runtime verification remain PENDING. Phase 3B remains BLOCKED pending catalog evidence and explicit approval. The historical text below describes earlier evidence; statements that no endpoint or actual connectivity evidence exists are superseded. Use [runtime closure report](POSTGRESQL_PHASE3A_RUNTIME_CLOSURE_REPORT.md) for current findings and the ten-second explicit-CA command. No procedure below was executed.

# Phase 3A schema and manifest verification

Date: 2026-12-03 (Asia/Kolkata). **No live database connection was attempted.** The operator has not supplied a confirmed endpoint and secure credentials in this session; no DIDM_VERIFY_HOST/DIDM_VERIFY_PASSWORD variables were present. Repository .env and historical endpoints were not used as credential sources. No Neon access, migrations, SQL ownership execution, provider work, worker startup, deployment or infrastructure mutation occurred.

## Schema scope and result

Expected repository Alembic head remains `0015_outbound_history`. Existing migration files and app models were preserved. **Actual target revision, tables, columns, constraints, types, extensions, sequences, routines, views and RLS are BLOCKED** pending secure target access. Repository expectations are not actual schema evidence. No DDL, migration, row count or content scan was run.

`scripts/postgresql_runtime_verify.py:CATALOGS` prepares limited read-only queries for database/schema/table ownership and effective privileges; table/view/foreign-table metadata; columns/types/identity/default-presence flags; constraint names/kinds/validation/deferrability/column numbers; extension versions; sequence names/privileges/dependencies; routine identities/security-definer flags/EXECUTE; triggers; custom types; RLS policy metadata; default ACLs and role dependencies. It does not emit default expressions, function bodies, foreign-server options or customer records, which may contain secrets. It does not call application-defined routines.

Identity and READ ONLY checks precede Alembic and catalog inspection. Each catalog is limited to 2,001 fetched rows and rejects output beyond 2,000 rather than claiming a complete inventory. Statement/transaction/deadline bounds apply; no statement advances sequences. A missing or unexpected Alembic revision is a FAILED compatibility check, not an instruction to auto-migrate. Need exact definitions/ACL semantics beyond the safe projections? Obtain separately reviewed protected schema-only evidence, never dump possible secrets into this report.

## Manifest collector review and correction

| Property | Classification | Source / observation |
|---|---|---|
| Read-only REPEATABLE READ | PASS — OFFLINE ONLY | collect() execution_options; mocked assertion |
| Identity before any application row scan | PASS — OFFLINE ONLY | Exact database/user/major checked first |
| Secure keyed content representation | PASS — OFFLINE ONLY | >=32-byte HMAC key; whole-row aggregate, HMAC tenant IDs; no raw records emitted |
| Operator scan permission | PASS — OFFLINE ONLY | CLI now requires BOTH --allow-existing-readonly and --allow-full-content-scan |
| Statement/transaction duration | PASS — OFFLINE ONLY | New 5s statement, 60s transaction/deadline, 1s lock, 10s idle limits |
| Row/batch/memory settings | PASS — OFFLINE ONLY | <=100,000 rows/table, streamed batches 500, work_mem=4MB |
| Output privacy | PASS — OFFLINE ONLY | Existing exclusive 0600 creation remains; new runtime evidence output permission test passes |
| Real collector SQL compatibility | BLOCKED | No PostgreSQL catalog or collector query executed |
| Large-row/temp-disk capacity | BLOCKED | Work_mem is not a disk quota or total client-RAM bound; operator sizing still required |
| Full content scan / tenant parity / sequence parity | NOT EXECUTED | Not approved, source not frozen |

Original collector resource/approval gaps were identified by source review and corrected in `scripts/postgresql_verify.py`, preserving its read-only/keyed manifest behavior. `collect()` is an internal API: any caller must independently have full-scan approval; the CLI flags are acknowledgements, not an external authorization service. The Phase 3A catalog harness never invokes it. Its new server transaction_timeout requires the declared PG18 target; actual compatibility remains untested.

Even with a row cap, full-row ORDER BY can inspect/sort more data than the rows returned, spill to disk and encounter very large individual values. Five-second statements/transaction limits bound time; they do not prove safe production disk or client memory consumption. No privileged temp_file_limit adjustment was made. Obtain operator-approved sizing/quota/timeout evidence before a full scan; tighten budgets if needed. Aborted/incomplete collection must not be used to assert parity.

Exact tests: `env -u TEST_POSTGRES_URL DIDM_LOAD_DOTENV=false .venv/bin/python -m pytest -p tests.no_network tests/test_postgresql_phase3a.py -q` → **32 passed**. Includes approval gate, key/resource validation before connection, mock row-budget abort and read-only/timeout statements. No local Alembic tests were run. Offline harness/compile/diff commands are in the runtime report.

Acceptance: actual catalog evidence from approved target, matching intended head and reviewed complete schema/object inventory, followed by separately approved frozen-source/target content verification if needed. A restored stale clone and a writable Neon source cannot establish final source-target parity. **Phase 3B schema prerequisite is BLOCKED.**
