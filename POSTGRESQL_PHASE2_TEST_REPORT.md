# Phase 2 test report

Date: 2026-12-03 (Asia/Kolkata). Verification is local only. No live Neon/self-hosted PostgreSQL connection, server database creation, ownership SQL execution, deployment or actual provider delivery was performed. No code was committed or pushed.

## Baseline and preservation

The pre-change local suite completed **299 passed, 1 warning in 83.57 seconds**. There were no pre-existing test failures. Baseline command disabled dotenv and set TEST_POSTGRES_URL empty (the fixture treats it as disabled). The final commands actually unset that variable. Initial diffs were saved in `/tmp/didm-phase2-original.patch`.

Exact original diffs for `app/saas/agents.py`, `frontend/src/app/(app)/settings/page.tsx`, and `tests/test_training.py` were compared and remained identical. Every original training addition remains in `app/saas/training.py`; Phase 2 adds only the reviewed provider transaction-release block there. `git diff -- migrations/versions` is empty. No existing migration revision changed.

## Executed checks

| Check | Actual evidence | Classification |
|---|---|---|
| Existing baseline | 299 passed, 1 warning | Existing mocked integrations / SQLite behavior; not PostgreSQL |
| Existing regression after first error-classification fix | 299 passed, 1 warning, real network blocked | Existing mocked integrations / SQLite behavior |
| Focused runtime/config/operator-command/outbound/training run | 106 passed, 1 warning in 24.00 seconds | Unit, mocks and SQLite |
| Final focused new safety tests | 68 passed, 1 warning in 6.15 seconds | Unit, mocked integration and SQLite; no PostgreSQL |
| Final whole suite | **367 passed, 1 warning in 99.94 seconds**, exit 0 | Same local categories with socket denial |
| Python compileall | Passed on application/tooling/new test source | Syntax/import compilation only |
| git diff --check | Passed | Whitespace/conflict-marker check |
| Working-tree preservation | Original diffs/additions preserved as above | Repository inspection |
| Installed driver option parsing | Actual installed psycopg/libpq accepts forwarded TLS/channel-binding/connect/GSS controls without sockets | Offline driver API compatibility only |
| Ownership SQL / actual manifest collection SQL | Not executed on a PostgreSQL server | Runtime verification pending |
| Actual PostgreSQL integration | Not run | No runtime compatibility claim |
| Actual deployment/build/service topology | Not run/inspected live | No production readiness claim |

The final full-suite command is:

```sh
env -u TEST_POSTGRES_URL DIDM_LOAD_DOTENV=false DATABASE_URL=sqlite:///./didm.db .venv/bin/python -m pytest -p tests.no_network -q
```

The test harness uses temporary SQLite URLs; the explicit outer SQLite URL prevents inherited production defaults. `tests/no_network.py` denies real IPv4/IPv6 socket connect/connect_ex calls during test execution. Existing httpx/respx mock transports and fake storage/provider/mail objects remain available. Import isolation separately traps engine creation and psycopg/sqlite connects in a subprocess with a minimal environment. The PostgreSQL database-creating fixture was never enabled.

## Coverage with exact references

`tests/test_postgresql_runtime.py` contains the new cases:

- **Unit/offline driver checks:** missing/invalid production URLs, production SQLite rejection, psycopg scheme normalization and URL encoding; self-hosted exact database/role/IPv4/port; Neon legacy TLS mode secure upgrade; system/explicit CA options; forced TLS rather than GSS encryption; PG* override rejection; query allowlist/duplicates; pool bounds; hosting environment precedence; sensitive URL/log/exception redaction; manifest keyed hashing and format/section comparison.
- **Mocked integration checks:** real installed SQLAlchemy pool attributes without connecting; mocked psycopg auth/TLS/timeout failure and shared-circuit attempt suppression across engines; permanent/transient circuit behavior; bounded explicit read retry; mocked worker prerequisites/duplicate owner/backend loss; campaign advisory contention/reentrancy; preview startup isolation; web cannot start continuous worker; pool-exhaustion HTTP sanitization; operator migration approval/login gate; read-only manifest query flow and no record disclosure. PostgreSQL statements in these tests are inspected/mocked, not executed by PostgreSQL.
- **SQLite behavioral checks:** engine reuse/replacement/disposal and failed initialization preserving prior bind; direct SQL and post-flush commit maintenance rejection; all-business-route GET/POST/login/admin/webhook denial; background recheck; webhook persistence before accepted response and duplicate conditional claim prevention; failed persistence produces 503 without accepted; schema mismatch/readiness and open circuit fail closed. Existing agent/training/auth/tenant/automation/knowledge/recording/outbound regressions remain in the full suite.
- **Explicit migration execution:** `tests/test_config_env.py::test_migration_command_uses_process_database_override` executes `python -m app.migrate` only on a temporary local SQLite file. Existing schema tests also migrate temporary local SQLite fixtures. No PostgreSQL migration, new server database, production DDL or ownership SQL was executed.

## Intermediate failures and corrections

The first post-change regression run exposed five failures before maxfail stopped it: SQLite IntegrityError was being mislabeled as connection_lost, breaking expected business conflict handling. Error classification now preserves constraint/transaction errors. The subsequent unchanged 299-test regression passed.

An intermediate full run had one false positive in the pre-existing `test_training_secrets_not_logged`: the random fixture UUID contained the digits 9876. The captured log did not expose the webhook secret or an actual phone number. A later complete run passed without editing that existing test. This latent assertion flakiness is reported separately from implementation regressions.

New test development also caught a test expectation that incorrectly overrode VERCEL_ENV with an explicit test environment, and mock context-manager setup defects. Those fixtures were corrected; no failing tests are being hidden/skipped. Full reruns followed changes affecting production policy, migrations, transaction boundaries, cleanup and redaction.

One existing dependency warning remains: FastAPI/Starlette reports that using httpx with starlette.testclient is deprecated in favor of httpx2. It was present at baseline; this phase does not change the test transport dependency stack merely to suppress it.

## Limits and acceptance

These checks do not establish TLS chain/IP verification against the target, SCRAM/channel binding negotiation, PostgreSQL advisory exclusion/lock loss, least-privilege SQL correctness, real query/content/sequence semantics, process counts, network latency, certificate renewal, Fail2Ban, backup/restore or deployment auth/routing. Those require the separately authorized Phase 3 environment and the exact gates in `POSTGRESQL_PHASE3_RUNTIME_VERIFICATION_PLAN.md`.

Local acceptance requires the final whole suite to pass, no unexpected network call, preserved unrelated diffs, no migration revision changes, and no credential material in deliverables. Status: **IMPLEMENTED AND TESTED for local safety behavior; IMPLEMENTED BUT RUNTIME VERIFICATION PENDING for PostgreSQL/deployment behavior**.

## Final recorded result

The final confirmation run exited **0**: **367 passed, 1 warning in 99.94 seconds**. This includes all 299 existing tests plus 68 new parameterized test cases. TEST_POSTGRES_URL was unset, dotenv disabled and the real-network-denial plugin active. The last Python changes (production migration-setting enforcement and hashed engine-reuse identity) are included in this run. Dockerfile production defaults were reviewed statically; no image build was run. No PostgreSQL/deployment test was run. Final `git diff --check` passed.
