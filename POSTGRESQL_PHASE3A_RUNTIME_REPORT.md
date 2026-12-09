> Status update — 2026-12-03: Operator direct Psycopg connectivity PASSED (PG18.7, verified TLS, required channel binding/SCRAM, read-only). Full standalone verification, schema/ownership inspection and deployed runtime verification remain PENDING. Phase 3B remains BLOCKED pending catalog evidence and explicit approval. The historical text below describes earlier evidence; statements that no endpoint or actual connectivity evidence exists are superseded. Use [runtime closure report](POSTGRESQL_PHASE3A_RUNTIME_CLOSURE_REPORT.md) for current findings and the ten-second explicit-CA command. No procedure below was executed.

# Phase 3A runtime verification report

Date: 2026-12-03 (Asia/Kolkata). **No live database connection was attempted.** The operator has not supplied a confirmed endpoint and secure credentials in this session; no DIDM_VERIFY_HOST/DIDM_VERIFY_PASSWORD variables were present. Repository .env and historical endpoints were not used as credential sources. No Neon access, migrations, SQL ownership execution, provider work, worker startup, deployment or infrastructure mutation occurred.

## Result

**Phase 3B execution is BLOCKED.** The authorized fallback—standalone harness, offline checks and secure operator command—is complete. Runtime compatibility and actual catalog-based ownership approval cannot be established without the operator-confirmed target. A prepared procedure is not permission to execute it.

## Implementation and evidence

- New `scripts/postgresql_runtime_verify.py`: standalone command, default offline mode. Imports only the Phase 2 connection policy from app.db_runtime, not app.config, app.db, app.main, app.server or any worker/provider. Uses fixed database/role/port, operator-supplied IPv4/password, no DATABASE_URL fallback. Interactive password uses getpass; URL/password never printed or accepted as command-line flags.
- prepare() applies Phase 2 production connection_policy plus stricter public-IPv4-only target validation; it rejects PG*/implicit OpenSSL overrides and conflicting CA settings. TLS verify-full, required channel binding, SCRAM-only authentication, disabled GSS encryption and five-second connection timeout are forwarded to the installed driver. No authentication retry, pre-ping or fallback endpoint exists.
- verify() uses SQLAlchemy NullPool, one creator invocation, psycopg read_only=True and REPEATABLE_READ before SQLAlchemy dialect initialization. Fixed startup options enforce read-only transactions, pg_catalog search_path, statement_timeout=5000ms, transaction_timeout=60000ms, lock_timeout=1000ms, idle-in-transaction timeout=10000ms and work_mem=4MB. It opens one explicit transaction and closes/disposes the connection even when inspection fails. Rollback/transaction completion and session settings are not application data mutations.
- inspect_connection() checks actual DB/role/major18/read-only/isolation before application metadata access. It then reads its own TLS view, Alembic metadata and bounded catalog projections. Each catalog output is capped at 2,000 rows; overflow fails instead of yielding a truncated success. A local deadline and server transaction timeout bound duration. No user-defined routine, table-content query, nextval/setval, provider or unrelated-database connection is invoked.
- New `tests/test_postgresql_phase3a.py`: **32 passed in 0.35 seconds**, with actual sockets blocked. Tests are offline/mocked; simulated fixture statuses are not actual PostgreSQL evidence. One intermediate mock-fixture failure (missing TLS result field after adding trust evidence) was corrected; the final run has zero failures.
- `scripts/postgresql_verify.py`: narrowly hardened collector CLI to require separate --allow-full-content-scan acknowledgement. Added five-second statements, one-second lock timeout, 60-second transaction/deadline, 10-second idle timeout, 4MB work_mem, batches of 500 and maximum 100,000 rows/table. Oversized/incomplete scans fail without a parity manifest. HMAC minimum 32 bytes and bounds checked before connecting. No collection was run.

Phase 1/2 report, application, migration and existing test hashes were checked against the start-of-turn snapshot and remain unchanged. The manifest-tool additions are the sole intentional modification to existing Phase 2 code. Three new/updated tooling/test files and these seven reports constitute Phase 3A. No previous migration revision was changed. The Phase 2 367-test result is historical; that full suite was not rerun because it includes local Alembic execution prohibited in this phase.

## Exact verification commands executed

```sh
git status --short
rg --files -g AGENTS.md
git diff --check
DIDM_LOAD_DOTENV=false .venv/bin/python -m scripts.postgresql_runtime_verify --output /tmp/didm-phase3a-offline.json
DIDM_LOAD_DOTENV=false .venv/bin/python -m scripts.postgresql_runtime_verify --output /tmp/didm-phase3a-offline-final.json
DIDM_LOAD_DOTENV=false .venv/bin/python -m scripts.postgresql_runtime_verify --output /tmp/didm-phase3a-offline-checked.json
env -u TEST_POSTGRES_URL DIDM_LOAD_DOTENV=false .venv/bin/python -m pytest -p tests.no_network tests/test_postgresql_phase3a.py -q
DIDM_LOAD_DOTENV=false .venv/bin/python -m compileall -q scripts/postgresql_runtime_verify.py scripts/postgresql_verify.py tests/test_postgresql_phase3a.py
```

The pytest command was repeated as the harness/resource checks developed; final result: `32 passed in 0.35s`. compileall and git diff --check passed. Source/report reads and local Python metadata/hash inspections were also executed; they opened no database. A variable-name-only environment check returned **no matching verification/DB credential variables**. No runtime --execute command was run by the agent.

Offline output (sanitized): Python 3.13.5; SQLAlchemy 2.1.4; psycopg 3.3.6; binary libpq 180006 (18.6); Python OpenSSL 3.0.16. Python default CA file available=true, CA directory available=false. These are local process facts, not deployed runtime or bundled libpq CA validation. The offline evidence file says runtime=`NOT EXECUTED`, content_scan=`NOT EXECUTED`; it is mode 0600.

## Secure operator command — not executed here

From the repository root on the operator-approved verification host:

```sh
env -u DATABASE_URL -u TEST_POSTGRES_URL DIDM_LOAD_DOTENV=false \
  .venv/bin/python -m scripts.postgresql_runtime_verify \
  --execute --confirm-target --interactive \
  --output /tmp/didm-phase3a-runtime-evidence.json
```

Enter the confirmed public IPv4 and existing runtime password only at the prompts; password input is not echoed. The output path must not already exist. Mode 0600/exclusive creation prevents accidental overwrite; an existing evidence path is rejected before any connection attempt. Secret prompts require an interactive terminal and fail rather than fall back to echoed input. Alternatively inject DIDM_VERIFY_HOST and DIDM_VERIFY_PASSWORD through the approved secret manager/process environment; omit --interactive. Do not type passwords into shell assignments/history, tickets or chat. For an approved maintained public-root bundle, set DIDM_VERIFY_CA_BUNDLE to its existing path. Remove conflicting PG*, SSL_CERT_FILE/SSL_CERT_DIR/OPENSSL_CONF and DB_SSL_ROOT_CERT overrides; do not weaken TLS to work around failures.

--confirm-target is an operator attestation, not target discovery. Do not run the command until the actual endpoint and credential scope are confirmed. One run permits only one connection attempt. Exit 2 means missing secure input; exit 1 means failure/compliance gap; stop on authentication/TLS failure and investigate rather than looping the command. A successful connection may still expose ownership, cross-database access or schema gaps, which the JSON marks FAILED.

## Verification matrix

| Verification item | Classification | Evidence / blocker |
|---|---|---|
| Standalone import/no startup, no dotenv/Neon fallback | PASS — OFFLINE ONLY | Subprocess import/connect traps |
| Installed driver option compatibility and pool-free one-attempt design | PASS — OFFLINE ONLY | Actual option parsing plus mocked creator tests |
| Read-only/timeout/identity ordering and bounded catalog projections | PASS — OFFLINE ONLY | Source and mocks, not PG execution |
| Secret/exception sanitization, private exclusive output, cleanup | PASS — OFFLINE ONLY | New tests |
| Manifest approval/time/row controls | PASS — OFFLINE ONLY | New CLI and row-budget tests |
| Target identity, PG18, latency, transaction status and cleanup | BLOCKED | No confirmed target credentials |
| TLS chain/IP identity, cipher and actual SCRAM channel binding | BLOCKED | No handshake attempted |
| Schema, role/ownership/grants and server/role capacity | BLOCKED | No catalog evidence |
| Full content scan / source-target parity | NOT EXECUTED | Not approved; source may still change |
| Actual deployed process/resource bound and routing | BLOCKED | Hosting/capacity evidence unavailable |
| Backups/retention/renewal/Fail2Ban | NOT EXECUTED | Needs infrastructure operator evidence |
| Phase 3B SQL execution, roles/grants, migrations | NOT EXECUTED | Prohibited; procedure only |

No item currently qualifies as **PASS — ACTUAL RUNTIME EVIDENCE**. Acceptance for Phase 3B requires the approved read-only runtime evidence, reviewed complete object/ACL inventory, explicit migration operator, isolation decision, reversible operator-approved SQL and separate execution authorization. See the six companion reports.
