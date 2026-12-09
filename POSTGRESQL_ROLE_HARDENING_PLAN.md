# DIDM role hardening operator plan

Scope: repository implementation and local tests only, dated 2026-12-03 (Asia/Kolkata). No production connection, deployment, environment update, server database creation, restore, ownership SQL execution, paid service or unrelated infrastructure change occurred. Actual PostgreSQL and deployment verification remain pending. Test evidence is centralized in `POSTGRESQL_PHASE2_TEST_REPORT.md`; unresolved items are release gates, not successful runtime results.

## Generated artifact and approval boundary

`POSTGRESQL_ROLE_HARDENING.sql` is a reviewed-by-code-inspection **template**, not a tested execution script or DBA sign-off. It defaults to BEGIN/ROLLBACK, uses ON_ERROR_STOP, and asserts current_database=didm_automation_db and a nonruntime operator. It was not executed or parsed by a PostgreSQL server. Existing runtime role/database ownership are supplied infrastructure facts that still require confirmation.

Target: new DIDM-specific NOLOGIN owner `didm_automation_owner`; existing didm_automation_user retains restricted login and connection limit 15, with no ownership or ownership-role membership. No password, connection limit, shared create-db command or unrelated database ACL is changed by the generated SQL.

## Read-only preflight — authorized operator only

1. Confirm current database, server version, role flags/connection limit, database owner, every effective runtime membership (recursive), role grants with SET/INHERIT options and all pg_shdepend/pg_database/tablespace dependencies. Stop if this role owns/accesses unrelated infrastructure through a grant that would make role-wide changes unsafe.
2. Inventory **all** DIDM schemas/objects and ACLs: pg_namespace, pg_class, pg_proc, pg_type, pg_extension/dependencies, pg_default_acl, pg_policy/pg_policies, triggers and large objects. Record object OID/type/name, owner, ACL and default ACL in protected operator evidence; never include password verifiers. Save reversible owner/ACL statements from catalogs.
3. Inspect SECURITY DEFINER functions, routine search_path, execution grants and trigger function requirements. Identify exactly which application routines need EXECUTE. No blanket routine grant is included. Review any custom types, domains, sequences, views, materialized views, foreign tables, partitions and extension-owned objects. Template aborts on nonpublic custom schemas, non-plpgsql extensions and unsupported standalone types; extend it only after explicit review.
4. Inspect RLS on every table. Moving ownership removes implicit owner bypass from runtime: test application tenant behavior under policies. Never disable RLS or grant BYPASSRLS as a shortcut.
5. Snapshot schema/ownership/grants and a verified current backup; agree outage/rollback. Stop/drain DIDM writers; do not change LMS/CRM. Rehearse in an existing approved isolated environment, never create another database for this phase.

## Proposed execution after approval

- Owner-role creation is cluster-visible but dedicated to DIDM. Do not reuse an unknown existing role: template aborts if it already exists. Transfer database/public-schema and explicitly enumerated tables, partitions, views, materialized views, foreign tables, sequences, routines and supported domain/enum ownership. Extensions remain operator-reviewed; no REASSIGN OWNED is used.
- Revoke DIDM PUBLIC database/schema/object grants; grant runtime CONNECT, public USAGE, table SELECT/INSERT/UPDATE/DELETE, sequence USAGE/SELECT. Exclude migration revision writes by revoking DML on alembic_version. No CREATE, TRUNCATE, REFERENCES, TRIGGER, MAINTAIN or sequence UPDATE is granted.
- Add explicit allowlisted application/trigger routine EXECUTE statements **before an approved execution copy can COMMIT**. Review SECURITY DEFINER functions and views as potential privilege escalation paths. No generated wildcard EXECUTE grant is presented as least privilege.
- Defaults for objects created as the NOLOGIN owner grant table DML and sequence USAGE/SELECT; revoke owner-role global default PUBLIC routine EXECUTE. Schema-local revocation alone cannot cancel global defaults. Existing creator default ACLs must be inventoried and reviewed. Every migration must run SET ROLE owner or its objects will have the wrong defaults.
- A separately authorized migration login may SET ROLE owner; runtime must not inherit/SET ROLE owner directly or transitively. `app/migrate.py:44-72` and `migrations/env.py` require explicit production migration approval and use fixed SET LOCAL ROLE; the existing migration advisory lock is retained. The runtime application never runs production DDL.

## Unrelated-database access is a separate blocker

A role can CONNECT to other databases through PUBLIC even without explicit grants. Revoking CONNECT from the role itself cannot override PUBLIC. Enforcing “no access to unrelated project databases” may require shared pg_hba rules or other databases' PUBLIC ACLs, which this application phase is forbidden to change. Require the infrastructure owner to demonstrate existing isolation or separately approve an infrastructure change outside this repository. Do not claim the DIDM SQL solves that requirement. Role attribute changes also require confirmation that this is truly a DIDM-only login.

## Verification and rollback

Before commit, check database/schema/object owners, runtime effective privileges, NOLOGIN owner flags, absence of direct/transitive owner membership, default ACLs and extension owners. As runtime in a controlled test, verify required DML and nextval succeed; CREATE SCHEMA/TABLE/ROLE/DATABASE, SET ROLE owner and migration stamping fail. Test all allowlisted functions/triggers/views and actual RLS/tenant flows, including future owner-created object defaults. Validate pg_hba SCRAM/TLS separately without returning hashes. Do not execute destructive denial tests against production; use transaction-scoped temporary fixtures in the approved window.

Default SQL ROLLBACK reverts its transactional catalog changes. After a separately authorized COMMIT, reverse using the exact captured owner/ACL/default-ACL inventory, under maintenance. Do not use GRANT ALL, DROP OWNED, a globals restore or server-wide REASSIGN OWNED as rollback. Transfer owned sequence/table relationships in dependency order, verify no remaining dependencies before considering removal of the new owner role, and never drop the database. No generic reverse SQL can reconstruct unknown original grants, so capture is mandatory.

Evidence/tests: source review and local migration-gate tests only. Authority for SQL semantics: [PostgreSQL ALTER DEFAULT PRIVILEGES](https://www.postgresql.org/docs/18/sql-alterdefaultprivileges.html). Acceptance requires operator-reviewed completed allowlist, isolation proof, rehearsed SQL/rollback and runtime least-privilege tests. Status: **BLOCKED for execution pending preflight, SQL validation and explicit approval**.
