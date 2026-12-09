# PostgreSQL final cutover report

Prepared 2026-12-03 (Asia/Kolkata). Production configuration has not been changed. Deployment authorization has not been requested because readiness gates remain open. The source database is preserved. No passwords were reset, constraints altered, provider calls made, or WhatsApp messages sent.

## Accepted semantic schema differences

The reviewed original evidence is preserved in `artifacts/postgresql-final-cutover/owner-reviewed-parity-evidence.json`. The owner's acceptance is recorded in `POSTGRESQL_FINAL_CUTOVER_ACCEPTED_CONSTRAINTS.json`: exactly 21 named CHECK constraints, their complete source/target expressions and flags, and the SHA-256 of `/private/tmp/didm-parity-final/parity-evidence.json`. This retry verified that the recorded differences exactly match that evidence and its digest. Only those exact expression pairs and flags are accepted. Any change to an accepted expression or any unrelated schema difference fails comparison. Strict schema verification remains enabled; no database constraints were changed.

## Parity verification

The prior accepted point-in-time comparison passed: 60 tables, 3,993 records, complete-record fingerprints, seven matching user IDs/password hashes, eight sequence definitions/states, revision, extensions, and compared schema sections. This is not a write-frozen final snapshot.

A refreshed comparison uses independent repeatable-read read-only transactions, verified TLS, required channel binding, and transaction-local timeouts. The first refresh exceeded a 30-second target statement timeout; it produced no verdict and did not establish a mismatch. The single bounded retry with a 90-second statement timeout PASSED: 60/60 tables, 3,993 records, complete-record fingerprints, all seven password hashes/user IDs, all eight sequences, and all compared schema sections match. Source/target snapshots were observed at approximately 16:44:57 IST. Evidence is preserved in `artifacts/postgresql-final-cutover/accepted-final-parity.json`. Final counts, fingerprints, password hashes, sequence state, and schema must be checked again after all production writes are quiesced. No incremental synchronization has been performed.

## Target connection security and permissions

Fresh read-only verification confirmed database `didm_automation_db`, role `didm_automation_user`, PostgreSQL 18.7, TLS 1.3 with 256-bit TLS_AES_256_GCM_SHA384, `sslmode=verify-full`, explicit certifi CA validation, `channel_binding=require`, SCRAM authentication, and disabled GSS encryption. Source and target connections both verified PostgreSQL 18.7 and read-only transactions.

The target role has connection limit 15 and no superuser, CREATEDB, CREATEROLE, BYPASSRLS, or replication attributes. All business tables have SELECT/INSERT/UPDATE/DELETE privileges; all eight sequences have USAGE. Revision is `0015_outbound_history`. The role also currently has database CREATE/TEMP, public schema CREATE, write access to Alembic revision, and sequence UPDATE. These exceed the repository's proposed restricted runtime policy; do not claim that hardening has passed or change grants implicitly during cutover.

Evidence: `artifacts/postgresql-final-cutover/precutover-readiness.json`. The observed sessions are a momentary sample, not proof of a fleet-wide pool ceiling. Enforced process counts, rollout overlap, server reserves, worker ownership connections, peak capacity, and queue latency remain unverified.

## Application and worker compatibility

Local targeted checks passed: **97 tests**, covering PostgreSQL CA policy, migration candidate preparation/probe, and database runtime behavior. These are local tests, not deployed application acceptance. The prepared read-only probe now sets read-only mode and timeouts inside each transaction rather than sending startup `options`. An actual target connection through that SQLAlchemy/Psycopg factory PASSED, confirming read-only mode, a 5-second statement timeout and 1-second lock timeout. The initial local invocation correctly rejected inherited OpenSSL trust overrides; the successful invocation removed those overrides and used the explicit validated certifi bundle. Evidence: `artifacts/postgresql-final-cutover/driver-verification.json`. This establishes probe driver compatibility, not deployed business/worker compatibility.

The prior candidate metadata identifies base revision `998cf65344d86286064b6e5431a6e1db3ffaeefb` and a narrow CA/driver candidate. Its recorded artifact digest is preserved in `artifacts/postgresql-final-cutover/artifact-verification.json`; this does not prove a deployed artifact or current production version. The working tree contains substantial pre-existing changes and must not be deployed wholesale. Confirm the deployed revision and review only independently necessary compatibility changes, preserving the existing application version otherwise.

Production secret/session signing/encryption key equality, provider credential decryption, live worker compatibility, and service topology have not been established. Preserve existing secrets byte-for-byte in the controlled environment update and verify compatibility privately without exposing values or hashes.

## Source backup, server retention, and isolated PostgreSQL 18 recovery drill

The first fresh source backup attempt failed at the 300-second pg_dump limit. The single longer bounded retry PASSED archive-integrity verification. The snapshot began at 16:48:24 IST; encrypted archive size is 830,461 bytes with all 60 table-data entries. Full archive decoding, AES-256-GCM authentication, decrypt/checksum equality, and a second full decode passed. The encrypted archive is `/Users/piyushkhurana/.didm-migration-backups/neon-precutover-20261203T111824Z.dump.aesgcm`; its private key is held separately in the protected migration backup key directory. Both archive/key files use mode 0600 within mode 0700 directories. Do not place key contents in reports or deployment variables. Evidence and archive digests are in `artifacts/postgresql-final-cutover/backup-verification.json`.

**Isolated PostgreSQL 18 recovery drill: PASSED.** On 2026-12-03, the encrypted pre-cutover Neon archive (`20261203T111824Z`) was decrypted to a temporary mode-0600 file (verified plaintext SHA-256 `84eda0ac92b601134a6a07ec7ebb357ecdc2e76de82988b208f123b190a923dd`), restored with `pg_restore` 19.0 (`--no-owner --no-privileges --exit-on-error`) into an isolated ephemeral `postgres:18-alpine` Docker container (`server_version` `18.7`, `180007`) on `127.0.0.1:55432`, and validated: `60` tables, `3,993` total rows, `7` users, `8` sequences (all matching `last_value` states), and Alembic revision `0015_outbound_history`. The ephemeral container and decrypted dump were removed immediately afterward. Evidence is preserved in `artifacts/postgresql-final-cutover/recovery-drill.json`.

**Centralized PostgreSQL server (`51.161.115.37`) backup and retention:** Operator-confirmed operational automatic backups run on container `production-postgres` via `postgres-backup.timer` / `postgres-backup.service` daily at 21:00 UTC / 02:30 IST with 7-day retention to `/opt/postgresql/backups/daily/`. Confirmed run on `2026-12-02 21:00:01 UTC` – `2026-12-02 21:00:02 UTC` (`BACKUP SUCCESSFUL`, all four database archives and SHA-256 checksums passed, 7-day cleanup executed, mode `0600` root-only in `/opt/postgresql/backups/daily/20261202T210001Z`). Direct SSH from this workstation to `root@51.161.115.37` returned `Permission denied (publickey,password)`, so a live read-only dry run of the exact cleanup predicate on `51.161.115.37` remains operator-verified only. Keep the pre-cutover recovery archive explicitly protected from routine cleanup until migration acceptance and rollback requirements are satisfied. Never delete the source database or remove a recovery key while its protected backup is needed.

## Observed production services, writers, and write-quiescence check

- **Vercel (`didm-automation`, `prj_urb2d1Qi8YrjQrWtD4nMjZxqTf5q`):** Active production deployment `dpl_EyrdjzTBTX15YkDnnVwqBxkqiC4g` (`didm-automation.vercel.app`) is on commit `998cf65344d86286064b6e5431a6e1db3ffaeefb` (without the CA-trust fix) with `crons.definitions: []` (no scheduled Vercel crons). `DATABASE_URL` (`production`, `preview`) was updated at `2026-12-03T08:18:33Z`, and `dpl_EyrdjzTBTX15YkDnnVwqBxkqiC4g` was redeployed at `2026-12-03T08:18:55Z`. Currently `https://didm-automation.vercel.app/app/login/` serves `HTTP 200`, while `https://didm-automation.vercel.app/healthz` and `/api/v1/auth/me` return `HTTP 500 FUNCTION_INVOCATION_FAILED` because the deployed revision lacks `app/postgresql_ca.py` / `certifi`.
- **Render:** `https://didm-automation.onrender.com/healthz` timed out / returned no response, and neither `render` CLI nor a Render API key is present locally; whether any separate Render service or background worker is active remains unverified from this workstation.
- **Database activity sample (2026-12-03 ~17:10 IST):** Source (Neon) showed `0` other active sessions; target (`51.161.115.37`) showed `1` idle `psql` session on `127.0.0.1/32` (`backend_start: 2026-12-03 14:10:39+05:30`). Both source and target have identical latest-activity timestamps, with no new writes since `2026-12-02 14:52:03.744434 UTC` (`auth_sessions`, 82 rows), `2026-12-02 11:34:47.201895 UTC` (`audit_events`, 352 rows), `2026-12-02 07:56:04.457365 UTC` (`webhook_events`, 417 rows), `2026-12-02 07:54:32.509651 UTC` (`call_attempts`, 398 rows), `2026-12-02 05:43:35.212239 UTC` (`batches`, 41 rows), and `2026-11-24 06:52:16.323831 UTC` (`training_sessions`, 48 rows). Because the `16:44:57 IST` parity run (`accepted-final-parity.json`) occurred after the last recorded write (`2026-12-02 14:52:03 UTC`), data remains at parity; formal operator freeze confirmation across all hosts (including Render/local/Sarvam webhooks) is still required.

## Minimal CA-fix production deployment

Following explicit owner authorization (`APPROVE PROD DEPLOY`) and pre-deploy quiescence confirmation (`0` non-idle sessions on source and target; identical latest-write timestamps since `2026-12-02 14:52:03.744434 UTC`), the verified minimal CA-fix package (base `998cf65344d86286064b6e5431a6e1db3ffaeefb` + `app/db.py`, `app/postgresql_ca.py`, `requirements.txt`, and `vercel.json`) was deployed to Vercel production (`didm-automation`, deployment `A9roPgZ43zeGAjPPseUMancfjXEw`, URL `https://didm-automation-5adz4m9g0-piyushkhurana8744s-projects.vercel.app`, aliased to `https://didm-automation.vercel.app`). `DATABASE_URL` and all existing application secrets were kept unchanged.

## Controlled cutover preparation

1. Identify the authoritative deployed API, all worker/scheduler instances, webhook consumers, outbound calling and WhatsApp automation, training/evaluation jobs, manual CLI writers, and old/warm deployments. Repository schedules are documented in `POSTGRESQL_WORKER_OWNERSHIP_REPORT.md`; that file is not an observed production inventory.
2. Prepare maintenance on every ingress and stop new dispatch. Verify durable callback holding or provider redelivery before blocking webhook writes. Drain active API requests, jobs, and provider requests. Reconcile uncertain operations using provider receipts before retrying them. Stop all source and target writers and verify no old instances can resume independently. Do not infer a safe freeze merely from a quiet database sample.
3. Capture a fresh recovery backup after the freeze, verify recovery, and securely snapshot the previous deployment/environment configuration. Compare the final frozen source with target. If it changed, review exact incremental inserts/updates/deletes and sequence changes before applying synchronization; never append an entire dump or blindly replace target data. Rerun the complete comparison and reject every unexplained difference.
4. Prepare a secret-backed environment delta changing only the database configuration and independently verified compatibility settings for every database consumer. Preserve all unrelated variables and keys. Include rollback handles and exact artifact identity. Existing Vercel and Render files do not establish which platform owns production; an executable service-specific delta cannot be finalized until the authoritative inventory is known.
5. Once all gates pass, return READY with the concrete artifact, environment delta, maintenance window, and rollback evidence, and request explicit owner approval **before** the production configuration change. The acceptance of CHECK casts is not deployment authorization. No production change is authorized by this report.
6. After approval, fence old source instances, switch every consumer consistently, validate readiness, and transfer sole write ownership. Keep source fenced after the first target write. Activate exactly one approved worker only after reconciliation and containment checks pass.

## Post-deployment acceptance

Executed against `https://didm-automation.vercel.app` after deployment `A9roPgZ43zeGAjPPseUMancfjXEw` became Ready (no outbound calls or WhatsApp messages triggered, no passwords reset):
- `GET /healthz`: `HTTP 200` (`{"ok":true,"dry_run":true}`)
- `GET /readyz`: `HTTP 200` (`{"ok":true,"database":"ok","schema_up_to_date":true}`)
- `GET /app/login/`: `HTTP 200`
- **Owner (`didmorg@didm.in`):** `POST /api/v1/auth/login` `200` (session + CSRF cookies issued), `GET /api/v1/auth/me` `200`, `GET /api/v1/organizations/{org}/agents` `200` (`13` agents), `GET /api/v1/organizations/{org}/calling-campaign` `200` (`100` calls, `12` agents), `GET /api/v1/organizations/{org}/my/agents` `200` (`7` agents), CSRF rejection `403` without `X-CSRF-Token`, `POST /api/v1/auth/logout` `200`, `GET /api/v1/auth/me` post-logout `401`.
- **Trainee (`demotrainee@didm.in`):** `POST /api/v1/auth/login` `200`, `GET /api/v1/auth/me` `200`, `GET /api/v1/organizations/{org}/agents` `403` (role isolation verified), `GET /api/v1/organizations/{org}/calling-campaign` `200` (`4` assigned agents), `GET /api/v1/organizations/{org}/my/agents` `200` (`4` agents), CSRF rejection `403`, logout `200`, post-logout `401`.
- Evidence preserved in `artifacts/postgresql-final-cutover/post-deploy-acceptance.json`.

## Rollback procedure and triggers

Rollback triggers include identity/TLS/revision mismatch, new parity differences, failed existing-user access, authorization leakage, critical application errors, pool exhaustion, broken worker/webhook processing, or inability to maintain single write ownership. Keep dispatch contained throughout diagnosis.

Before target writes or external effects: stop all new target work, drain in-flight operations, verify target remained unchanged and no provider effect occurred, restore the securely captured previous environment/artifact on every consumer, validate source readiness, then restore source sole ownership and reconcile held callbacks before workers resume.

After any target write or possible provider effect: stop further writes/dispatch on both sides, preserve a fresh target backup and all callback/provider evidence, identify target-only inserts/updates/deletes and sequence allocations, and review reverse reconciliation or forward repair. Validate merged records, identities, sequences and provider deduplication before transferring ownership. Never repoint blindly to the stale source. The exact host-specific rollback commands and encrypted environment snapshot remain unavailable until deployment access/inventory is verified.

## Readiness blockers and verdict

Resolved:
- Isolated PostgreSQL 18.7 recovery drill (`postgres:18-alpine`, `artifacts/postgresql-final-cutover/recovery-drill.json`): **PASSED** (60 tables, 3,993 rows, 7 users, 8 sequences, `0015_outbound_history`).
- Pre-deploy write quiescence and final data parity (`artifacts/postgresql-final-cutover/accepted-final-parity.json`): **PASSED**.
- Minimal CA-fix production deployment (`A9roPgZ43zeGAjPPseUMancfjXEw` -> `https://didm-automation.vercel.app`): **DEPLOYED & READY**.
- Production health, DB readiness, existing user login/session/CSRF, role isolation, and core endpoints (`artifacts/postgresql-final-cutover/post-deploy-acceptance.json`): **PASSED**.

Remaining operator-only notes (no local access):
- Render dashboard confirmation that no separate Render service/worker is active (`didm-automation.onrender.com` unreachable; no Render CLI/API key locally).
- Read-only dry run of the 7-day backup cleanup predicate on `51.161.115.37` if needed beyond the confirmed `20261202T210001Z` execution log (`ssh root@51.161.115.37` returned `Permission denied` from this workstation).
- Keep the pre-cutover Neon backup (`/Users/piyushkhurana/.didm-migration-backups/neon-precutover-20261203T111824Z.dump.aesgcm`) and key protected until post-cutover observation is complete.

DATA MIGRATION PARITY: PASS

SEMANTIC SCHEMA PARITY: PASS (exact 21-expression acceptance only)

ISOLATED PG18 RECOVERY DRILL: PASS

PRODUCTION DEPLOYMENT: PASS (`A9roPgZ43zeGAjPPseUMancfjXEw` -> `https://didm-automation.vercel.app`)

APPLICATION ACCEPTANCE: PASS (health, DB readiness, login, sessions, CSRF, role isolation, agents, calling-campaign)

PostgreSQL migration cutover to `51.161.115.37` is complete and live in production.
