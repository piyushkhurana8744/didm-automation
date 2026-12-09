"""Offline/mocked/SQLite checks. No PostgreSQL runtime certification."""
import os
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import psycopg
import certifi
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import TimeoutError as PoolTimeout

from app import db
from app.config import Settings
from app.db_runtime import (Circuit, DatabaseConfigurationError, DatabaseUnavailable,
                            MaintenanceActive, PoolConfig, category, connection_policy,
                            environment, safe_read)
from app.main import create_app
from app.service import Automation
from app.worker_runtime import AutomationFence, WorkerOwner, protect_methods
from scripts.postgresql_verify import compare, digest

URL = "postgresql://didm_automation_user:p%40ss%2Fword@192.0.2.1:5432/didm_automation_db"


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch):
    for key in list(os.environ):
        if key.startswith(("PG", "DB_", "DIDM_", "VERCEL")) or key == "DATABASE_URL":
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("DIDM_LOAD_DOTENV", "false")
    from app.db_runtime import _circuits
    _circuits.clear()


def local_app(tmp_path, **options):
    s = Settings(database_url=f"sqlite:///{tmp_path / 'runtime.db'}", **options)
    s.dry_run = True
    s.admin_token = "local-admin"
    s.webhook_secret = "local-hook"
    s.webhook_processing = "queued"
    auto = Automation(s, None, None, None, None)
    return create_app(s, automation=auto, start_scheduler=False), s


@pytest.mark.parametrize("raw", ["", "sqlite:///x.db", "postgresql://u:p@/db", "mysql://u:p@host/db",
                                  URL + "?sslmode=require", URL + "?sslmode=disable",
                                  URL + "?options=-c%20search_path=evil", URL + "?channel_binding=disable",
                                  URL + "?sslmode=verify-full&sslmode=disable",
                                  URL.replace("192.0.2.1", "db.example"),
                                  URL.replace("5432", "6432"), URL.replace("didm_automation_user", "postgres")])
def test_production_rejects_invalid_config(raw):
    with pytest.raises(DatabaseConfigurationError) as error:
        connection_policy(raw, env="production")
    assert "p@ss" not in str(error.value)
    assert "postgresql://" not in str(error.value)


def test_normalization_encoding_and_actual_driver_options():
    parsed, args = connection_policy(URL, env="production")
    assert parsed.drivername == "postgresql+psycopg"
    assert parsed.password == "p@ss/word"
    assert args["sslmode"] == "verify-full" and args["sslrootcert"] == certifi.where()
    assert args["channel_binding"] == "require" and args["connect_timeout"] == "5"
    from sqlalchemy.dialects.postgresql.psycopg import PGDialect_psycopg
    _, forwarded = PGDialect_psycopg().create_connect_args(parsed)
    assert forwarded["host"] == "192.0.2.1"
    from psycopg.conninfo import conninfo_to_dict
    assert conninfo_to_dict("", **args)["channel_binding"] == "require"


@pytest.mark.parametrize("mode", ["require", "verify-full"])
def test_neon_transport_retained(mode):
    url, options = connection_policy(f"postgres://u:p@transition.example.neon.tech/neondb?sslmode={mode}", env="production")
    assert url.host.endswith("neon.tech") and options["sslmode"] == "verify-full"


def test_explicit_ca_bundle(tmp_path, monkeypatch):
    ca = tmp_path / "roots.pem"
    ca.write_text("test fixture, parsing does not validate a certificate")
    monkeypatch.setenv("DB_SSL_ROOT_CERT", str(ca))
    assert connection_policy(URL, env="production")[1]["sslrootcert"] == str(ca)
    ca.unlink()
    with pytest.raises(DatabaseConfigurationError):
        connection_policy(URL, env="production")


@pytest.mark.parametrize("key", ["PGHOST", "PGPASSWORD", "PGSERVICE", "PGOPTIONS", "PGSSLMODE", "PGPASSFILE"])
def test_libpq_overrides_rejected(monkeypatch, key):
    monkeypatch.setenv(key, "unexpected")
    with pytest.raises(DatabaseConfigurationError, match="override"):
        connection_policy(URL, env="production")


def test_hosting_signals_and_preview(monkeypatch):
    monkeypatch.setenv("DIDM_ENV", "development")
    monkeypatch.setenv("VERCEL_ENV", "production")
    assert environment() == "production"
    monkeypatch.setenv("VERCEL_ENV", "preview")
    with pytest.raises(DatabaseConfigurationError):
        connection_policy(URL, env="preview")
    assert connection_policy("sqlite:///:memory:", env="development")[0].drivername == "sqlite"


@pytest.mark.parametrize("key,value", [("DB_POOL_SIZE", "0"), ("DB_POOL_SIZE", "-1"),
    ("DB_MAX_OVERFLOW", "-1"), ("DB_MAX_OVERFLOW", "12"), ("DB_POOL_TIMEOUT", "0"),
    ("DB_CONNECT_TIMEOUT", "abc"), ("DB_POOL_RECYCLE", "0")])
def test_pool_validation(monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    with pytest.raises(DatabaseConfigurationError):
        PoolConfig.load()


def test_pool_configuration_no_connection(monkeypatch):
    monkeypatch.setenv("DIDM_ENV", "production")
    connect = Mock(side_effect=AssertionError("unexpected connection"))
    monkeypatch.setattr(psycopg, "connect", connect)
    engine = db.make_engine(URL)
    try:
        assert engine.pool.size() == 2
        assert engine.pool._max_overflow == 0
        assert engine.pool.timeout() == 5
        assert engine.pool._recycle == 1800
        assert engine.hide_parameters
        connect.assert_not_called()
    finally:
        engine.dispose()


def test_reinitialization_disposes_previous_engine(tmp_path, monkeypatch):
    first = db.init_db(f"sqlite:///{tmp_path/'first.db'}", migrate=False)
    close = Mock(wraps=first.dispose)
    monkeypatch.setattr(first, "dispose", close)
    second = db.init_db(f"sqlite:///{tmp_path/'second.db'}", migrate=False)
    close.assert_called_once()
    assert db.SessionLocal.kw["bind"] is second
    db.dispose_db(second)
    assert db._engine is None


def test_failed_init_preserves_existing_engine(tmp_path, monkeypatch):
    first = db.init_db(f"sqlite:///{tmp_path/'first.db'}", migrate=False)
    import app.migrate
    monkeypatch.setattr(app.migrate, "upgrade_head", Mock(side_effect=RuntimeError("fixture")))
    with pytest.raises(RuntimeError):
        db.init_db(f"sqlite:///{tmp_path/'second.db'}", migrate=True)
    assert db._engine is first
    db.dispose_db()


def test_production_init_cannot_migrate(monkeypatch):
    monkeypatch.setenv("DIDM_ENV", "production")
    monkeypatch.setenv("MIGRATE_ON_START", "true")
    assert Settings().migrate_on_start is False
    with pytest.raises(DatabaseConfigurationError, match="explicit operator"):
        db.init_db(URL, migrate=True)


def test_import_server_has_no_database_io():
    code = '''import sqlite3, psycopg
from unittest.mock import MagicMock, Mock
sqlite3.connect=Mock(side_effect=AssertionError("sqlite connection"))
psycopg.connect=Mock(side_effect=AssertionError("postgres connection"))
import app.db
app.db.make_engine=Mock(side_effect=AssertionError("engine creation"))
import app.server
assert app.db._engine is None
print("isolated")'''
    env = {"PATH": os.environ["PATH"], "DIDM_LOAD_DOTENV": "false", "DIDM_ENV": "production"}
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "isolated"


@pytest.mark.parametrize("error,kind", [(psycopg.errors.InvalidPassword("secret fixture"), "authentication"),
    (psycopg.OperationalError("SSL certificate verify failed"), "tls"),
    (psycopg.OperationalError("connection timed out"), "connection_timeout")])
def test_connect_failure_is_sanitized_and_circuit_suppresses_retry(monkeypatch, error, kind):
    monkeypatch.setenv("DIDM_ENV", "production")
    connect = Mock(side_effect=error)
    monkeypatch.setattr(psycopg, "connect", connect)
    engine = db.make_engine(URL)
    try:
        for _ in range(2):
            with pytest.raises(DatabaseUnavailable) as exc:
                engine.connect()
            assert exc.value.category == kind
            assert "secret fixture" not in str(exc.value)
        assert connect.call_count == 1
    finally:
        engine.dispose()


def test_safe_read_retries_only_explicit_safe_transient_work():
    operation = Mock(side_effect=[DatabaseUnavailable("connection_lost"), "ok"])
    assert safe_read(operation, sleep=Mock()) == "ok"
    assert operation.call_count == 2
    for kind in ("authentication", "tls", "transaction", "pool_exhausted"):
        operation = Mock(side_effect=DatabaseUnavailable(kind))
        with pytest.raises(DatabaseUnavailable):
            safe_read(operation, sleep=Mock())
        assert operation.call_count == 1


def test_circuit_permanent_and_bounded_transient():
    now = [0]
    circuit = Circuit(clock=lambda: now[0])
    circuit.fail("connection_lost")
    with pytest.raises(DatabaseUnavailable):
        circuit.check()
    now[0] = 6
    circuit.check()
    circuit.fail("authentication")
    now[0] = 10**9
    with pytest.raises(DatabaseUnavailable):
        circuit.check()


def test_maintenance_blocks_all_business_paths_and_db(tmp_path):
    app, settings = local_app(tmp_path)
    settings.maintenance = True
    client = TestClient(app)
    for method, path in [("get", "/api/v1/me"), ("post", "/api/v1/auth/login"),
                         ("post", "/webhooks/sarvam/local-hook"), ("get", "/admin/readiness")]:
        assert getattr(client, method)(path).status_code == 503
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 503
    with db.SessionLocal() as session, pytest.raises(MaintenanceActive):
        session.execute(text("SELECT 1"))
    with pytest.raises(MaintenanceActive):
        app.state.automation.fill_slots()
    with pytest.raises(MaintenanceActive):
        app.state.outbound_history.run()


def test_background_rechecks_maintenance_at_execution():
    service = SimpleNamespace(run=Mock())
    settings = Settings()
    original = service.run
    protect_methods(service, settings, ["run"])
    settings.maintenance = True
    with pytest.raises(MaintenanceActive):
        service.run()
    original.assert_not_called()


def test_preview_denies_live_requests_and_database_startup(tmp_path, monkeypatch):
    settings = Settings(database_url=URL, runtime_environment="preview", execution_role="worker", worker_enabled=True)
    app = create_app(settings, automation=Automation(settings, None, None, None, None))
    monkeypatch.setattr(db, "init_db", Mock(side_effect=AssertionError("preview DB initialization")))
    with TestClient(app) as client:
        assert client.post("/webhooks/sarvam/anything").status_code == 503
        assert client.get("/readyz").status_code == 503
        assert client.get("/healthz").status_code == 200


def test_web_role_never_starts_worker(tmp_path, monkeypatch):
    app, settings = local_app(tmp_path, worker_enabled=True)
    acquire = Mock(side_effect=AssertionError("web cannot own worker"))
    monkeypatch.setattr(WorkerOwner, "acquire", acquire)
    with TestClient(app):
        pass
    acquire.assert_not_called()


def test_worker_requires_explicit_approval():
    with pytest.raises(DatabaseConfigurationError):
        WorkerOwner(Settings()).acquire()


def test_worker_advisory_ownership_and_loss(monkeypatch):
    settings = Settings(database_url=URL, execution_role="worker", worker_enabled=True, worker_owner_id="test-owner")
    connection = Mock(invalidated=False)
    connection.dialect.name = "postgresql"
    connection.scalar.side_effect = [True, 42, 42, 99]
    engine = Mock()
    engine.connect.return_value = connection
    monkeypatch.setattr(db, "make_engine", Mock(return_value=engine))
    owner = WorkerOwner(settings)
    owner.acquire()
    owner.check()
    with pytest.raises(MaintenanceActive):
        owner.check()
    assert owner.lost
    with pytest.raises(MaintenanceActive):
        owner.check()
    owner.close()
    engine.dispose.assert_called_once()


def test_duplicate_worker_denied(monkeypatch):
    s = Settings(database_url=URL, execution_role="worker", worker_enabled=True, worker_owner_id="test-owner")
    connection = Mock()
    connection.dialect.name = "postgresql"
    connection.scalar.return_value = False
    engine = Mock()
    engine.connect.return_value = connection
    monkeypatch.setattr(db, "make_engine", Mock(return_value=engine))
    with pytest.raises(DatabaseConfigurationError, match="Another"):
        WorkerOwner(s).acquire()
    engine.dispose.assert_called_once()


def test_campaign_fence_denies_concurrent_execution(monkeypatch):
    engine = MagicMock()
    connection = engine.begin.return_value.__enter__.return_value
    connection.scalar.return_value = False
    monkeypatch.setattr(db, "make_engine", Mock(return_value=engine))
    fence = AutomationFence(Settings(database_url=URL))
    action = Mock()
    with pytest.raises(MaintenanceActive):
        fence.wrap(action)()
    action.assert_not_called()
    fence.close()


def test_webhook_failed_persistence_is_not_accepted(tmp_path, monkeypatch):
    app, settings = local_app(tmp_path)
    monkeypatch.setattr(app.state.webhooks, "record", Mock(side_effect=DatabaseUnavailable("pool_exhausted")))
    response = TestClient(app).post("/webhooks/sarvam/local-hook", json={"attempt_id": "local"})
    assert response.status_code == 503 and "accepted" not in response.json()


def test_webhook_acceptance_and_duplicate_claim(tmp_path):
    app, settings = local_app(tmp_path)
    response = TestClient(app).post("/webhooks/sarvam/local-hook", json={"attempt_id": "local"})
    assert response.status_code == 200 and response.json()["accepted"]
    event_id = response.json()["event_id"]
    with db.SessionLocal() as session:
        assert session.get(db.WebhookEvent, event_id).status == "pending"
    assert app.state.webhooks._claim(event_id)
    assert not app.state.webhooks._claim(event_id)


def test_pool_exhaustion_handler_sanitizes(tmp_path):
    app, _ = local_app(tmp_path)
    @app.get("/test-pool-error")
    def exhaust():
        raise PoolTimeout("secret fixture")
    response = TestClient(app).get("/test-pool-error")
    assert response.status_code == 503
    assert response.json()["code"] == "pool_exhausted"
    assert "secret fixture" not in response.text


def test_schema_mismatch_readiness_fails(tmp_path):
    app, _ = local_app(tmp_path, migrate_on_start=False)
    assert TestClient(app).get("/readyz").status_code == 503


def test_manifest_comparison_and_secret_hmac():
    source = {key: {} for key in ("format", "schema", "tables", "sequences", "extensions", "revision", "key_id")}
    source["format"] = 1
    target = {**source, "identity": {"database": "different legitimate name"}}
    assert compare(source, target) == []
    target["tables"] = {"public.users": {"count": 2}}
    assert compare(source, target) == ["tables"]
    assert digest(b"a" * 32, "secret") != digest(b"b" * 32, "secret")


def test_url_log_redaction():
    from app.security import redact
    assert "p%40ss" not in redact(URL)
    assert "secret" not in redact("password='secret'")


def test_connection_circuit_shared_between_pools(monkeypatch):
    monkeypatch.setenv("DIDM_ENV", "production")
    connector = Mock(side_effect=psycopg.errors.InvalidPassword("secret"))
    monkeypatch.setattr(psycopg, "connect", connector)
    engines = [db.make_engine(URL), db.make_engine(URL)]
    try:
        for engine in engines:
            with pytest.raises(DatabaseUnavailable):
                engine.connect()
        assert connector.call_count == 1
    finally:
        for engine in engines:
            engine.dispose()


def test_commit_rechecks_maintenance_after_flush(tmp_path):
    engine = db.make_engine(f"sqlite:///{tmp_path/'commit.db'}")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE local_fixture (id integer)"))
    connection = engine.connect()
    transaction = connection.begin()
    connection.execute(text("INSERT INTO local_fixture VALUES (1)"))
    import app.db_runtime as runtime
    from unittest.mock import patch
    with patch.dict(os.environ, {"DIDM_MAINTENANCE": "true"}):
        with pytest.raises(MaintenanceActive):
            transaction.commit()
    connection.close()
    engine.dispose()


def test_engine_reuse_does_not_allocate_another_pool(tmp_path):
    url = f"sqlite:///{tmp_path/'reuse.db'}"
    first = db.init_db(url, migrate=False)
    assert db.init_db(url, migrate=False) is first
    db.dispose_db()


def test_sqlite_integrity_error_not_misclassified():
    import sqlite3
    assert category(sqlite3.IntegrityError("unique fixture")) == "transaction"


def test_missing_production_database_fails_startup_without_network(monkeypatch):
    monkeypatch.setenv("DIDM_ENV", "production")
    s = Settings()
    app = create_app(s, automation=Automation(s, None, None, None, None))
    with pytest.raises(DatabaseConfigurationError):
        with TestClient(app):
            pass


def test_readiness_does_not_probe_open_auth_circuit(tmp_path):
    app, _ = local_app(tmp_path)
    db._engine._didm_circuit.fail("authentication")
    with pytest.raises(DatabaseUnavailable):
        db._engine._didm_circuit.check()
    response = TestClient(app).get("/readyz")
    assert response.status_code == 503


def test_operator_gate_rejects_runtime_login_and_missing_approval(monkeypatch):
    from app.migrate import operator_engine
    monkeypatch.setenv("DIDM_ENV", "production")
    with pytest.raises(DatabaseConfigurationError, match="approval"):
        operator_engine(URL)
    monkeypatch.setenv("DIDM_MIGRATION_APPROVED", "true")
    with pytest.raises(DatabaseConfigurationError, match="separate"):
        operator_engine(URL)
    operator_url = URL.replace("didm_automation_user", "reviewed_migrator")
    engine, owner_role = operator_engine(operator_url)
    assert owner_role
    engine.dispose()


def test_manifest_compare_cli_has_no_network(tmp_path, capsys):
    from scripts.postgresql_verify import main
    import json
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    data = {key: {} for key in ("format", "schema", "tables", "sequences", "extensions", "revision", "key_id")}
    data["format"] = 1
    first.write_text(json.dumps(data))
    second.write_text(json.dumps(data))
    assert main(["compare", str(first), str(second)]) == 0
    assert '"matching": true' in capsys.readouterr().out


def test_campaign_fence_reentrant_call_does_not_take_second_connection(monkeypatch):
    engine = MagicMock()
    engine.begin.return_value.__enter__.return_value.scalar.return_value = True
    factory = Mock(return_value=engine)
    monkeypatch.setattr(db, "make_engine", factory)
    fence = AutomationFence(Settings(database_url=URL))
    nested = fence.wrap(lambda: "ok")
    assert fence.wrap(nested)() == "ok"
    assert engine.begin.call_count == 1
    fence.close()


def test_non_neon_production_database_must_be_exact_target():
    with pytest.raises(DatabaseConfigurationError):
        connection_policy(URL.replace("didm_automation_db", "wrong_database"), env="production")


def test_manifest_collector_readonly_mocked_and_no_record_disclosure():
    from scripts.postgresql_verify import collect
    import json
    class Result:
        def __init__(self, rows):
            self.rows = rows
        def __iter__(self):
            return iter(self.rows)
        def one(self):
            return self.rows[0]
        def all(self):
            return self.rows
        def scalars(self):
            return [row[0] for row in self.rows]
        def close(self):
            pass
    engine = MagicMock()
    raw_connection = engine.connect.return_value
    raw_connection.execution_options.return_value = raw_connection
    connection = raw_connection.__enter__.return_value
    connection.execution_options.return_value = connection
    connection.dialect.identifier_preparer.quote.side_effect = lambda name: '"'+name+'"'
    queries = []
    def execute(statement):
        sql = str(statement)
        queries.append(sql)
        assert sql.lstrip().startswith(("SELECT", "SET LOCAL"))
        if "current_database()" in sql:
            return Result([("didm_automation_db", "didm_automation_user", "180006")])
        if "version_num FROM" in sql:
            return Result([("0015_outbound_history",)])
        if "extname, extversion" in sql:
            return Result([("plpgsql", "1.0")])
        if "NOT c.relispartition" in sql:
            return Result([("public", "users")])
        if "to_jsonb(t)::text FROM" in sql:
            return Result([('{"id":1,"organization_id":"private-tenant","password_hash":"secret-hash"}',)])
        if "FROM pg_sequences" in sql:
            return Result([("public", "users_id_seq", 1, 1, 1000, 1, False, 1)])
        if "SELECT last_value,is_called" in sql:
            return Result([(1, True)])
        return Result([])
    connection.execute.side_effect = execute
    first = collect(engine, b"k"*32, expected_database="didm_automation_db", expected_user="didm_automation_user")
    assert first["tables"]["public.users"]["count"] == 1
    assert first["sequences"]["public.users_id_seq"]["state"] == [1, True]
    assert len(first["schema"]) == 8
    assert "secret-hash" not in json.dumps(first)
    assert "private-tenant" not in json.dumps(first)
    raw_connection.execution_options.assert_any_call(isolation_level="REPEATABLE READ", postgresql_readonly=True)
    with pytest.raises(ValueError, match="identity"):
        collect(engine, b"k"*32, expected_database="wrong", expected_user="didm_automation_user")


def test_manifest_missing_fields_or_wrong_format_does_not_pass():
    assert compare({}, {}) == ["format"]
    assert "tables" in compare({"format": 1}, {"format": 1})


def test_tls_cannot_be_replaced_by_gss_encryption():
    _, options = connection_policy(URL, env="production")
    assert options["gssencmode"] == "disable"
    with pytest.raises(DatabaseConfigurationError):
        connection_policy(URL + "?gssencmode=prefer", env="production")


def test_exception_log_redacts_database_url():
    import logging
    from app.security import RedactSecretsFilter
    try:
        raise RuntimeError(URL)
    except RuntimeError:
        record = logging.LogRecord("local-fixture", logging.ERROR, "fixture", 1, "failed", (), sys.exc_info())
    RedactSecretsFilter().filter(record)
    assert "p%40ss" not in record.exc_text
    assert "[REDACTED_DATABASE_URL]" in record.exc_text
