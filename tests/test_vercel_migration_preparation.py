"""Offline-only migration candidate/probe/SQL preparation checks."""
import json
import os
from pathlib import Path
import subprocess
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import URL
from scripts.prepare_vercel_migration import prepare
from scripts.prepare_target_data_restore import render
from scripts.vercel_migration import db_connection, probe

BASE='998cf65344d86286064b6e5431a6e1db3ffaeefb'


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for key in list(os.environ):
        if key.startswith(('PG','DB_','DIDM_PROBE_')) or key in {'VERCEL_ENV','SSL_CERT_FILE','SSL_CERT_DIR','OPENSSL_CONF'}:
            monkeypatch.delenv(key,raising=False)
    monkeypatch.setattr(probe,'_used',False)


def url(**query):
    return URL.create('postgresql+psycopg',username='didm_automation_user',password='offline-fixture',
                      host='51.161.115.37',database='didm_automation_db',query=query)


def test_candidate_excludes_uncommitted_worker_and_business_changes(tmp_path):
    out=prepare(BASE,tmp_path/'candidate')
    for name in ('app/service.py','app/saas/intelligence.py','app/saas/training.py','app/webhooks.py','app/main.py'):
        original=subprocess.run(['git','show',BASE+':'+name],check=True,capture_output=True).stdout
        assert (out/name).read_bytes()==original
    assert not (out/'app/worker_runtime.py').exists()
    assert not (out/'app/claim_runtime.py').exists()
    assert not (out/'.env').exists()
    assert 'settings.migrate_on_start = False' in (out/'app/server.py').read_text()
    assert 'DIDM_PG_PROBE_ONLY' in (out/'app/server.py').read_text()
    assert 'psycopg[binary]==3.3.6' in (out/'requirements.txt').read_text()
    assert json.loads((out/'vercel.json').read_text())['services']['app']['entrypoint']=='app.server:app'


def test_connection_policy_has_secure_defaults_and_no_socket(monkeypatch):
    connect=Mock(side_effect=AssertionError('No real connection'))
    monkeypatch.setattr(db_connection.psycopg,'connect',connect)
    engine=db_connection.make_engine(url())
    assert engine.pool.size()==2 and engine.pool._max_overflow==0 and engine.pool.timeout()==5
    engine.dispose()
    connect.assert_not_called()


def test_readonly_probe_sets_policy_per_transaction_without_startup_options(monkeypatch):
    factory = Mock(return_value=Mock())
    handlers = {}
    def listener(engine, name):
        def register(callback):
            handlers[name] = callback
            return callback
        return register
    monkeypatch.setattr(db_connection, 'create_engine', factory)
    monkeypatch.setattr(db_connection.event, 'listens_for', listener)
    connect = Mock()
    monkeypatch.setattr(db_connection.psycopg, 'connect', connect)
    db_connection.make_engine(url(), readonly_probe=True)
    factory.call_args.kwargs['creator']()
    assert 'options' not in connect.call_args.kwargs
    connection = Mock()
    handlers['begin'](connection)
    statements = [call.args[0] for call in connection.exec_driver_sql.call_args_list]
    assert statements[0] == 'SET TRANSACTION READ ONLY'
    assert "SET LOCAL statement_timeout TO '5000'" in statements
    assert "SET LOCAL lock_timeout TO '1000'" in statements


@pytest.mark.parametrize('query',[{'sslmode':'require'},{'channel_binding':'disable'},
    {'gssencmode':'prefer'},{'require_auth':'password'},{'options':'-c search_path=untrusted'}])
def test_weak_parameters_refused(query):
    with pytest.raises(ValueError):db_connection.make_engine(url(**query))


def test_probe_denied_without_any_connection(monkeypatch):
    factory=Mock(side_effect=AssertionError('No socket'))
    monkeypatch.setattr(probe,'make_engine',factory)
    assert TestClient(probe.app).post('/__pg_probe').status_code==403
    factory.assert_not_called()


def test_probe_one_attempt_sanitizes_failure(monkeypatch):
    monkeypatch.setenv('DIDM_PROBE_TOKEN','x'*32)
    monkeypatch.setenv('DIDM_PROBE_DATABASE_URL',url().render_as_string(hide_password=False))
    factory=Mock(side_effect=RuntimeError('offline-fixture must not leak'))
    monkeypatch.setattr(probe,'make_engine',factory)
    client=TestClient(probe.app)
    result=client.post('/__pg_probe',headers={'Authorization':'Bearer '+'x'*32})
    assert result.status_code==503 and 'offline-fixture' not in result.text
    assert client.post('/__pg_probe',headers={'Authorization':'Bearer '+'x'*32}).status_code==409
    factory.assert_called_once()


def test_restore_script_preserves_constraint_flags_and_requires_approval():
    sql,sequences=render([('public','example')],[('public','example','fk_example',False,False)],
                         [('public','example_id_seq',100,True)])
    assert sql.startswith('\\set ON_ERROR_STOP') and 'DIDM_RESTORE_APPROVED' in sql
    assert 'TRUNCATE TABLE "public"."example" CONTINUE IDENTITY' in sql
    assert 'CASCADE' not in sql and 'OWNER TO' not in sql and 'GRANT ' not in sql
    assert sql.index('DEFERRABLE INITIALLY DEFERRED')<sql.index('\\ir source.data.sql')<sql.index('SET CONSTRAINTS ALL IMMEDIATE')<sql.index('NOT DEFERRABLE')
    assert 'verify-sequences.sql' in sql
    assert "::regclass,100,true" in sequences


def test_manifest_wrapper_uses_isolated_factory_not_business_application(tmp_path,monkeypatch):
    from scripts import run_postgresql_controlled as operator
    from scripts import postgresql_verify
    key=tmp_path/'key'
    key.write_text('x'*64)
    output=tmp_path/'manifest.json'
    engine=Mock()
    factory=Mock(return_value=engine)
    collect=Mock(return_value={'format':1,'tables':{}})
    monkeypatch.setattr(db_connection,'make_engine',factory)
    monkeypatch.setattr(postgresql_verify,'collect',collect)
    monkeypatch.setattr(operator.getpass,'getpass',lambda prompt:'fixture-secret')
    monkeypatch.setattr(operator.sys,'argv',['operator','manifest','--output',str(output),'--hmac-key-file',str(key)])
    assert operator.main()==0
    assert json.loads(output.read_text())['format']==1
    assert 'fixture-secret' not in output.read_text()
    assert factory.call_args.args[0].query['require_auth']=='scram-sha-256'
    engine.dispose.assert_called_once()


def test_probe_captures_connection_parameters_before_close(monkeypatch):
    from unittest.mock import MagicMock
    import certifi
    monkeypatch.setenv('DIDM_PROBE_TOKEN','x'*32)
    monkeypatch.setenv('DIDM_PROBE_DATABASE_URL',url().render_as_string(hide_password=False))
    monkeypatch.setenv('DIDM_PROBE_EXPECTED_HEAD','0015_outbound_history')
    engine=MagicMock()
    connection=engine.connect.return_value.__enter__.return_value
    raw=connection.connection.driver_connection
    raw.closed=False
    raw.pgconn.ssl_in_use=True
    def parameters():
        assert not raw.closed
        return {'sslrootcert':certifi.where(),'sslmode':'verify-full','channel_binding':'require',
                'require_auth':'scram-sha-256','gssencmode':'disable'}
    from types import SimpleNamespace
    raw.pgconn.info = [SimpleNamespace(keyword=k.encode(), val=v.encode()) for k,v in parameters().items()]
    raw.info.get_parameters.side_effect=AssertionError('Filtered defaults must not be used')
    results=[MagicMock(),MagicMock(),MagicMock()]
    results[0].mappings.return_value.one.return_value=dict(db='didm_automation_db',role='didm_automation_user',version=180007,readonly='on')
    results[1].mappings.return_value.one.return_value=dict(ssl=True,version='TLSv1.3',cipher='fixture',bits=256)
    results[2].scalars.return_value.all.return_value=['0015_outbound_history']
    connection.execute.side_effect=results
    engine.dispose.side_effect=lambda:setattr(raw,'closed',True)
    monkeypatch.setattr(probe,'make_engine',Mock(return_value=engine))
    response=TestClient(probe.app).post('/__pg_probe',headers={'Authorization':'Bearer '+'x'*32})
    assert response.status_code==200, response.text
    assert response.json()['status']=='passed'
    assert response.json()['certifi_bundle_used'] and response.json()['closed']
    engine.dispose.assert_called_once()
