"""Phase 3A offline/mocked checks only. No databases, migrations or providers."""
import json
import os
import stat
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import psycopg
import certifi
import pytest

from scripts import postgresql_runtime_verify as runtime
from app.db_runtime import DatabaseConfigurationError

# Deliberately unrelated public IP fixture. Every connection is mocked/socket-blocked.
FIXTURE_IP = "1.1.1.1"


@pytest.fixture(autouse=True)
def no_inherited_target(monkeypatch):
    for key in list(os.environ):
        if key.startswith(("PG", "DIDM_VERIFY_", "DB_", "VERCEL")) or key in {
            "DATABASE_URL", "SSL_CERT_FILE", "SSL_CERT_DIR", "OPENSSL_CONF"}:
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("DIDM_LOAD_DOTENV", "false")


def test_default_mode_offline_never_reads_database_url(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "postgresql://private-password@historical-neon.invalid/neondb")
    connector = Mock(side_effect=AssertionError("No real connection"))
    monkeypatch.setattr(psycopg, "connect", connector)
    assert runtime.main([]) == 0
    evidence = json.loads(capsys.readouterr().out)
    assert evidence["runtime"]["classification"] == "NOT EXECUTED"
    assert "private-password" not in json.dumps(evidence)
    connector.assert_not_called()


def test_execute_without_secure_target_is_blocked(monkeypatch, capsys):
    connector = Mock(side_effect=AssertionError("No guessed target"))
    monkeypatch.setattr(psycopg, "connect", connector)
    assert runtime.main(["--execute", "--confirm-target"]) == 2
    assert json.loads(capsys.readouterr().out)["runtime"]["classification"] == "BLOCKED"
    connector.assert_not_called()


def test_missing_confirmation_makes_no_attempt(monkeypatch, capsys):
    connector = Mock(side_effect=AssertionError("No confirmation"))
    monkeypatch.setattr(psycopg, "connect", connector)
    monkeypatch.setenv("DIDM_VERIFY_HOST", FIXTURE_IP)
    monkeypatch.setenv("DIDM_VERIFY_PASSWORD", "unit-secret")
    assert runtime.main(["--execute"]) == 1
    assert "unit-secret" not in capsys.readouterr().out
    connector.assert_not_called()


@pytest.mark.parametrize("host", ["", "example.neon.tech", "127.0.0.1", "192.0.2.1", "::1", "host:5432"])
def test_only_confirmed_public_ipv4(host):
    with pytest.raises((ValueError, DatabaseConfigurationError)):
        runtime.prepare(host, "unit-secret")


def test_actual_libpq_option_forwarding_is_verified_offline():
    parsed, args = runtime.prepare(FIXTURE_IP, "p@ss/encoded")
    assert parsed.password == "p@ss/encoded"
    assert parsed.database == runtime.DB and parsed.username == runtime.ROLE
    assert args["sslmode"] == "verify-full"
    assert args["channel_binding"] == "require"
    assert args["gssencmode"] == "disable"
    assert args["connect_timeout"] == "10"
    assert args["require_auth"] == "scram-sha-256"
    assert "default_transaction_read_only=on" in args["options"]
    assert "transaction_timeout=60000" in args["options"]
    assert "search_path=pg_catalog" in args["options"]


@pytest.mark.parametrize("key", ["PGPASSWORD", "PGSERVICE", "PGOPTIONS", "SSL_CERT_FILE", "OPENSSL_CONF"])
def test_implicit_overrides_rejected(monkeypatch, key):
    monkeypatch.setenv(key, "unapproved")
    with pytest.raises(DatabaseConfigurationError):
        runtime.prepare(FIXTURE_IP, "unit-secret")


def test_conflicting_ca_policy_rejected(monkeypatch):
    monkeypatch.setenv("DB_SSL_ROOT_CERT", "/unapproved/path")
    with pytest.raises(DatabaseConfigurationError, match="Conflicting"):
        runtime.prepare(FIXTURE_IP, "unit-secret")


def test_output_exclusive_and_private(tmp_path):
    output = tmp_path / "evidence.json"
    assert runtime.main(["--output", str(output)]) == 0
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    original = output.read_bytes()
    assert runtime.main(["--output", str(output)]) == 1
    assert output.read_bytes() == original


def test_import_does_not_import_full_application_or_connect():
    code = '''import sys,psycopg
from unittest.mock import Mock
psycopg.connect=Mock(side_effect=AssertionError("No socket"))
import scripts.postgresql_runtime_verify
assert not any(m in sys.modules for m in ("app.config","app.main","app.server","app.worker","app.db"))
psycopg.connect.assert_not_called()
print("isolated")'''
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                            env={"PATH": os.environ["PATH"], "DIDM_LOAD_DOTENV": "false"})
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "isolated"


@pytest.mark.parametrize("error", [psycopg.errors.InvalidPassword("private-password"),
                                  psycopg.OperationalError("SSL certificate private-password")])
def test_single_attempt_no_auth_or_tls_retry(monkeypatch, error):
    connector = Mock(side_effect=error)
    monkeypatch.setattr(psycopg, "connect", connector)
    engine = MagicMock()
    def builder(url, **kwargs):
        engine.connect.side_effect = kwargs["creator"]
        assert kwargs["poolclass"] is runtime.NullPool
        assert kwargs["pool_pre_ping"] is False
        return engine
    monkeypatch.setattr(runtime, "create_engine", builder)
    with pytest.raises(type(error)):
        runtime.verify(FIXTURE_IP, "unit-secret")
    connector.assert_called_once()
    engine.dispose.assert_called_once()


def test_failure_output_never_formats_secret_exception(monkeypatch, capsys):
    monkeypatch.setenv("DIDM_VERIFY_HOST", FIXTURE_IP)
    monkeypatch.setenv("DIDM_VERIFY_PASSWORD", "unit-secret")
    monkeypatch.setattr(runtime, "verify", Mock(side_effect=RuntimeError("postgresql://private-password@host/db")))
    assert runtime.main(["--execute", "--confirm-target"]) == 1
    output = capsys.readouterr().out
    assert "unit-secret" not in output and "private-password" not in output
    assert json.loads(output)["runtime"]["classification"] == "FAILED"


def test_success_cleanup_on_single_connection(monkeypatch):
    raw = SimpleNamespace(pgconn=SimpleNamespace(ssl_in_use=True), closed=False)
    raw.close = Mock(side_effect=lambda: setattr(raw, "closed", True))
    connector = Mock(return_value=raw)
    monkeypatch.setattr(psycopg, "connect", connector)
    engine = MagicMock()
    def builder(url, **kwargs):
        kwargs["creator"]()
        return engine
    monkeypatch.setattr(runtime, "create_engine", builder)
    monkeypatch.setattr(runtime, "inspect_connection", Mock(return_value={"checks": {}, "tls": {}}))
    output = runtime.verify(FIXTURE_IP, "unit-secret")
    assert raw.read_only is True
    assert raw.isolation_level is psycopg.IsolationLevel.REPEATABLE_READ
    assert output["connection_attempts"] == 1
    assert output["cleanup"]["all_client_connections_closed"] is True
    connector.assert_called_once()
    engine.dispose.assert_called_once()


def catalog_connection(identity=None, ssl_enabled=True):
    identity = identity or dict(database=runtime.DB, role=runtime.ROLE, server_version_num=180006,
                               server_version="18.6", transaction_read_only="on",
                               transaction_isolation="repeatable read", server_address=FIXTURE_IP, server_port=5432)
    connection = MagicMock()
    samples = {name: [] for name in runtime.CATALOGS}
    samples["database"] = [dict(owner=runtime.ROLE, effective_owner=True, can_create_schema=True)]
    samples["role"] = [dict(rolconnlimit=15, rolsuper=False, rolcreatedb=False,
                            rolcreaterole=False, rolreplication=False, rolbypassrls=False)]
    samples["capacity"] = [dict(max_connections=100)]
    def execute(statement):
        sql = str(statement)
        assert sql.lstrip().startswith("SELECT")
        result = MagicMock()
        rows = []
        if "server_version_num" in sql:
            rows = [identity]
        elif "FROM pg_stat_ssl" in sql:
            rows = [dict(ssl=ssl_enabled, version="TLSv1.3", cipher="mock-cipher", bits=256)]
        elif "to_regclass" in sql:
            rows = [dict(present=True)]
        elif "SELECT version_num" in sql:
            rows = [dict(version_num=runtime.HEAD)]
        else:
            for name, query in runtime.CATALOGS.items():
                if sql == query + f" LIMIT {runtime.LIMIT + 1}":
                    rows = samples[name]
                    break
        result.mappings.return_value.fetchmany.return_value = rows
        return result
    connection.execute.side_effect = execute
    return connection, samples


def test_catalog_owner_gap_is_failed_not_hidden():
    conn, _ = catalog_connection()
    output = runtime.inspect_connection(conn, SimpleNamespace(pgconn=SimpleNamespace(ssl_in_use=True)), FIXTURE_IP)
    assert output["security_gaps"]["runtime_database_owner"] is True
    assert output["checks"]["runtime_ownership_removed"] == "FAILED"
    assert output["checks"]["alembic_head"] == "PASS — ACTUAL RUNTIME EVIDENCE"  # simulated fixture only
    assert output["checks"]["content_scan"] == "NOT EXECUTED"


def test_tls_not_in_use_fails_closed():
    conn, _ = catalog_connection(ssl_enabled=False)
    with pytest.raises(RuntimeError, match="TLS"):
        runtime.inspect_connection(conn, SimpleNamespace(pgconn=SimpleNamespace(ssl_in_use=False)), FIXTURE_IP)


def test_wrong_identity_stops_before_catalog_reads():
    conn, _ = catalog_connection(dict(database="wrong", role=runtime.ROLE, server_version_num=180006))
    with pytest.raises(RuntimeError, match="identity"):
        runtime.inspect_connection(conn, SimpleNamespace(), FIXTURE_IP)
    assert conn.execute.call_count == 1


def test_query_deadline_stops_without_execution():
    conn = MagicMock()
    ticks = iter([0, 0, 61])
    with pytest.raises(TimeoutError):
        runtime.inspect_connection(conn, SimpleNamespace(), FIXTURE_IP, clock=lambda: next(ticks))
    conn.execute.assert_not_called()


def test_manifest_cli_requires_separate_full_scan_acknowledgment(tmp_path):
    from scripts.postgresql_verify import main
    with pytest.raises(SystemExit) as exc:
        main(["collect", "--allow-existing-readonly", "--expected-database", runtime.DB,
              "--expected-user", runtime.ROLE, "--output", str(tmp_path / "never-written.json")])
    assert exc.value.code == 2
    assert not (tmp_path / "never-written.json").exists()


def test_manifest_bounds_precede_any_database_connection():
    from scripts.postgresql_verify import collect
    engine = MagicMock()
    with pytest.raises(ValueError):
        collect(engine, b"short", expected_database=runtime.DB, expected_user=runtime.ROLE)
    with pytest.raises(ValueError):
        collect(engine, b"x"*32, expected_database=runtime.DB, expected_user=runtime.ROLE, max_rows_per_table=100001)
    engine.connect.assert_not_called()


def test_statement_catalog_limit_fails_without_truncated_pass():
    connection = MagicMock()
    connection.execute.return_value.mappings.return_value.fetchmany.return_value = [{}] * (runtime.LIMIT + 1)
    with pytest.raises(RuntimeError, match="limit"):
        runtime.inspect_connection(connection, SimpleNamespace(), FIXTURE_IP)


def test_manifest_scans_have_timeout_and_row_budget_in_mock():
    from scripts.postgresql_verify import collect
    class Rows:
        def __init__(self, rows): self.rows=rows
        def __iter__(self): return iter(self.rows)
        def one(self): return self.rows[0]
        def scalars(self): return [r[0] for r in self.rows]
        def all(self): return self.rows
        def close(self): pass
    engine = MagicMock()
    raw_connection = engine.connect.return_value
    raw_connection.execution_options.return_value = raw_connection
    connection = raw_connection.__enter__.return_value
    connection.execution_options.return_value = connection
    connection.dialect.identifier_preparer.quote.side_effect = lambda name: '"'+name+'"'
    queries = []
    def execute(statement):
        query=str(statement)
        queries.append(query)
        assert query.lstrip().startswith(("SET LOCAL", "SELECT"))
        if "current_database()" in query: return Rows([(runtime.DB,runtime.ROLE,"180006")])
        if "version_num FROM" in query: return Rows([(runtime.HEAD,)])
        if "NOT c.relispartition" in query: return Rows([("public","users")])
        if "to_jsonb(t)::text FROM" in query:
            return Rows([('{"id":1,"password_hash":"never emit"}',),('{"id":2}',)])
        return Rows([])
    connection.execute.side_effect = execute
    with pytest.raises(RuntimeError, match="row budget"):
        collect(engine,b"k"*32,expected_database=runtime.DB,expected_user=runtime.ROLE,max_rows_per_table=1)
    assert any("statement_timeout = '5s'" in q for q in queries)
    assert any("transaction_timeout = '60s'" in q for q in queries)
    assert any("work_mem = '4MB'" in q for q in queries)
    raw_connection.execution_options.assert_any_call(isolation_level="REPEATABLE READ",postgresql_readonly=True)


def test_nonterminal_secret_prompt_fails_before_input_or_connect(monkeypatch, capsys):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    prompt = Mock(side_effect=AssertionError("Never echo input"))
    monkeypatch.setattr(runtime.getpass, "getpass", prompt)
    connector = Mock(side_effect=AssertionError("No connection"))
    monkeypatch.setattr(psycopg, "connect", connector)
    assert runtime.main(["--execute", "--confirm-target", "--interactive"]) == 1
    assert json.loads(capsys.readouterr().out)["runtime"]["classification"] == "FAILED"
    prompt.assert_not_called()
    connector.assert_not_called()


def test_existing_evidence_prevents_another_connection_attempt(tmp_path, monkeypatch):
    output = tmp_path / "existing.json"
    output.write_text("preserve")
    monkeypatch.setenv("DIDM_VERIFY_HOST", FIXTURE_IP)
    monkeypatch.setenv("DIDM_VERIFY_PASSWORD", "unit-secret")
    verification = Mock(side_effect=AssertionError("No repeated attempt"))
    monkeypatch.setattr(runtime, "verify", verification)
    assert runtime.main(["--execute", "--confirm-target", "--output", str(output)]) == 1
    assert output.read_text() == "preserve"
    verification.assert_not_called()


def test_explicit_operator_ca_and_production_timeout_remain_separate(tmp_path):
    from app.db_runtime import connection_policy
    from sqlalchemy import URL
    ca = tmp_path / "trusted.pem"
    ca.write_text("offline fixture; no handshake")
    _, args = runtime.prepare(FIXTURE_IP, "unit-secret", str(ca))
    assert args["sslrootcert"] == str(ca)
    assert args["connect_timeout"] == "10"
    _, production = connection_policy(URL.create(
        "postgresql+psycopg", username=runtime.ROLE, password="unit-secret",
        host=FIXTURE_IP, database=runtime.DB), env="production")
    assert production["connect_timeout"] == "5"
    assert production["sslrootcert"] == certifi.where()


def test_missing_explicit_ca_fails_before_connection(tmp_path, monkeypatch):
    connector = Mock(side_effect=AssertionError("No connection"))
    monkeypatch.setattr(psycopg, "connect", connector)
    with pytest.raises(DatabaseConfigurationError):
        runtime.verify(FIXTURE_IP, "unit-secret", str(tmp_path / "missing.pem"))
    connector.assert_not_called()


def test_verification_timeout_does_not_inherit_production_override(monkeypatch):
    monkeypatch.setenv("DB_CONNECT_TIMEOUT", "60")
    assert runtime.prepare(FIXTURE_IP, "unit-secret")[1]["connect_timeout"] == "10"
