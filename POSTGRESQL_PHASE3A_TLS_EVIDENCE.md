> Status update — 2026-12-03: Operator direct Psycopg connectivity PASSED (PG18.7, verified TLS, required channel binding/SCRAM, read-only). Full standalone verification, schema/ownership inspection and deployed runtime verification remain PENDING. Phase 3B remains BLOCKED pending catalog evidence and explicit approval. The historical text below describes earlier evidence; statements that no endpoint or actual connectivity evidence exists are superseded. Use [runtime closure report](POSTGRESQL_PHASE3A_RUNTIME_CLOSURE_REPORT.md) for current findings and the ten-second explicit-CA command. No procedure below was executed.

# Phase 3A TLS evidence

Date: 2026-12-03 (Asia/Kolkata). **No live database connection was attempted.** The operator has not supplied a confirmed endpoint and secure credentials in this session; no DIDM_VERIFY_HOST/DIDM_VERIFY_PASSWORD variables were present. Repository .env and historical endpoints were not used as credential sources. No Neon access, migrations, SQL ownership execution, provider work, worker startup, deployment or infrastructure mutation occurred.

## Evidence classification

| Item | Classification | Actual observation |
|---|---|---|
| Local Python/SQLAlchemy/psycopg/libpq | PASS — OFFLINE ONLY | 3.13.5 / 2.1.4 / 3.3.6 / 180006 binary |
| Local Python OpenSSL and default CA discovery | PASS — OFFLINE ONLY | OpenSSL 3.0.16; default CA file exists; default CA directory not found |
| Production policy forwarding | PASS — OFFLINE ONLY | verify-full, channel_binding=require, gssencmode=disable parsed by installed libpq |
| Extra SCRAM restriction / bounds | PASS — OFFLINE ONLY | require_auth=scram-sha-256 and fixed startup limits parsed locally |
| Single attempt; auth/TLS failure has no retry | PASS — OFFLINE ONLY | Mocked InvalidPassword/TLS failures; dispose asserted |
| Actual served IP SAN, chain, expiry and renewal | BLOCKED | No operator-confirmed IP/certificate supplied |
| Actual TLS handshake/version/cipher | BLOCKED | No connection |
| Required SCRAM channel binding succeeds | BLOCKED | No authentication |
| Actual connection/query latency and server read-only status | BLOCKED | No connection |
| Negative certificate runtime tests | NOT EXECUTED | No deliberate production failure attempts |

Local Python CA discovery does not establish the bundled libpq/OpenSSL trust path. An operator-approved CA bundle can be selected explicitly; the code checks its availability through Phase 2 policy. It does not pretend file existence proves certificate validity. No root/leaf certificate was downloaded or trusted during Phase 3A.

## Harness contract and future evidence

`scripts/postgresql_runtime_verify.py:prepare()` builds a URL using explicit operator input and fixed DIDM database/role/5432; rejects DNS/Neon/private addresses, inherited PG* and implicit OpenSSL trust overrides, and conflicting DB_SSL_ROOT_CERT values. It uses `app/db_runtime.py:connection_policy()` without importing application startup. The password remains an argument in memory, never an output field or command-line argument.

`verify()` creates one NullPool-backed connection with pre-ping disabled and a creator that refuses a second invocation. SCRAM-only authentication and required channel binding must both succeed. It records connection latency, identity-query latency, actual server version/read-only/isolation and cleanup. `inspect_connection()` requires client PGconn.ssl_in_use and a TLS=true row for its own pg_backend_pid in pg_stat_ssl; the latter records server-side version/cipher/bits. If there is an unexpected proxy, the server view may describe a different TLS leg; operator path confirmation and client evidence must be assessed together. No unsupported claim of a client cipher accessor is made.

Positive evidence must show exact IP identity verified by libpq, trusted chain, valid certificate, required channel binding and SCRAM restriction successful, client encryption true, own-session TLS view true, correct DB/role/PG18, bounded timings and all client connections closed. Certificate renewal needs operator scheduling/reload/expiry evidence separately. No rejectUnauthorized=false, SSL disable, name-check override or fallback authentication is present.

Commands executed: the offline harness and 32-test mocked suite listed exactly in POSTGRESQL_PHASE3A_RUNTIME_REPORT.md. Tests cover actual option parsing, overrides, single-attempt failure, sanitization and cleanup; they do not perform a real certificate handshake. Authority: [PostgreSQL connection parameters](https://www.postgresql.org/docs/18/libpq-connect.html). **TLS runtime acceptance remains BLOCKED; Phase 3B cannot rely on these offline results as live evidence.**
