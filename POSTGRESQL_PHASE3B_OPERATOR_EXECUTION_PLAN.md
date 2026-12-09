> Status update — 2026-12-03: Operator direct Psycopg connectivity PASSED (PG18.7, verified TLS, required channel binding/SCRAM, read-only). Full standalone verification, schema/ownership inspection and deployed runtime verification remain PENDING. Phase 3B remains BLOCKED pending catalog evidence and explicit approval. The historical text below describes earlier evidence; statements that no endpoint or actual connectivity evidence exists are superseded. Use [runtime closure report](POSTGRESQL_PHASE3A_RUNTIME_CLOSURE_REPORT.md) for current findings and the ten-second explicit-CA command. No procedure below was executed.

# Phase 3B operator execution plan — not authorized to execute

Date: 2026-12-03 (Asia/Kolkata). **No live database connection was attempted.** The operator has not supplied a confirmed endpoint and secure credentials in this session; no DIDM_VERIFY_HOST/DIDM_VERIFY_PASSWORD variables were present. Repository .env and historical endpoints were not used as credential sources. No Neon access, migrations, SQL ownership execution, provider work, worker startup, deployment or infrastructure mutation occurred.

## Execution decision

**BLOCKED: Phase 3B cannot proceed.** There are no actual target catalogs, confirmed endpoint/credentials, approved migration operator identity, completed privilege allowlist or cross-database isolation decision. This document prepares the DIDM-only procedure; it does not approve or execute mutations. Existing POSTGRESQL_ROLE_HARDENING.sql remains unchanged, ends in ROLLBACK, and must not be treated as execution-ready solely from static review.

## Required evidence package before approval

1. Execute the catalog-only command from POSTGRESQL_PHASE3A_RUNTIME_REPORT.md after secure target confirmation. Stop after any authentication/TLS failure; no retry loop. Review real DB18 identity, role15/server100, TLS/SCRAM/read-only/cleanup and every catalog result. A FAILED ownership check is expected if the supplied ownership model remains in place, but is not an observed result yet.
2. Inventory and protect exact pre-change owners, ACLs, default ACLs, effective membership/SET permissions, cross-database/shared dependencies, schemas, every relation/type/routine/extension, sequence ownership dependencies, views, trigger functions and RLS policies. Phase 3A projections intentionally omit potentially sensitive definitions; obtain additional operator-reviewed protected definitions where necessary, without emitting records/credentials.
3. Confirm a separate existing/explicitly approved migration login. Record only its nonsecret identity and intended SET ROLE permission. Do not invent credentials or grant runtime membership in the owner role. Verify no unrelated project uses the runtime role before any cluster-visible role changes.
4. Obtain verified current backup/restore and exact rollback owner/ACL inventory, freeze/drain plan and outage criteria. No full content scan or backup/restore test was approved/executed by Phase 3A. Confirm daily compression, maximum seven-day automatic retention, renewal/reload, Fail2Ban/rate limits and alerts from the infrastructure operator.

## Proposed DIDM-only change procedure after separate authorization

- Use the existing didm_automation_db only. Stop/drain DIDM web writers, background tasks, workers and CLIs; preserve/redeliver callbacks. Verify source/target automation cannot run concurrently. Do not create a database, touch Neon or change other applications.
- Create/review the unique didm_automation_owner NOLOGIN role. It is a cluster-visible object and requires the infrastructure operator's role-management authority. Check collision/membership first; do not reuse an unknown role.
- Transfer only confirmed DIDM database/schema and supported object ownership, respecting table/partition/sequence dependency order. The existing template handles public schema only and aborts for unexpected schemas/extensions/types/memberships/dependencies. Resolve each abort from real inventory; do not remove guards blindly. Skip redundant sequence ownership operations if dependency semantics require it; verify actual resulting owners. Never use broad REASSIGN OWNED or DROP OWNED.
- Review extension ownership/functions and nonpublic/custom types separately. Do not transfer extension-managed objects opportunistically. Preserve trigger behavior, SECURITY DEFINER safety/search_path, view privilege semantics and RLS. Moving owner status can change RLS enforcement; do not disable policies/BYPASSRLS to hide failures.
- Restrict runtime: no database/schema/object ownership, no superuser/CREATEDB/CREATEROLE/replication/BYPASSRLS, no direct or indirect SET ROLE owner. Keep existing connection limit15 and password. Grant CONNECT and required schema USAGE, necessary table DML and sequence USAGE/SELECT. Deny unnecessary CREATE/TEMP/TRUNCATE/TRIGGER/REFERENCES/MAINTAIN/setval rights; keep alembic_version read-only.
- Complete the routine/trigger EXECUTE allowlist before any commit. The template deliberately has no blanket routine EXECUTE. If actual views/functions need special treatment, review explicit grants and safe definer semantics rather than adding GRANT ALL.
- Configure creator-specific defaults: migrations SET LOCAL ROLE the NOLOGIN owner; future tables/sequences get only needed runtime privileges; revoke owner-role global PUBLIC routine EXECUTE defaults. Inspect old creator defaults and revoke/replace only scoped grants that remain effective. Recheck migration-stamping restrictions after future object recreation.
- Use app.migrate's explicit production approval/separate login and fixed SET ROLE design only in a separately authorized migration phase. **No Alembic command is part of Phase 3B ownership execution by default**, and no schema revision is proposed here.

## Cross-database isolation — shared owner approval required

Catalog effective CONNECT may remain true through PUBLIC despite revoking explicit runtime grants. A role-specific REVOKE cannot override PUBLIC. Do not change other databases' PUBLIC ACLs here. Ask the infrastructure owner to approve an existing or planned role/database-scoped pg_hba policy: allow TLS/SCRAM only for didm_automation_db and didm_automation_user, then reject this role on unrelated databases ahead of broader accept rules, including IPv4/IPv6/local paths as applicable. This is not static client-IP allowlisting and does not imply permission to edit shared pg_hba in this phase. Rule order, all alternate entry points and effects on other roles must be reviewed from actual configuration.

Other approval points: creating owner/migration roles or granting operator SET privileges; existing extension/shared ownership; dependencies in other databases; host access policy/reload; backup/restore and resource limits; any architecture/worker deployment. No shared create-db command, LMS/CRM/MongoDB or other project permission is changed by this plan.

## Verification and rollback after a separately approved execution

Run schema/ownership changes transactionally with stop-on-error and bounded lock/statement timeouts. Save before-state reversal statements first. Before COMMIT, inspect owners, schema/sequence/routine privileges, default ACLs, current-role attributes and owner-assumption routes; inspect RLS and dependencies. In an approved isolated write-testing phase, prove required DML/triggers/views/sequence use work and DDL/role assumption/migration stamping are denied. Those write/sequence tests are not authorized by Phase 3A.

Default template ROLLBACK reverts its transactional changes. After an approved COMMIT, rollback must use captured exact owner/ACL/default/membership statements under maintenance, in dependency order. Do not guess original grants, GRANT ALL, restore globals or remove roles with dependencies. Cross-database host-policy rollback belongs to the infrastructure owner. Reopen one authority/worker only after application behavior and privileges pass.

## Classification and acceptance

| Item | Classification |
|---|---|
| Existing template/static plan review | PASS — OFFLINE ONLY |
| Read-only harness/guard tests (32 passed) | PASS — OFFLINE ONLY |
| Review against actual ownership/ACL catalogs | BLOCKED |
| Completed routine allowlist and supported-object coverage | BLOCKED |
| Confirmed migration operator / shared isolation approval | BLOCKED |
| Transactional ownership execution / verification / rollback rehearsal | NOT EXECUTED |
| Phase 3B execution authorization | BLOCKED |

Exact executed offline commands are in POSTGRESQL_PHASE3A_RUNTIME_REPORT.md; no command from this proposed ownership procedure was executed. Acceptance requires the real evidence package, completed reviewed SQL and rollback inventory, isolation approval and a new explicit authorization for the scoped ownership operation. **Do not proceed to Phase 3B now.**
