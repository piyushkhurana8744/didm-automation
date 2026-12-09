"""Offline tests for the protected metadata collector; no PostgreSQL connection."""
from unittest.mock import Mock
import pytest
from scripts import postgresql_privileged_collect as collector


def test_runtime_login_rejected_before_socket(monkeypatch):
    connect = Mock(side_effect=AssertionError('No network'))
    monkeypatch.setattr(collector.psycopg, 'connect', connect)
    with pytest.raises(ValueError):
        collector.collect('1.1.1.1', collector.ROLE, 'fixture', None)
    connect.assert_not_called()


def test_only_fixed_catalog_reads_no_password_hash_or_application_content():
    for sql in collector.QUERIES.values():
        assert sql.startswith('SELECT')
        assert 'rolpassword' not in sql and 'pg_shadow' not in sql
        assert 'pg_get_functiondef' not in sql
        assert 'nextval(' not in sql and 'setval(' not in sql
    assert 'unnest(options)' in collector.QUERIES['hba']
    assert 'additional_options_withheld' in collector.QUERIES['hba']
    assert "'didm_automation_user'" in collector.QUERIES['runtime_admission_acl']


def test_single_connection_closed_and_rolled_back(monkeypatch):
    from unittest.mock import MagicMock
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = dict(db=collector.DB, role='approved_fixture_operator', version=180007, ro='on')
    cursor.fetchmany.return_value = []
    connection.pgconn.ssl_in_use = True
    connect = Mock(return_value=connection)
    connection.__enter__.return_value = connection
    monkeypatch.setattr(collector.psycopg, 'connect', connect)
    monkeypatch.setattr(collector, 'prepare', Mock(return_value=(None, dict(sslmode='verify-full', channel_binding='require', require_auth='scram-sha-256'))))
    result = collector.collect('1.1.1.1', 'approved_fixture_operator', 'fixture-secret', '/fixture/ca')
    connect.assert_called_once()
    connection.rollback.assert_called_once()
    connection.__exit__.assert_called_once()
    assert len(result['catalogs']) == len(collector.QUERIES)
    assert 'fixture-secret' not in str(result)


def test_overflow_refuses_incomplete_evidence_and_closes(monkeypatch):
    from unittest.mock import MagicMock
    connection = MagicMock()
    connection.__enter__.return_value = connection
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = dict(db=collector.DB, role='approved_fixture_operator', version=180007, ro='on')
    cursor.fetchmany.return_value = [{}] * 20001
    connection.pgconn.ssl_in_use = True
    connect = Mock(return_value=connection)
    monkeypatch.setattr(collector.psycopg, 'connect', connect)
    monkeypatch.setattr(collector, 'prepare', Mock(return_value=(None, {})))
    with pytest.raises(ValueError, match='Incomplete'):
        collector.collect('1.1.1.1', 'approved_fixture_operator', 'fixture-secret', '/fixture/ca')
    connect.assert_called_once()
    connection.__exit__.assert_called_once()
