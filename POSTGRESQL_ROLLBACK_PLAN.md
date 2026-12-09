# PostgreSQL rollback plan

Date: 2026-12-03. Proposed procedure only. No backup, restore, reverse synchronization or production configuration change was performed. Preserve Neon; this audit does not authorize writing, deleting or modifying it.

## Authority rule

There must be one authoritative writable database and one active automation owner. Before cutover Neon is authoritative. During synchronization both application write paths are fenced. After the first permitted target write, the self-hosted database is authoritative until a reconciled rollback completes. Never allow bidirectional writes or dual-write as an improvised rollback strategy.

Owner: release lead decides stop/rollback with PostgreSQL and DIDM application operators. Trigger on sustained connection failure, TLS/identity failure, data mismatch, duplicate external effects, unacceptable latency/backlog, or lost core business behavior. Numeric SLOs, RTO/RPO, observation period and stop thresholds must be agreed and recorded from baseline before release; unknown reverse-transfer duration cannot be called a tested RTO.

## Case 1 — target has accepted no new writes

1. Keep maintenance fence on both stacks. Stop target workers, callbacks and previews and drain their connections. Verify no target commits including login/auth sessions, readiness side effects, background tasks or smoke fixtures that need preservation.
2. Compare frozen source identity/boundary and verify Neon has remained authoritative and intact. Reconcile provider callbacks/in-flight actions accumulated during maintenance.
3. After later explicit production-env authorization, restore the previous DIDM Production URL and pool settings and deploy the known-good artifact. Prevent warm target processes or old worker instances remaining active.
4. Verify TLS using appropriate secure source settings, schema and safe reads; lift the source write fence under operator control. Re-enable webhook replay and exactly one automation owner, validating claims before execution.
5. Keep target fenced for diagnosis. No schema downgrade, database deletion or restore is required if source truly has all authoritative writes.

Acceptance: source matches its frozen boundary plus any explicitly verified later writes, no target-era unique business writes exist, no duplicate side effects, callbacks accounted for, auth and core flows healthy, pool/session usage bounded. No runtime verification was performed here.

## Case 2 — target has accepted any new write

**Do not switch the URL back to the stale Neon source.** Include session/auth, claims, job statuses, usage counters, deletes and provider sync cursors in the definition of new writes, not just customer-facing records. Keeping all new target writes is the default; no silent loss is acceptable.

1. Freeze new DIDM operations immediately; disable all source/target workers and old deployments and drain tasks. Buffer callbacks durably or use verified provider retry. Record last known target commit boundary, active provider operations and uncertain external outcomes. Inspect and fence pooled sessions.
2. Securely capture consistent backups of the authoritative target and untouched frozen Neon, plus schema/sequence/count/content manifests and sanitized incident evidence. Comply with maximum seven-day retention. Never expose archive credentials or copy unrelated databases.
3. Prefer forward recovery on self-hosted PostgreSQL when a configuration/connection/application defect can be fixed safely, retaining authoritative data. Reverting application code can still point to the target if the artifact/schema compatibility is verified; reverting DB location is a separate decision.
4. If DB reversal is necessary, obtain **explicit new authorization to modify Neon**. The current audit restriction forbids it. Determine actual source/target PostgreSQL major versions, extension/schema compatibility, ownership/grants, transfer duration and storage. PostgreSQL 18 dump output is not guaranteed to restore to an older Neon server; validate this before promising rollback.
5. Default reverse-sync strategy after authorization: perform a complete consistent target dump, restore into the **existing** Neon application database through an owner-reviewed scoped replacement procedure, and reapply source-appropriate grants. Never use `--create`, alter unrelated roles, or restore server globals. This overwrites frozen source objects and needs authorization beyond a URL update. Do not run Alembic downgrade.
6. Incremental reverse synchronization is acceptable only with a prebuilt, tested complete change stream covering inserts, updates, deletes, sequences and dependencies from the exact cutover boundary. Timestamp-only queries are insufficient: many tables do not encode every change or delete. This repository has no complete CDC/reverse-sync journal. Do not invent one during an incident. No paid replication service or replication slot is authorized.
7. If Neon also received writes, stop: two divergent authorities require a table-by-table conflict reconciliation using primary keys, business keys, provider operation IDs, timestamps and deletion evidence. Preserve both backups. Do not blindly overwrite or union rows. Escalate to manual reconciliation; RTO will extend.
8. Verify restored source DDL/head, exact per-table and tenant counts, critical deterministic hashes, FK/unique constraints, all sequence states, encrypted provider data and auth/session compatibility. Record target freeze boundary and source parity. Restore errors or missing data block activation.
9. Deploy the known-good compatible artifact with source URL only after operator sign-off. Secure target against old writers and verify source connectivity/TLS with updated bounded pool settings. Source TLS configuration differs from IP target and must independently verify its identity.
10. Reopen source writes, callbacks and exactly one worker in stages. Preserve webhook/job claim states and evaluate ambiguous sends/calls against provider receipts before replay. A copied database cannot undo an already placed call, sent message, billed evaluation or deleted recording. Never repeat external effects merely to repair a DB status.

If reverse restore cannot be authorized or proven safe, remain in maintenance and repair/forward recover the target. Report actual outage/data-risk status; do not claim a lossless rollback exists. An owner may explicitly accept a lossy RPO, but none is accepted by this audit.

## Required rehearsal and evidence before release

Use an existing approved isolated environment, without creating databases or altering Neon during audit. Rehearse frozen dump/restore, synthetic insert/update/delete, sequence advancement, auth/session preservation, callback retry and job claim reconciliation, including an ambiguous external outcome. Measure total freeze/transfer/verification/deployment time. If no isolated resource exists, use a controlled existing target pre-cutover window with later restore authorization; mark Neon reverse restoration untested until an approved rehearsal is possible. Do not describe a source-to-target initial restore as reverse rollback proof.

Relevant files: `app/main.py:51-55,97-129` (startup/workers), `app/db.py:124-169` (engines/pools), `app/saas/auth.py:22-27,102` (session writes), `app/webhooks.py:52-118` (intake/claims), `app/service.py:30,74-172,311-506` (side effects), `app/saas/intelligence.py:558-612` (claims/retries), `app/saas/training.py:207-217` (capacity locks), `app/migrate.py:23-39` and `migrations/versions/` (schema compatibility). Only future implementation should add the missing maintenance and worker controls.

Rollback acceptance: one verified authority; all acknowledged DB writes preserved up to the freeze boundary; callback backlog durably accounted for; no duplicate external effects; verified schema/data parity and sequences; successful smoke tests; bounded connections; documented actual RTO/RPO. Exit rollback readiness only after stable peak/rollout observation, successful current backup/restore evidence, application-owner sign-off and an explicit decision on continued source retention. Do not delete Neon as part of this audit.

**Decision: ADDITIONAL VERIFICATION REQUIRED**
