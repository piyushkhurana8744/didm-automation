"""Offline CA policy/driver-forwarding/deployment isolation regression tests."""
import os
from pathlib import Path
import subprocess
from unittest.mock import Mock

import certifi
import psycopg
import pytest
from sqlalchemy import URL

from app import db
from app.db_runtime import connection_policy, DatabaseConfigurationError, DatabaseUnavailable
from app.postgresql_ca import selfhost_connect_args
from scripts.prepare_postgresql_ca_fix import prepare

BASE='998cf65344d86286064b6e5431a6e1db3ffaeefb'


def target(**query):
    return URL.create('postgresql+psycopg',host='51.161.115.37',port=5432,
        database='didm_automation_db',username='didm_automation_user',password='offline-fixture',query=query)


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for key in list(os.environ):
        if key.startswith(('PG','DB_','VERCEL')) or key in {'SSL_CERT_FILE','SSL_CERT_DIR','OPENSSL_CONF'}:
            monkeypatch.delenv(key,raising=False)


@pytest.mark.parametrize('root',[None,'system','certifi'])
def test_dynamic_certifi_root_with_mandatory_security(tmp_path,monkeypatch,root):
    bundle=tmp_path/'platform-independent.pem'
    bundle.write_text('offline fixture')
    where=Mock(return_value=str(bundle))
    monkeypatch.setattr(certifi,'where',where)
    _,args=connection_policy(target(**({'sslrootcert':root} if root else {})),env='production')
    where.assert_called_once()
    assert args['sslrootcert']==str(bundle)
    assert args['sslmode']=='verify-full' and args['channel_binding']=='require'
    assert args['require_auth']=='scram-sha-256' and args['gssencmode']=='disable'
    assert args['connect_timeout']=='5'


def test_explicit_env_marker_overrides_obsolete_url_path():
    os.environ['DB_SSL_ROOT_CERT']='certifi'
    try:
        assert connection_policy(target(sslrootcert='/obsolete/mac/path.pem'),env='production')[1]['sslrootcert']==certifi.where()
    finally:
        os.environ.pop('DB_SSL_ROOT_CERT',None)


def test_missing_bundle_fails_closed_before_connection(monkeypatch):
    monkeypatch.setattr(certifi,'where',lambda:'/definitely-missing-ca.pem')
    connect=Mock(side_effect=AssertionError('No socket'))
    monkeypatch.setattr(psycopg,'connect',connect)
    with pytest.raises(DatabaseConfigurationError):db.make_engine(target(),settings=None)
    connect.assert_not_called()


def test_sqlalchemy_forwards_explicit_bundle_to_actual_psycopg(monkeypatch):
    connect=Mock(side_effect=psycopg.OperationalError('synthetic TLS failure; no network'))
    monkeypatch.setattr(psycopg,'connect',connect)
    engine=db.make_engine(target())
    try:
        with pytest.raises(DatabaseUnavailable):engine.connect()
    finally:
        engine.dispose()
    connect.assert_called_once()
    params=connect.call_args.kwargs
    assert params['sslrootcert']==certifi.where()
    assert params['sslmode']=='verify-full' and params['channel_binding']=='require'
    assert params['require_auth']=='scram-sha-256' and params['gssencmode']=='disable'


@pytest.mark.parametrize('query',[{'sslmode':'require'},{'channel_binding':'prefer'},
    {'require_auth':'password'},{'gssencmode':'prefer'}])
def test_no_security_downgrade(query):
    with pytest.raises(DatabaseConfigurationError):connection_policy(target(**query),env='production')


def test_neon_and_sqlite_trust_behavior_unchanged():
    assert selfhost_connect_args('sqlite:///offline.db')=={}
    assert selfhost_connect_args('postgresql://u:p@direct.neon.tech/neondb')=={}
    _,args=connection_policy('postgresql://u:p@direct.neon.tech/neondb?sslmode=require',env='production')
    assert args['sslrootcert']=='system' and args['sslmode']=='verify-full'


def test_custom_approved_ca_remains_supported(tmp_path):
    root=tmp_path/'private-approved-ca.pem'
    root.write_text('offline parsing fixture')
    assert selfhost_connect_args(target(sslrootcert=str(root)))['sslrootcert']==str(root)


def test_ca_only_export_changes_no_auth_worker_or_migration_code(tmp_path):
    out=prepare(BASE,tmp_path/'ca-only')
    for name in ('app/server.py','app/main.py','app/config.py','app/service.py',
                 'app/saas/api.py','app/saas/passwords.py','app/saas/auth.py','vercel.json'):
        original=subprocess.run(['git','show',BASE+':'+name],check=True,capture_output=True).stdout
        assert (out/name).read_bytes()==original
    assert not (out/'app/worker.py').exists()
    assert not (out/'app/claim_runtime.py').exists()
    assert 'certifi==2026.10.23' in (out/'requirements.txt').read_text()
    assert 'selfhost_connect_args(url)' in (out/'app/db.py').read_text()
    assert not (out/'.env').exists()


def test_installed_ca_bundle_is_valid_and_python_compatible():
    import ssl
    import importlib.metadata
    assert Path(certifi.where()).is_file()
    context=ssl.create_default_context(cafile=certifi.where())
    assert context.verify_mode==ssl.CERT_REQUIRED and context.check_hostname
    assert context.cert_store_stats()['x509_ca']>0
    assert importlib.metadata.metadata('certifi')['Requires-Python']=='>=3.7'


def test_exported_production_factory_overrides_system_trust_without_connecting(tmp_path,monkeypatch):
    import importlib.util
    import sys
    from types import ModuleType
    out=prepare(BASE,tmp_path/'exported')
    package=ModuleType('_ca_export_test')
    package.__path__=[str(out/'app')]
    monkeypatch.setitem(sys.modules,'_ca_export_test',package)
    spec=importlib.util.spec_from_file_location('_ca_export_test.db',out/'app/db.py')
    module=importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules,'_ca_export_test.db',module)
    spec.loader.exec_module(module)
    connect=Mock(side_effect=psycopg.OperationalError('synthetic stop; no socket'))
    monkeypatch.setattr(psycopg,'connect',connect)
    engine=module.make_engine(target(sslrootcert='system').render_as_string(hide_password=False))
    try:
        from sqlalchemy.exc import OperationalError
        with pytest.raises(OperationalError):engine.connect()
    finally:
        engine.dispose()
        sys.modules.pop('_ca_export_test.postgresql_ca',None)
    connect.assert_called_once()
    args=connect.call_args.kwargs
    assert args['sslrootcert']==certifi.where()
    assert args['sslmode']=='verify-full' and args['channel_binding']=='require'
    assert args['require_auth']=='scram-sha-256' and args['gssencmode']=='disable'


def test_standalone_verifier_accepts_matching_certifi_marker(monkeypatch):
    from scripts.postgresql_runtime_verify import prepare
    monkeypatch.setenv('DB_SSL_ROOT_CERT','certifi')
    _,args=prepare('51.161.115.37','offline-fixture')
    assert args['sslrootcert']==certifi.where() and args['connect_timeout']=='10'
