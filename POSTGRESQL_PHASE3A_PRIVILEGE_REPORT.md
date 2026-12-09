> Status update — 2026-12-03: Operator direct Psycopg connectivity PASSED (PG18.7, verified TLS, required channel binding/SCRAM, read-only). Full standalone verification, schema/ownership inspection and deployed runtime verification remain PENDING. Phase 3B remains BLOCKED pending catalog evidence and explicit approval. The historical text below describes earlier evidence; statements that no endpoint or actual connectivity evidence exists are superseded. Use [runtime closure report](POSTGRESQL_PHASE3A_RUNTIME_CLOSURE_REPORT.md) for current findings and the ten-second explicit-CA command. No procedure below was executed.

# Phase 3A privilege report

Date: 2026-12-03 (Asia/Kolkata). **No live database connection was attempted.** The operator has not supplied a confirmed endpoint and secure credentials in this session; no DIDM_VERIFY_HOST/DIDM_VERIFY_PASSWORD variables were present. Repository .env and historical endpoints were not used as credential sources. No Neon access, migrations, SQL ownership execution, provider work, worker startup, deployment or infrastructure mutation occurred.

## Current evidence

| Verification | Classification | Result |
|---|---|---|
| Fixed runtime user/database and catalog query design | PASS — OFFLINE ONLY | Standalone harness restricts target; no app startup |
| Ownership/DDL gap detection | PASS — OFFLINE ONLY | Mock owner fixture yields FAILED ownership/schema-CREATE checks |
| Actual database/schema/object owner | BLOCKED | No catalog results |
| Actual role flags, limit15 and memberships/SET ROLE ability | BLOCKED | No catalog results |
| Effective DML/sequence/routine/default privileges | BLOCKED | No catalog results |
| Runtime CREATE/TEMP/ALTER/DROP capabilities | BLOCKED | No actual owner/privilege evidence; no DDL probes run |
| Effective unrelated-db CONNECT via PUBLIC/inheritance | BLOCKED | No catalog results; no other DB connection attempted |
| Ownership/grant hardening and rollback execution | NOT EXECUTED | Prohibited in Phase 3A |

The supplied infrastructure ownership model is a **potential security gap**, not a freshly observed fact. If runtime owns didm_automation_db or its tables/sequences/functions, object ownership permits owner-level DDL and weakens separation from migration authority. Merely revoking explicit CREATE does not remove owner powers. Runtime memberships that permit SET ROLE owner must also be removed through an approved procedure. Do not mark ownership least privilege until actual catalogs prove it.

## Prepared inspection

`CATALOGS` in `scripts/postgresql_runtime_verify.py` reads pg_roles without password fields; pg_database and pg_namespace ownership/effective CREATE; pg_class owners/DML/TRUNCATE/TRIGGER/REFERENCES/RLS; sequence USAGE/SELECT/UPDATE; routine EXECUTE/security-definer flags; pg_default_acl; recursive effective memberships and SET ability; planned NOLOGIN owner's attributes; pg_shdepend counts by database scope; and pg_database effective CONNECT plus whether PUBLIC grants CONNECT. Other database names may appear as catalog metadata, but no connection to them is made. No customer records, function bodies, password verifiers, DSNs, FDW options or sensitive defaults are emitted.

Actual role flags and object ownership require interpretation together: normal runtime DML success does not establish inability to ALTER/DROP; pg_database_owner implicit privileges and inherited/assumable roles matter. PUBLIC grants are additive, so a role-specific REVOKE cannot negate PUBLIC CONNECT. Any actual CONNECT result must be distinguished from network/pg_hba reachability; catalog access alone cannot prove a connection would complete.

## Role-hardening SQL review

Existing `POSTGRESQL_ROLE_HARDENING.sql` is unchanged and unexecuted. Its safety guards/default ROLLBACK, DIDM-only public-schema scope, absence of REASSIGN OWNED and dependence on operator inventory remain appropriate. It cannot be signed off against actual catalogs yet. Known mandatory completion points: routine allowlist, custom types/extensions, sequence ownership dependencies, RLS/view semantics, creator-specific default ACLs, migration-login SET permissions, residual ownership/dependencies and an infrastructure-approved cross-database isolation policy. See POSTGRESQL_PHASE3B_OPERATOR_EXECUTION_PLAN.md.

No SQL denial tests (CREATE/DROP/SET ROLE/nextval) were performed; those would exceed Phase 3A or mutate state. Tests executed are the 32 offline/mocked checks and metadata/diff checks in the runtime report. Official privilege inquiry semantics: [PostgreSQL system information functions](https://www.postgresql.org/docs/18/functions-info.html).

Acceptance: complete actual owner/ACL/membership evidence; a DIDM-specific operator identity; no runtime ownership or ability to assume ownership; required DML/sequence/function access only; no unnecessary schema/TEMP/DDL powers; explicit unrelated-db isolation approval; preserved policies/integrations. **Privilege approval and Phase 3B execution remain BLOCKED.**
