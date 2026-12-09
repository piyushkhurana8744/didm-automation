# Phase 3B/3C/3D execution plan

2026-12-03, Asia/Kolkata. **Prepared locally; no database connection, mutation, HBA reload, provider request, deployment or cutover executed.** Existing user and Phase 2 changes preserved. This report supersedes earlier Phase 3A “catalog pending” status for the supplied local evidence only.

## Actual evidence reviewed

Complete JSON parsed at `/private/tmp/didm-phase3a.e4PGjhsW/runtime-evidence.json`, SHA256 `79690af130eb2a08340a2258b5a4922335a1e07fa51eee725dfe94949e08d174`. All 19 catalog arrays were inspected, not only the pasted summary. PG18.7, expected `0015_outbound_history`, verify-full TLSv1.3/AES256, required channel binding, read-only repeatable-read, role15/server100, restricted flags and cleanup passed. One connection, 3339.049ms. This is operator-produced runtime evidence; not an agent rerun or deployed-container test.

Inventory: 60 ordinary public tables, 730 columns, 728 constraints (including 457 PG18 NOT NULL constraints), eight serial sequences with eight automatic parent dependencies, 60 composite row types; no application routines, user triggers, policies or default ACL entries. Only plpgsql, owned by postgres. Tables/sequences and database owned by runtime; public schema owned by pg_database_owner. The latter's implicit membership explains inherited CREATE/owner powers without an explicit pg_auth_members grant. Proposed owner role absent. Runtime rolinherit=true, connlimit=15, no elevated flags. No external database ownership dependencies appeared in the aggregate role dependency projection.

Security gaps are real: runtime database/table ownership and schema CREATE. Raw ACLs, column ACLs, grantors, exact dependency identities/index definitions and approved migration identity are not in the harness output. Effective permission booleans cannot reconstruct exact reversal SQL.

## Phase 3B preparation and blockers

`POSTGRESQL_PHASE3B_HARDENING.sql` lists the exact observed 60 tables/eight sequences, preserves password/limit/role flags, transfers table ownership (serial sequence ownership follows), keeps public owned by pg_database_owner, removes target PUBLIC/runtime CREATE/TEMP, and proposes table DML except read-only alembic_version. Routine EXECUTE allowlist: **empty**, since no application routines exist. New routines must be separately reviewed. Indexes, constraints, data, sequence links and RLS are not recreated or disabled.

Default privileges are creator-specific: owner-created tables default to SELECT only; migration code must explicitly grant required DML on each new application table. This avoids accidentally making recreated alembic_version writable. Sequence defaults grant USAGE/SELECT; PUBLIC routine EXECUTE is revoked globally only for the new owner within this database. Migrations must SET LOCAL ROLE the owner through the separately approved migration login. No migration is run by this phase. See [PG18 default privileges](https://www.postgresql.org/docs/18/sql-alterdefaultprivileges.html).

**Both SQL files intentionally abort before mutations and end in ROLLBACK.** The rollback file contains exact observed owner reversals, but exact ACL reversal cannot be generated from absent raw ACLs. Do not remove the abort: approval alone cannot supply missing evidence. Complete per-table minimum DML review (especially audit/history tables), column grants, membership/grantor chains, relation kinds, full dependency equality guards and postconditions from the protected collection first. Never blanket-reset unrelated grants or use REASSIGN/DROP OWNED. Existing baseline SQL is unchanged; it is not execution-ready either.

## One consolidated privileged read-only collection command

Run from repository root with the approved existing operator login, not runtime or a newly invented identity. The operator needs authorized visibility of pg_hba_file_rules and relevant metadata; do not grant new privileges just to collect it. Password is prompted, never an argument. No pg_authid/pg_shadow password rows or customer records are read. HBA options outside clientcert/clientname/map are withheld because they may contain credentials.

```sh
collection_dir=$(mktemp -d /tmp/didm-phase3b.XXXXXXXX) &&
env -i PATH="$PATH" HOME="$HOME" DIDM_LOAD_DOTENV=false \
  DIDM_VERIFY_CA_BUNDLE=/Library/Frameworks/Python.framework/Versions/3.13/etc/openssl/cert.pem \
  .venv/bin/python -m scripts.postgresql_privileged_collect \
  --output "$collection_dir/privileged-evidence.json"
```

Enter `51.161.115.37`, the explicitly approved operator name and its password at prompts. Single connection, ten-second connect bound, read-only repeatable-read, five-second statements, server transaction timeout, bounded rows and private exclusive file. Missing privileges, timeout, overflow or partial/empty file are failures; do not retry automatically. Existing runtime-oriented catalog labels using current_user describe the collecting operator; `runtime_flags`, `runtime_admission_acl`, raw ACLs/memberships and the original runtime evidence describe runtime. Keep the full JSON private, review locally, then provide its path. No collection was executed here.

## Cross-database admission: do not confuse ACLs and HBA

Actual catalog results: CONNECT false for recovery_db, postgres, template1 and test_project_db; CONNECT true only for template0 via PUBLIC, but template0 has datallowconn=false. The existing harness flags any effective CONNECT, including disabled template0; its FAILED check is an ACL fact, **not proof of usable unrelated database access**. No unrelated ACL was changed and no CONNECT privilege is falsely reported removed. Do not enable template0 for testing.

HBA evidence was not supplied/found; actual admission policy remains unverified. Review rule_number order across included files, database/user matching (including role/group rules), IPv4, IPv6, local, hostssl/hostnossl/hostgssenc and earlier broad accepts. pg_hba_file_rules reflects file contents, not proof those contents were loaded. Compare config load time, operator file/reload history and scoped admission observations. Require no parse errors and review withheld options/maps safely. HBA first-match behavior is documented in [PG18 HBA](https://www.postgresql.org/docs/18/auth-pg-hba-conf.html).

Only if review proves a gap, prepare a separate minimal diff before broad accepts: exact target/runtime hostssl SCRAM allows over approved existing network ranges, then runtime-only host rejects covering IPv4 and IPv6 and a local runtime reject if local access is not approved. Preserve existing firewall restrictions; do not introduce wide allow ranges. Separate migration login policy is independently reviewed. Save exact file/include before-images, validate all file rules, obtain infrastructure owner approval, reload through that operator, verify new connections and retain existing admin access; rollback restores exact bytes/includes then validates/reloads again. No concrete HBA edit/reload is warranted without the actual rules.

## Execution order and acceptance

1. Obtain protected privileged evidence, nonsecret approved migration identity, server-capacity/HBA evidence, backup/restore proof and maintenance plan.
2. Regenerate exact ACL/default/membership reversal and complete hardening pre/postguards. Review source hashes and protected schema fingerprint immediately before an approved write freeze; abort on any drift.
3. Approve a bounded rollback rehearsal of the reviewed revision. Only a later, explicit commit approval may replace its final ROLLBACK. Keep no more than one mutation operator session; no application writers or in-flight dispatch.
4. Accept Phase 3C PostgreSQL tests and resource/topology enforcement before production worker enablement. Accept Phase 3D deployed-image TLS/routing/auth checks before traffic. Final cutover is separately authorized.

Offline regression command (executed):

```sh
DIDM_LOAD_DOTENV=false .venv/bin/python -m pytest -p tests.no_network tests/test_postgresql_phase3a.py tests/test_postgresql_runtime.py tests/test_postgresql_privileged_collect.py tests/test_postgresql_phase3c_live.py tests/test_training.py tests/test_intelligence.py tests/test_outbound.py -q
```

Result: **171 passed, 3 skipped, 1 warning in 37.45s**. The three skipped tests are the opt-in real-PG probes; no live tests were run. The warning is the existing Starlette/httpx deprecation. After adding two more collector cleanup/overflow tests, the collector-only suite passed **4 tests in 0.15s**; the broad suite was not redundantly repeated. Compilation and git diff --check also passed. SQL files were statically reviewed only, not PostgreSQL-executed or server-validated.

See the companion runtime/deployment/cutover plans. Production automation remains a release gate; no exactly-once claim is made.

## Precise Phase 3B approval

Not requestable for commit yet: exact reversal and migration identity are missing. Once supplied and the two SQL files regenerated/reviewed, approval must identify the SQL/reversal SHA256 hashes, existing didm_automation_db endpoint, approved operator login, maintenance window, protected backup/rollback evidence, target-only owner-role creation and ownership/ACL scope, and **ROLLBACK rehearsal versus COMMIT** explicitly. HBA reload, fixture writes, migrations, deployment, source export/restore and traffic cutover require separate scoped approval. Do not interpret approval of this plan as approval to remove its SQL abort guards.
