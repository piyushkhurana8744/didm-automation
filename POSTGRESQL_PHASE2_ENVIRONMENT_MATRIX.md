# Phase 2 environment matrix

Scope: repository implementation and local tests only, dated 2026-12-03 (Asia/Kolkata). No production connection, deployment, environment update, server database creation, restore, ownership SQL execution, paid service or unrelated infrastructure change occurred. Actual PostgreSQL and deployment verification remain pending. Test evidence is centralized in `POSTGRESQL_PHASE2_TEST_REPORT.md`; unresolved items are release gates, not successful runtime results.

The Docker runtime stage now sets DIDM_ENV=production, DIDM_LOAD_DOTENV=false, MIGRATE_ON_START=false and DIDM_EXECUTION_ROLE=web; the frontend build stage remains independent. No image build was run.

Source evidence: `app/config.py:14-27,57-87`, `app/db_runtime.py`, `app/main.py:51-76,130-195`, `.env.example`. Local config and preview tests are in `tests/test_postgresql_runtime.py`; production settings below are proposed values, not changes to any deployment.

| Variable | Development/local tests | Production web | Dedicated worker | Preview |
|---|---|---|---|---|
| DIDM_ENV | development / test | production mandatory on owned host | production | preview |
| VERCEL_ENV | normally absent | Hosting production signal takes precedence | absent on owned host | preview takes precedence; cannot opt into dev |
| DATABASE_URL | temporary/local SQLite supported | Explicit psycopg-compatible PostgreSQL URL; no SQLite fallback | same single authoritative DB | PG URLs rejected; business/API traffic disabled |
| DIDM_LOAD_DOTENV | existing opt-in default behavior; tests false | ignored; repository dotenv never loaded | ignored in production | ignored |
| MIGRATE_ON_START | legacy true default; local initialization retained | forcibly disabled by hosted startup | forcibly disabled in production | no initialization |
| DIDM_EXECUTION_ROLE | web default; explicit worker opt-in | web | worker | web; worker setting cannot override preview denial |
| DIDM_WORKER_ENABLED | false default | false; true still cannot make web a worker | true after approval | must remain false; preview blocks anyway |
| DIDM_WORKER_OWNER_ID | empty | empty | required stable nonsecret operator label | empty |
| DIDM_MAINTENANCE | false default, true to freeze | true during freeze | true during freeze plus stop/drain | fail-closed independently |
| DB_POOL_SIZE | default 2 for PostgreSQL | initial 2 | initial 2 | no PG access |
| DB_MAX_OVERFLOW | default 0; rejects negative/unbounded | 0 | 0 | no PG access |
| DB_POOL_TIMEOUT | default 5 seconds; valid 1–60 | 5 | 5 | no PG access |
| DB_CONNECT_TIMEOUT | default 5 seconds; valid 1–60; canonical override of URL value | 5 | 5 | no PG access |
| DB_POOL_RECYCLE | default 1800 seconds; valid 30–86400 | 1800 | 1800 | no PG access |
| DB_SSL_ROOT_CERT | system or existing CA file | system with validated libpq >=17, or maintained public-root file path | same trust contract | no PG access |
| PG* variables | rejected when building a PostgreSQL engine | must be absent; service/passfile/options cannot override URL | absent | no PG access |
| DIDM_MIGRATION_APPROVED | not needed for temp SQLite command | false/absent on web | false/absent on worker | absent |
| DIDM_VERIFY_HMAC_KEY | only manifest collection; >=32-char secret | never exposed in NEXT_PUBLIC or logs | inject only into separate approved verification process | absent |
| TEST_POSTGRES_URL | **unset** for safe tests | absent | absent | absent |

Pool size must be 1–12, overflow 0–11 and their sum <=12; this validates a single ordinary pool, not the fleet. Worker ownership and campaign coordination use explicit separate one-slot pools. Account for them as web<=3, worker<=4 at defaults. Changing a default does not update or prove topology limits. SQLite retains its existing local connection behavior and foreign-key enforcement; it is not a PostgreSQL load-test substitute.

TLS contract: gssencmode=disable is enforced to select TLS; production sslmode=verify-full, sslrootcert=system or maintained bundle, channel_binding=require, IP SAN matches host for the self-hosted target. Runtime role/database/IP:5432 restrictions apply to DIDM. Neon hostnames are still supported through psycopg with verify-full; legacy Neon require-only URL settings are upgraded to verify-full; weak self-hosted modes are rejected. Installed libpq validates forwarded options offline, but certificate and channel-binding compatibility must succeed in the deployed artifact before release. No rejectUnauthorized or TLS bypass is present.

Existing integration variables, cookie/session TTLs, PUBLIC_BASE_URL/PUBLIC_APP_URL, TRUST_PROXY_HEADERS, WEBHOOK_PROCESSING/WORKERS/MAX_ATTEMPTS, training, evaluator, storage, retention and automation settings retain their meanings. DRY_RUN and AUTO_DIAL_MINUTES=0 do not substitute for maintenance/worker controls. Keep existing application encryption/signing keys on approved web/worker processes, and never copy production credentials to preview. Same-origin API proxying/cookie flags require actual routing verification under architecture C.

For explicit production migration only: use a separate authorized login in DATABASE_URL, DIDM_ENV=production and DIDM_MIGRATION_APPROVED=true; the command SET LOCAL ROLE didm_automation_owner requires an already approved membership that runtime does not have. No migration login/password is created here. Acceptance: config tests pass, actual deployment variables/driver/trust match the approved contract and fleet budget is proven. Status: **IMPLEMENTED AND TESTED locally; deployed environment verification pending**.
