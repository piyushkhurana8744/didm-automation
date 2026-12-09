# PostgreSQL migration implementation plan

Date: 2026-12-03. Design only. This audit authorizes no code changes, migrations, environment updates, database creation or production writes. All steps below are future work requiring the appropriate implementation/cutover authorization.

## Architecture to preserve

Keep Next.js static frontend → same-origin FastAPI API → SQLAlchemy 2.1.4 → psycopg TCP → PostgreSQL 18. Keep existing schema, ORM, business rules, API contracts, encrypted data and identity/session behavior. No Neon SDK removal, Node database adapter, Edge rewrite or ORM replacement is required. Keep database `didm_automation_db`, runtime role `didm_automation_user` and IP endpoint port 5432. Do not introduce paid infrastructure. Any optional proxy or worker placement must fit approved owned capacity and avoid changes to unrelated services.

## Work packages and exact affected files

| Order | Proposed file/configuration change | Reason | Acceptance criteria |
|---|---|---|---|
| 1 | Deployment settings associated with `vercel.json` and actual Vercel project | Identify real runtime region, service placement, live instances, active aliases and cron/build hooks | Deployed commit and artifact versions recorded; hard fleet bound or isolated proxy design selected |
| 2 | `requirements.txt:4-5,12`, optionally a resolution lock generated during implementation | Current psycopg range permits deployment drift | Reproducible Python dependencies matching tested deployed libpq and CA support |
| 3 | `app/config.py:14-25,74,129-135`; `app/db.py:128-169` | Fail closed on missing/SQLite production URL, enforce TLS identity and bounded options, validate pool values | Explicit production mode/config validation; verify-full mandatory; system/public root trust; IP identity verified; safe sanitized errors |
| 4 | `app/db.py:136-169` | Add explicit connect/pool timeouts, chosen aggregate pool model, safe engine lifecycle | No fleet budget violation, double pool or stale engine after reinitialization |
| 5 | `app/main.py:51-55`; `app/server.py:4`; `app/migrate.py:23-30`; `.env.example:56` | Remove implicit DDL from production boot/build; explicit migration ownership | Import/build creates no DB connection; runtime MIGRATE_ON_START=false; schema mismatch fails readiness rather than running DDL |
| 6 | `app/main.py:97-129`; `app/config.py`; `app/webhooks.py:122-174` | Explicit worker ownership, reliable bounded job triggering and shutdown | One approved job owner; all schedules retained; previews cannot process live work; no orphaned pool |
| 7 | `app/service.py:30,74-172,246-506`; `app/saas/campaign_sync.py`; `app/saas/outbound.py`; `app/saas/intelligence.py:558-612`; `app/saas/training.py:207-217` | Cross-instance side-effect fencing and session-duration review | Duplicate concurrent invocation cannot dial/send/report twice; durable claims, timeout and ambiguous outcome handling preserved |
| 8 | `app/main.py` request entry and webhook handlers; `app/saas/api.py`; auth/router mounting in `app/saas/api.py:620-643`; admin/CLI execution controls | Full maintenance write gate, not just frontend downtime | No auth, webhook, admin, import, background or CLI writes during freeze; explicit non-success or durable external queue handling for callbacks |
| 9 | `app/saas/readiness.py:79-113`; shared DB failure handling in `app/db.py` and worker callers | Prevent auth/TLS reconnect storms and excessive probing | Nonretryable failures halt attempts fleet-wide through operational controls; transient retries bounded; readiness sanitized |
| 10 | `.env.example:17,115-116`; `docs/phase5_deployment.md`; `README.md`; `vercel.json` only if routing/worker design requires it | Document secure runtime values, cutover and owner responsibilities | Credentials excluded; production env change followed by controlled deployment; previews isolated |
| 11 | `render.yaml:1-17` and database provisioning stanza | Old blueprint creates a separate database and points at Render-generated URL | Mark historical/unsupported for this migration or make intentional DIDM-only adjustment in later work; never apply current blueprint |
| 12 | Targeted future tests in `tests/test_config_env.py`, `tests/test_production.py`, `tests/test_hardening.py`, `tests/test_automation.py`, `tests/test_training.py`, `tests/test_knowledge_schema.py` | Validate changed safety behavior and preserve contracts | Use noncreating harness for existing approved target; no production test fixture or migrations |

No schema revision is proposed. Leave `app/saas/models.py`, `migrations/versions/*.py`, frontend pages and frontend API contracts unchanged unless a separately diagnosed compatibility defect requires review. Do not silently amend pre-existing user changes in agents/training/settings/tests.

## Ordered execution after authorization

1. Collect read-only production inventory and sanitized baseline: deployment/region, job owners, provider callback behavior, target identity and settings, source revision/DDL, extensions, row counts and churn, target restoration timestamp. Identify all old deployments, local tools and admin scripts with write credentials.
2. Select the pooling architecture from POSTGRESQL_CONNECTION_POOLING_PLAN.md. Resolve whether an enforceable fleet cap exists. If a proxy is necessary, scope its endpoint, TLS, backend budget and operating ownership before installation; no shared LMS/CRM settings may be changed.
3. Implement connection/TLS/configuration validation and lifecycle changes; disable startup migrations on every environment that could reach real data. Add maintenance/worker controls and carefully scoped cross-instance claims before testing parallel serverless execution.
4. Package a preview artifact without production secrets or automatic jobs. Verify build logs show no DB connection or DDL. Do not set TEST_POSTGRES_URL: `tests/conftest.py:29-32` creates databases. Existing schema tests may migrate data; inspect each intended test before running against any existing database.
5. Run SQLite unit/regression tests using `DIDM_LOAD_DOTENV=false`, TEST_POSTGRES_URL unset, and test-specific temporary paths; these are behavioral tests, not PostgreSQL compatibility proof. Then run a specifically reviewed noncreating integration harness against an already authorized nonproduction environment. If none exists, defer target write tests to a maintenance window on the existing target before final restore; do not create a database.
6. Verify deployed TLS positives/negatives and role grants. Run synthetic writes in rollback-only transactions where possible; exercise commit-dependent flows using clearly identified synthetic fixtures only in an approved isolated target window. No phone, messaging, email, provider evaluation or storage-deletion side effects are allowed in previews. Mock/disable these endpoints independently; DRY_RUN alone is insufficient.
7. Execute final cutover checklist under a declared write freeze. An operator-controlled full restore to the **existing** DIDM target requires explicit later authorization. Do not merge newer source rows into the old target snapshot by naive INSERT/upsert; this misses deletes, FK dependencies, updates and sequence state.
8. Resume jobs in stages only after target identity, data parity, connections and rollback readiness pass. Preserve application encryption/signing keys and provider credentials securely; copying rows without the existing SARVAM_MCP_ENCRYPTION_KEY and other relevant signing/encryption keys can break stored provider integration behavior.

## Infrastructure verification gate

An authorized operator must provide sanitized evidence of PostgreSQL 18, IP TLS chain and renewal, non-TLS rejection, SCRAM, restricted DIDM-only grants, role connection limit 15, server max_connections 100, daily compressed backup scheduling and strict maximum seven-day retention, Fail2Ban, connection rate limiting, health monitoring, and a restoration test. Record timestamps, tested versions, responsible operator and outputs without secrets. Do not treat a previously restored initial dump as current restore verification or final data synchronization. Backup restoration evidence must include logical data/application checks, not only process exit status.

## Release criteria

All driver, pool and cutover acceptance criteria pass with recorded evidence; schemas/data match after freeze; no duplicate effects under claim/cutover tests; build/import performs no migration; role cannot DDL or access unrelated DBs; preview cannot execute production automations; rollback after target writes has a verified reverse-sync path or an explicitly accepted forward-recovery-only policy. Performance SLOs and freeze duration are agreed from a measured baseline. An unresolved architecture, TLS, data-integrity or worker-fencing gate blocks release.

**Decision: ADDITIONAL VERIFICATION REQUIRED**
