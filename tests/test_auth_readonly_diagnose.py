"""Offline synthetic authentication diagnostics, no real DB/provider connections."""
import os
from unittest.mock import MagicMock, Mock

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from scripts import auth_readonly_diagnose as diagnostic
from app.saas import passwords
from app.db import SessionLocal
from app.saas.models import User
from tests.test_saas import saas, PW  # noqa: F401


def test_actual_verifier_round_trip_without_normalizing_password():
    password=' Space-preserving synthetic input '
    stored=passwords.hash_password(password)
    row={'password_hash':stored}
    assert diagnostic.verify_account(row,password)
    assert not diagnostic.verify_account(row,password.strip())
    assert not diagnostic.verify_account(None,password)


def test_private_comparison_uses_complete_hash_not_prefix_or_length():
    first=passwords.hash_password(PW)
    second=passwords.hash_password(PW)
    assert first[:15]==second[:15] and len(first)==len(second)
    assert not diagnostic.equal_hashes({'password_hash':first},{'password_hash':second})
    assert diagnostic.equal_hashes({'password_hash':first},{'password_hash':first})
    with pytest.raises(diagnostic.DiagnosticFailure):
        diagnostic.equal_hashes(None,{'password_hash':first})


def test_verifier_crypto_valueerror_can_be_indistinguishable_from_bad_password(monkeypatch):
    stored=passwords.hash_password(PW)
    monkeypatch.setattr(passwords,'_scrypt',Mock(side_effect=ValueError('synthetic backend failure')))
    assert not passwords.verify_password(PW,stored)
    assert diagnostic.crypto_self_test()=={'crypto_control_passed':False,'crypto_error_type':'ValueError'}


def test_missing_confirmation_of_interactive_input_never_connects(monkeypatch):
    connector=Mock(side_effect=AssertionError('No network'))
    monkeypatch.setattr(diagnostic.psycopg,'connect',connector)
    monkeypatch.setattr(diagnostic.sys.stdin,'isatty',lambda:False)
    with pytest.raises(diagnostic.DiagnosticFailure):
        diagnostic.main(['verify','--ca','system'])
    connector.assert_not_called()


def test_readonly_connection_enforces_tls_and_closes(monkeypatch):
    for key in list(os.environ):
        if key.startswith('PG') or key in {'SSL_CERT_FILE','SSL_CERT_DIR','OPENSSL_CONF'}:
            monkeypatch.delenv(key,raising=False)
    conn=MagicMock()
    conn.__enter__.return_value=conn
    cur=conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value=dict(db=diagnostic.DB,role=diagnostic.USER,version=180007,readonly='on',port=5432)
    conn.pgconn.ssl_in_use=True
    connect=Mock(return_value=conn)
    monkeypatch.setattr(diagnostic.psycopg,'connect',connect)
    with diagnostic.readonly(diagnostic.HOST,diagnostic.DB,diagnostic.USER,'synthetic-db-password','system',target=True):
        pass
    params=connect.call_args.kwargs
    assert params['sslmode']=='verify-full' and params['channel_binding']=='require'
    assert params['require_auth']=='scram-sha-256' and params['gssencmode']=='disable'
    assert 'default_transaction_read_only=on' in params['options']
    assert params['connect_timeout']==10
    connect.assert_called_once()
    conn.rollback.assert_called_once()
    conn.__exit__.assert_called_once()


def test_verify_stdout_contains_only_verdict(monkeypatch,capsys):
    from contextlib import contextmanager
    row={'password_hash':passwords.hash_password(PW)}
    @contextmanager
    def cursor(*args,**kwargs):yield Mock()
    monkeypatch.setattr(diagnostic,'readonly',cursor)
    monkeypatch.setattr(diagnostic,'read_user',lambda *args:row)
    monkeypatch.setattr(diagnostic,'secret',Mock(side_effect=[' User@Example.in ','database-fixture',PW]))
    monkeypatch.setattr(diagnostic.sys.stdin,'isatty',lambda:True)
    assert diagnostic.main(['verify','--ca','system'])==0
    assert capsys.readouterr().out=='MATCH\n'


def test_disabled_user_returns_same_401_even_with_correct_password(saas):
    with SessionLocal() as db:
        user=db.scalars(select(User).where(User.email=='root@platform.in')).one()
        user.status='disabled'
        db.commit()
    result=saas.browser().login('root@platform.in')
    assert result.status_code==401 and result.json()['detail']=='Email or password is wrong.'


def test_database_query_exception_is_503_not_credential_401(saas,monkeypatch):
    def unavailable(*args,**kwargs):
        raise OperationalError('synthetic query',{},RuntimeError('synthetic SSL failure'))
    monkeypatch.setattr(Session,'scalars',unavailable)
    result=saas.browser().login('root@platform.in')
    assert result.status_code==503
    assert result.json()['detail']!='Email or password is wrong.'


def test_failed_login_audit_commit_failure_is_503(saas,monkeypatch):
    def unavailable(*args,**kwargs):
        raise OperationalError('synthetic commit',{},RuntimeError('synthetic connection failure'))
    monkeypatch.setattr(Session,'commit',unavailable)
    result=saas.browser().login('root@platform.in','wrong synthetic password')
    assert result.status_code==503


def test_source_target_missing_user_is_not_reported_as_equal(monkeypatch,capsys):
    from contextlib import contextmanager
    @contextmanager
    def cursor(*args,**kwargs):yield Mock()
    monkeypatch.setattr(diagnostic,'readonly',cursor)
    monkeypatch.setattr(diagnostic,'read_user',Mock(side_effect=[None,None]))
    monkeypatch.setattr(diagnostic,'secret',Mock(side_effect=['user@example.in','source-fixture','target-fixture']))
    monkeypatch.setattr(diagnostic.sys.stdin,'isatty',lambda:True)
    with pytest.raises(diagnostic.DiagnosticFailure):
        diagnostic.main(['compare','--ca','system','--source-host','direct.neon.tech',
            '--source-database','fixture','--source-user','fixture'])
    assert capsys.readouterr().out==''


def test_membership_absence_does_not_reject_valid_login(saas):
    response=saas.browser().login('root@platform.in')
    assert response.status_code==200 and response.json()['active_organization_id'] is None


def test_suspended_org_does_not_become_bad_password(saas):
    identity,_=saas.make_org('diagnostic-org','owner@diagnostic.in')
    assert saas.root.patch(f'/api/v1/platform/organizations/{identity}',{'status':'suspended'}).status_code==200
    assert saas.browser().login('owner@diagnostic.in').status_code==200


def test_email_input_normalization_matches_login_handler(saas):
    assert diagnostic.normalize_email('  ROOT@PLATFORM.IN  ')=='root@platform.in'
    assert saas.browser().login('  ROOT@PLATFORM.IN  ').status_code==200


def test_config_check_redacts_url_and_never_connects(monkeypatch,capsys):
    monkeypatch.setenv('DATABASE_URL','postgresql+psycopg://didm_automation_user:fixture-secret@51.161.115.37:5432/didm_automation_db')
    connect=Mock(side_effect=AssertionError('No network'))
    monkeypatch.setattr(diagnostic.psycopg,'connect',connect)
    assert diagnostic.main(['config'])==0
    output=capsys.readouterr().out
    assert '"expected_target_configured": true' in output
    assert 'fixture-secret' not in output and 'postgresql://' not in output
    connect.assert_not_called()
