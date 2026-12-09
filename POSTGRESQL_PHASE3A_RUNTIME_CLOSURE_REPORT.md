# Phase 3A runtime evidence closure

Date: 2026-12-03 (Asia/Kolkata). This report supersedes earlier Phase 3A status statements. No database connection or mutation was performed by the agent in this closure work.

| Evidence | Current status |
|---|---|
| Actual operator-verified direct Psycopg connectivity | PASSED — operator-supplied actual evidence |
| Full standalone runtime verification | PENDING until operator executes harness |
| Schema and ownership inspection | PENDING |
| Actual deployed runtime verification | PENDING |
| Phase 3B authorization | BLOCKED until catalog review and explicit approval |

Operator evidence: 51.161.115.37:5432, database didm_automation_db, user didm_automation_user; PostgreSQL 18.7 (180007); connection 1.749 seconds; TLSv1.3 / TLS_AES_256_GCM_SHA384 / 256 bits; transaction_read_only=on; verification PASSED. This is supplied operator evidence, not an independently repeated agent test. The successful call required verify-full, the explicit trusted CA below, required channel binding, SCRAM-only authentication, disabled GSS encryption, connect_timeout=10, and read-only/5000ms statement startup settings. No password is recorded.

## Comparison and change

| Parameter | Successful direct call | Previous harness | Updated harness |
|---|---|---|---|
| sslrootcert | Explicit operator bundle | system unless DIDM_VERIFY_CA_BUNDLE supplied | Same secure explicit-bundle mechanism; command below supplies known working bundle |
| connect_timeout | 10 seconds | Fixed 5 seconds | Fixed verification-only 10 seconds |
| sslmode / channel_binding / require_auth / gssencmode | verify-full / require / scram-sha-256 / disable | Same | Same |
| Startup options | read-only, statement_timeout=5000 | Also lock=1000ms, idle transaction=10000ms, transaction=60000ms, work_mem=4MB, search_path=pg_catalog | Preserved |
| application_name | Not specified in supplied evidence | didm-phase3a-readonly-verification | Preserved |
| Isolation | Not specified in supplied evidence | REPEATABLE READ set before dialect initialization | Preserved |

Explicit CA support already existed and validates file availability through connection_policy before opening a socket. TLS validates the actual certificate/identity at connection time; file existence alone does not validate trust. The Mac path appears only in operator instructions, never in production configuration. Production DB_SSL_ROOT_CERT remains configurable and production connect timeout defaults to five seconds; app code is unchanged. Conflicting CA settings and PG*/implicit OpenSSL overrides still fail closed.

Earlier standalone attempts reported TLS failure and connection timeout. System trust differs from the known working explicit trust bundle, and the earlier harness used a shorter timeout. These are supported differences, not proven root causes. Prior attempt arguments, full handshake diagnostics and network timing are unavailable. A 1.749-second successful later connection does not explain an earlier timeout. SQLAlchemy initialization and additional startup options were not exercised by the successful direct call.

## SQLAlchemy and PostgreSQL 18 inspection

Installed SQLAlchemy 2.1.4 psycopg dialect source was inspected: creator owns the only psycopg.connect call, so the dialect cannot append libpq startup arguments to it. No engine isolation override is supplied. on_connect installs a notice handler; initialization reads version(), current_schema(), transaction isolation and standard_conforming_strings, and may look up hstore type metadata. Its rollback ends initialization transactions without changing the session's enforced startup read-only/limits. No incompatible startup parameter was identified by source inspection. This is offline analysis; the actual dialect sequence remains pending runtime execution.

All 19 fixed catalog projections were reviewed for PG18 names, fields and privilege APIs. pg_has_role MEMBER/USAGE/SET, aclexplode/acldefault, pg_shdepend, reserved_connections and transaction_timeout are compatible with PostgreSQL 18. attgenerated is returned as metadata without assuming only stored columns (PG18 also supports virtual generated columns). pg_catalog-only resolution protects built-ins; public.alembic_version is explicitly qualified. No catalog syntax change was necessary. References: [PG18 catalogs](https://www.postgresql.org/docs/18/catalogs.html), [privilege and information functions](https://www.postgresql.org/docs/18/functions-info.html), [session settings](https://www.postgresql.org/docs/18/runtime-config-client.html).

Catalog evidence is deliberately bounded, not a complete migration dependency/definition dump: 2,000 rows per projection, overflow rejected; no object definitions or application contents. Domain constraints, extension-managed dependencies, exact routine/trigger/view definitions and inherited MAINTAIN privileges require further protected inventory before hardening. Do not infer approval from a harness PASS. Ownership gaps can yield exit 1 even when connection/catalog collection succeeded; inspect checks individually.

Single attempt, NullPool, no pre-ping/retries, fixed database/role/port, identity/major18/read-only/isolation checks, 5-second statements, 60-second transaction/deadline, bounded memory/rows, secret prompts, sanitized exceptions and exclusive mode-0600 evidence remain intact. Catalog queries do not invoke application routines, sequences or business content.

## Exact secure interactive operator command

Run once from the repository root in the same approved local Python/Psycopg environment. This command intentionally supplies the operator's successful local trust file and starts with a clean environment. It creates a private evidence directory and a new evidence filename.

```sh
verification_dir=$(mktemp -d /tmp/didm-phase3a.XXXXXXXX) &&
env -i PATH="$PATH" HOME="$HOME" DIDM_LOAD_DOTENV=false \
  DIDM_VERIFY_CA_BUNDLE=/Library/Frameworks/Python.framework/Versions/3.13/etc/openssl/cert.pem \
  .venv/bin/python -m scripts.postgresql_runtime_verify \
  --execute --confirm-target --interactive \
  --output "$verification_dir/runtime-evidence.json"
```

At the host prompt enter `51.161.115.37`; enter the existing runtime password only at the non-echoing password prompt. Do not place it in shell history, source, reports or chat. The CA must be the maintained trusted bundle already verified by the operator; do not download a server certificate and trust it as a workaround. If this local file is unavailable, stop and configure an operator-approved equivalent bundle. The module refuses dotenv/DATABASE_URL fallback. No retries are automatic; stop and investigate failures rather than looping. Retain the private JSON locally for authorized review. The command was NOT executed by the agent.

## Remaining Phase 3B prerequisites

1. Execute and review complete standalone catalog evidence, cleanup and every failed/pending check; confirm schema revision, role/server limits and actual owners, ACLs, memberships and cross-database dependencies.
2. Complete supported-object inventory and routine/trigger/view/RLS privilege allowlist, including exact before-state reversal statements and creator-specific default ACLs. Resolve unexpected schemas/extensions/custom types and MAINTAIN exposure explicitly.
3. Confirm a separate authorized migration identity, NOLOGIN owner design and no runtime owner-assumption path; verify the runtime role is not shared with unrelated projects.
4. Obtain backup/restore proof, maintenance/drain and rollback plans, infrastructure isolation decision and approval for any shared role/HBA impact. Preserve TLS/SCRAM, firewall and Fail2Ban controls.
5. Review concrete scoped hardening SQL and rollback against catalogs, then obtain separate explicit Phase 3B authorization. The existing procedure remains preparation only; no role/ownership/grant changes, SQL mutations, migrations or deployment are authorized here.

See POSTGRESQL_PHASE3B_OPERATOR_EXECUTION_PLAN.md for the prepared procedure and POSTGRESQL_PHASE3A_UPDATED_TEST_REPORT.md for offline results. Deployed process verification remains separate and pending. No Neon, Vercel, providers, messages, workers, databases or containers were accessed or changed.
