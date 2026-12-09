# PostgreSQL driver compatibility

Date: 2026-12-03. Audit-only findings; no target connection was made.

## Actual stack and offline evidence

`requirements.txt:4-5,12`: SQLAlchemy 2.1.4, psycopg[binary]>=3.2,<4, Alembic 1.20.0. Installed locally: SQLAlchemy 2.1.4, psycopg/psycopg-binary 3.3.6; bundled libpq reports 180006 (18.6), binary implementation. These versions are locally observed, not Vercel evidence. No Node PostgreSQL driver is present in `frontend/package.json`/lockfile.

The audit invoked SQLAlchemy's installed psycopg dialect `create_connect_args()` with a synthetic URL and psycopg `conninfo_to_dict()` without opening a socket. Both preserved/accepted `sslmode=verify-full`, `sslrootcert=system`, `channel_binding=require`, `connect_timeout=5` and an IP-valued host. This proves option forwarding/parsing only. Certificate trust, server identity, SCRAM and successful authentication are untested.

## Proposed connection contract

Use the existing `app/db.py:128-146` normalization and standard psycopg transport. The URL below is a template, not a usable credential:

```text
postgresql+psycopg://didm_automation_user:<percent-encoded-secret>@<PUBLIC_IPV4>:5432/didm_automation_db?sslmode=verify-full&sslrootcert=system&channel_binding=require&connect_timeout=5&application_name=didm-automation
```

Use the IP as `host`, not only `hostaddr`; require an exact matching iPAddress subject alternative name. Validate the complete served chain, validity period and root availability in the deployed OpenSSL environment. `sslrootcert=system` is supported by the local libpq; confirm deployed version and CA trust. If system trust is unavailable, deploy a maintained public-root PEM bundle at a stable read-only path and use that explicit path; do not use the leaf certificate as a renewal-dependent trust anchor. No domain is needed. Password URL encoding must survive SQLAlchemy and Alembic percent handling (`app/migrate.py:14-19`).

Libpq's verify-full behavior and system-root option are documented by [PostgreSQL SSL support](https://www.postgresql.org/docs/18/libpq-ssl.html) and [connection parameters](https://www.postgresql.org/docs/18/libpq-connect.html). Chain and IP identity checking are both required; require alone does not meet this contract.

The options are appropriate **because psycopg uses libpq**. Never copy them unchanged into node-postgres, postgres.js or a Neon HTTP driver. A future Node implementation would need its installed driver API checked for TLS trust and IP identity verification. `rejectUnauthorized: false`, disabled hostname checks, `sslmode=disable`, `prefer`, `allow`, or identity-only bypasses are unacceptable. No new JavaScript driver is proposed.

`channel_binding=require` is a proposed additional control: confirm SCRAM-SHA-256-PLUS negotiation over TLS in the actual deployment; do not silently relax a failure. See [PostgreSQL server spoofing protection](https://www.postgresql.org/docs/18/preventing-server-spoofing.html). Server authentication policy must use hostssl/SCRAM and reject non-TLS access for this role/database. Password verifier format and pg_hba ordering must be inspected by an authorized operator without exposing password hashes.

## Transactions and prepared statements

Retain SQLAlchemy synchronous Sessions and current commit/rollback semantics. SQLAlchemy is already responsible for pooling; do not add psycopg_pool underneath it. Direct PostgreSQL preserves backend sessions, so default psycopg auto-preparation can remain. Psycopg documents automatic preparation and middleware caveats in [prepared statements](https://www.psycopg.org/psycopg3/docs/advanced/prepare.html). For any new transaction pooler, initially propose `connect_args={"prepare_threshold": None}` and test before considering prepared-statement support. This value is Python None, not a libpq URL parameter. Do not disable preparation for the direct path without evidence it is necessary.

PostgreSQL transaction advisory locks used in `app/migrate.py:28` and `app/saas/training.py:213` require transaction continuity; preserve it. Verify any proxy's transaction and timeout semantics, client/server TLS legs and identity checks. No session advisory locks, temp table dependency or explicit LISTEN/NOTIFY usage was identified in the source search.

## Required compatibility evidence

1. Record deployed Python, SQLAlchemy, psycopg, binary/libpq, OpenSSL versions and CA path; lock tested Python dependency resolution in implementation.
2. Connect from the actual Vercel Python runtime with restricted DIDM credentials; report only database/user identity, TLS version, cipher, verification configuration and sanitized timings. Never log a DSN or password/hash.
3. Verify wrong IP identity, untrusted CA and expired certificate fixture fail closed. Use controlled fixtures/offline certificate verification where possible; do not spray invalid authentications at production.
4. Have the server operator verify non-TLS rejection, SCRAM verifier policy and hostssl rule ordering. Deliberately invalid-password production tests require coordination with Fail2Ban operations and are not needed repeatedly.
5. Validate SELECT, authorized transactional writes/rollback, FK and JSON behavior, sequence-generated IDs, conditional claims, advisory-lock concurrency, reconnect and certificate renewal from an isolated approved environment.
6. Confirm least privilege: role can CONNECT, schema USAGE, required table DML and sequence use, but cannot create databases/roles, bypass RLS, own/migrate schema, or access unrelated databases. Verify grants for existing objects and future objects from the owner.

Acceptance: positive connection and application tests pass, TLS negative tests fail as intended, no credential material appears in logs, deployed versions match the validated artifact, and any proxy path meets the same identity requirements. All network/runtime items above remain pending.

**Decision: ADDITIONAL VERIFICATION REQUIRED**
