"""Opt-in real-PG18 rollback-only probes. NEVER part of production acceptance by default.

Run only under an approved maintenance window. No application rows, fixtures,
nextval/setval, provider code or application/worker startup. Dedicated probe lock
keys differ from production keys. Session locks are released by physical close.
"""
import os
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import QueuePool
from sqlalchemy.exc import TimeoutError

pytestmark = pytest.mark.skipif(
    os.getenv('DIDM_PHASE3C_READONLY_PROBES_APPROVED') != 'true',
    reason='Requires separate explicit operator approval and securely supplied probe input')


@pytest.fixture
def probe(monkeypatch):
    # Do not resolve credentials until a live test was explicitly selected/approved.
    monkeypatch.setenv('DIDM_LOAD_DOTENV', 'false')
    from scripts.postgresql_runtime_verify import prepare, DB, ROLE
    import psycopg
    from app import db
    host = os.environ['DIDM_VERIFY_HOST']
    password = os.environ['DIDM_VERIFY_PASSWORD']  # approved secret manager only
    _, options = prepare(host, password, os.environ['DIDM_VERIFY_CA_BUNDLE'])
    engines = []
    attempts = []
    raw_connections = []
    def make_engine(*args, **kwargs):
        # Sequential test maximum: two 1-slot engines; no overflow/retry/pre-ping.
        def creator():
            attempts.append(1)
            conn = psycopg.connect(host=host, port=5432, dbname=DB, user=ROLE,
                                   password=password, **options)
            raw_connections.append(conn)
            conn.read_only = True
            return conn
        engine = create_engine('postgresql+psycopg://', creator=creator,
                               poolclass=QueuePool, pool_size=1, max_overflow=0,
                               pool_timeout=0.2, pool_pre_ping=False, hide_parameters=True)
        engines.append(engine)
        return engine
    monkeypatch.setattr(db, 'make_engine', make_engine)
    s = SimpleNamespace(database_url='postgresql+psycopg://probe', runtime_environment='production',
                        execution_role='worker', worker_enabled=True, worker_owner_id='readonly-probe',
                        maintenance=False)
    try:
        yield s, make_engine, engines, attempts
    finally:
        leaks = [engine.pool.checkedout() for engine in engines]
        cleanup_failed = False
        for connection in raw_connections:
            try:
                connection.close()  # also closes a leaked checked-out probe socket
            except Exception:
                cleanup_failed = True
        for engine in engines:
            try:
                engine.dispose()
            except Exception:
                cleanup_failed = True
        assert not any(leaks) and not cleanup_failed, "Probe leak/cleanup failure; all cleanup paths attempted"


def test_real_session_lock_loss_requires_explicit_restart(probe, monkeypatch):
    from app import worker_runtime as wr
    from app.db_runtime import MaintenanceActive, DatabaseConfigurationError
    monkeypatch.setattr(wr, 'WORKER_LOCK', -7340313)
    s, _, _, attempts = probe
    first, contender = wr.WorkerOwner(s), wr.WorkerOwner(s)
    try:
        first.acquire()
        with pytest.raises(DatabaseConfigurationError):
            contender.acquire()
        first.check()
        # Explicitly invalidate ONLY this probe's connection, no terminate_backend.
        first.connection.invalidate()
        before = len(attempts)
        with pytest.raises(MaintenanceActive):
            first.check()
        with pytest.raises(MaintenanceActive):
            first.check()
        assert len(attempts) == before  # no implicit reconnect/reacquisition
    finally:
        first.close()
        contender.close()


def test_real_campaign_fence_blocks_independent_backend(probe, monkeypatch):
    from app.worker_runtime import AutomationFence
    from app.db_runtime import MaintenanceActive
    monkeypatch.setattr(AutomationFence, 'KEY', -7340314)
    s, _, _, _ = probe
    first, second = AutomationFence(s), AutomationFence(s)
    action = Mock()
    def held():
        with pytest.raises(MaintenanceActive):
            second.wrap(action)()
        action.assert_not_called()
    try:
        first.wrap(held)()
        second.wrap(action)()
        action.assert_called_once()
    finally:
        first.close()
        second.close()


def test_real_pool_exhaustion_and_no_checkout_leak(probe):
    _, make_engine, _, _ = probe
    engine = make_engine()
    with engine.connect() as held:
        pid = held.scalar(text('SELECT pg_backend_pid()'))
        with pytest.raises(TimeoutError):
            engine.connect()
    assert engine.pool.checkedout() == 0
    with engine.connect() as recovered:
        assert recovered.scalar(text('SELECT pg_backend_pid()')) == pid
    assert engine.pool.checkedout() == 0
