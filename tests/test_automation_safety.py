"""Local file-SQLite/fake-provider safety regressions. Real PG probes remain separate."""
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import Mock

import httpx
import pytest
from sqlalchemy import event, select, update

from app.db import SessionLocal, Setting, WhatsAppClaim, WhatsAppMessage, utcnow
from app.claim_runtime import StaleClaim, claim_scope, outside_claim
from app.db_runtime import MaintenanceActive
from app.saas.models import EvaluationJob
from app.service import Automation
from app.worker_runtime import WorkGate, before_external
from tests.test_automation import env, row  # noqa: F401
from tests.test_hardening import hook_env, event_payload  # noqa: F401
from tests.test_intelligence import ti, finished_session  # noqa: F401
from tests.test_training import tw  # noqa: F401
from tests.test_saas import saas  # noqa: F401


PHONE = '+919810000001'


def test_concurrent_whatsapp_claims_have_one_winner(env):
    _, auto, *_ = env([])
    barrier = threading.Barrier(2)
    def claim():
        barrier.wait(timeout=3)
        with SessionLocal() as db:
            return auto._claim_whatsapp(db, PHONE, 'same-operation')
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: claim(), range(2)))
    assert sorted(results) == [False, True]
    with SessionLocal() as db:
        assert len(db.scalars(select(WhatsAppClaim)).all()) == 1


def test_provider_accepts_then_times_out_never_redispatched(hook_env):
    client, app, auto, _, provider = hook_env(event_template='obt', event_whatsapp_live=True)
    accepted = []
    def timeout(*args, **kwargs):
        accepted.append(args)
        raise httpx.ReadTimeout('simulated accepted then lost response')
    provider.send_template = timeout
    first = client.post('/webhooks/event/hook', json=event_payload()).json()
    assert first['whatsapp'].startswith('quarantined') and not first['retryable']
    second = client.post('/webhooks/event/hook', json=event_payload()).json()
    assert second['operation_id'] == first['operation_id']
    assert len(accepted) == 1
    assert app.state.webhooks.drain() == 0
    with SessionLocal() as db:
        assert db.get(WhatsAppClaim, first['operation_id']).state == 'uncertain'


def test_provider_success_then_commit_failure_retains_durable_claim(env):
    _, auto, _, _, provider, _ = env([])
    def mark_result_write(session, context, instances):
        if any(isinstance(x, WhatsAppMessage) for x in session.new):
            session.info['inject_result_commit_failure'] = True
    def fail_result_commit(session):
        if session.info.get('inject_result_commit_failure'):
            raise RuntimeError('injected result commit failure')
    event.listen(SessionLocal.class_, 'before_flush', mark_result_write)
    event.listen(SessionLocal.class_, 'before_commit', fail_result_commit)
    try:
        with pytest.raises(RuntimeError, match='commit failure'), SessionLocal() as db:
            auto.dispatch_whatsapp(db, PHONE, 'commit-loss', template='tpl')
    finally:
        event.remove(SessionLocal.class_, 'before_commit', fail_result_commit)
        event.remove(SessionLocal.class_, 'before_flush', mark_result_write)
    with SessionLocal() as db:
        result = auto.dispatch_whatsapp(db, PHONE, 'commit-loss', template='tpl')
        assert result['dispatch'] == 'quarantined'
        assert db.get(WhatsAppClaim, result['operation_id']).state == 'sending'
        assert db.scalars(select(WhatsAppMessage)).all() == []
    assert len(provider.sent) == 1


def test_expired_and_legacy_failed_claims_quarantined(env):
    _, auto, _, _, provider, _ = env([])
    with SessionLocal() as db:
        db.add_all([WhatsAppClaim(phone=PHONE, kind=kind, state=state,
            updated_at=utcnow()-timedelta(hours=1)) for kind, state in [('old','sending'), ('legacy','failed')]])
        db.commit()
    for kind in ('old', 'legacy'):
        with SessionLocal() as db:
            result = auto.dispatch_whatsapp(db, PHONE, kind, template='tpl')
            assert result['dispatch'] == 'quarantined'
            assert db.get(WhatsAppClaim, result['operation_id']).state == 'uncertain'
    assert provider.sent == []


def test_exact_reconciliation_is_idempotent_and_never_resends(env):
    _, auto, _, _, provider, _ = env([], wa_ok=False)
    with SessionLocal() as db:
        result = auto.dispatch_whatsapp(db, PHONE, 'reconcile', template='tpl')
    op = result['operation_id']
    assert auto.reconcile_whatsapp(op, outcome='unresolved', evidence_reference='case-1')
    assert auto.reconcile_whatsapp(op, outcome='accepted', evidence_reference='provider-record-123', provider_reference='ref-123')
    assert auto.reconcile_whatsapp(op, outcome='accepted', evidence_reference='provider-record-123', provider_reference='ref-123')
    assert not auto.reconcile_whatsapp(op, outcome='rejected', evidence_reference='conflict', provider_reference='ref-123')
    with pytest.raises(ValueError, match='correlation'):
        auto.reconcile_whatsapp(op, outcome='accepted', evidence_reference='wrong', provider_reference='ref-456')
    with SessionLocal() as db:
        assert auto.dispatch_whatsapp(db, PHONE, 'reconcile', template='tpl')['dispatch'] == 'duplicate'
        assert db.get(Setting, f'wa:{op}:provider').value == 'ref-123'
    assert len(provider.sent) == 1


def test_confirmed_rejection_is_terminal(env):
    _, auto, _, _, provider, _ = env([], wa_ok=False)
    with SessionLocal() as db:
        result = auto.dispatch_whatsapp(db, PHONE, 'rejected', template='tpl')
    assert auto.reconcile_whatsapp(result['operation_id'], outcome='rejected', evidence_reference='exact-provider-rejection')
    with SessionLocal() as db:
        auto.dispatch_whatsapp(db, PHONE, 'rejected', template='tpl')
        assert db.get(WhatsAppClaim, result['operation_id']).state == 'failed'
    assert len(provider.sent) == 1


def queued_job(ti):
    sid = finished_session(ti, ti.a, ti.a.t1)
    with SessionLocal() as db:
        job = db.scalars(select(EvaluationJob).where(EvaluationJob.session_id==sid,
            EvaluationJob.kind=='transcript')).one()
        return job.id


def test_lease_takeover_and_stale_heartbeat(ti):
    identity = queued_job(ti)
    now = utcnow()
    first = ti.intel._claim(identity, now)
    assert first == 1 and ti.intel._claim(identity, now) is None
    with SessionLocal() as db:
        db.execute(update(EvaluationJob).where(EvaluationJob.id==identity)
            .values(locked_until=now-timedelta(seconds=1)))
        db.commit()
    second = ti.intel._claim(identity, utcnow())
    assert second == 2
    assert not ti.intel.heartbeat(identity, first)
    assert ti.intel.heartbeat(identity, second)
    with claim_scope(EvaluationJob, identity, first, 'running', 'locked_until'):
        with pytest.raises(StaleClaim), SessionLocal() as db:
            db.add(Setting(key='stale-write', value='must not persist'))
            db.commit()
    with SessionLocal() as db:
        assert db.get(Setting, 'stale-write') is None


def test_stale_job_cannot_finalize_successor_or_domain_result(ti, monkeypatch):
    identity = queued_job(ti)
    def stale_handler(*args):
        with outside_claim(), SessionLocal() as db:
            db.execute(update(EvaluationJob).where(EvaluationJob.id==identity)
                .values(attempts=EvaluationJob.attempts+1, status='running',
                        locked_until=utcnow()+timedelta(minutes=5)))
            db.commit()
        with SessionLocal() as db:
            db.add(Setting(key='stale-result', value='forbidden'))
            db.commit()
        return 'succeeded', None
    monkeypatch.setattr(ti.intel, '_job_transcript', stale_handler)
    assert ti.intel.run_job(identity) is None
    with SessionLocal() as db:
        job = db.get(EvaluationJob, identity)
        assert job.status == 'running' and job.attempts == 2
        assert db.get(Setting, 'stale-result') is None


def test_concurrent_job_claim_is_atomic(ti):
    identity = queued_job(ti)
    barrier = threading.Barrier(2)
    def acquire():
        barrier.wait(timeout=3)
        return ti.intel._claim(identity, utcnow())
    with ThreadPoolExecutor(max_workers=2) as pool:
        tokens = list(pool.map(lambda _: acquire(), range(2)))
    assert sum(t is not None for t in tokens) == 1


def test_expired_external_job_is_quarantined_not_taken_over(ti):
    from app.claim_runtime import mark_dispatch_started
    identity = queued_job(ti)
    token = ti.intel._claim(identity, utcnow())
    with claim_scope(EvaluationJob, identity, token, 'running', 'locked_until'):
        mark_dispatch_started()
    with SessionLocal() as db:
        db.execute(update(EvaluationJob).where(EvaluationJob.id==identity)
            .values(locked_until=utcnow()-timedelta(seconds=1)))
        db.commit()
    assert ti.intel._claim(identity, utcnow()) is None
    with SessionLocal() as db:
        job = db.get(EvaluationJob, identity)
        assert job.status == 'dead' and job.error_code == 'dispatch_uncertain'
        assert job.job_input['_external_inflight']


def test_shutdown_rejects_queued_and_new_provider_work(env):
    _, auto, *_ = env([])
    gate = auto._work_gate
    gate.stop()
    with pytest.raises(MaintenanceActive), SessionLocal() as db:
        auto.dispatch_whatsapp(db, PHONE, 'queued', template='tpl')
    assert gate.drain(timeout=0.01)
    with SessionLocal() as db:
        assert db.scalars(select(WhatsAppClaim)).all() == []


def test_shutdown_during_inflight_success_preserves_unresolved_claim(env):
    _, auto, _, _, provider, _ = env([])
    started, release = threading.Event(), threading.Event()
    requests, errors = [], []
    def send(*args, **kwargs):
        requests.append(args)
        started.set()
        assert release.wait(3)
        return dict(ok=True, status_code=200, error=None)
    provider.send_template = send
    def dispatch():
        try:
            with SessionLocal() as db:
                auto.dispatch_whatsapp(db, PHONE, 'shutdown', template='tpl')
        except MaintenanceActive as exc:
            errors.append(type(exc))
    thread = threading.Thread(target=dispatch)
    thread.start()
    assert started.wait(3)
    gate = auto._work_gate
    gate.stop()
    assert not gate.drain(timeout=0.01)
    release.set()
    thread.join(3)
    assert not thread.is_alive() and errors == [MaintenanceActive]
    assert gate.drain(timeout=0.01)
    # Simulate a new process with no old process-local gate; durable row blocks it.
    with SessionLocal() as db:
        result = Automation.dispatch_whatsapp(auto, db, PHONE, 'shutdown', template='tpl')
        assert result['dispatch'] == 'quarantined'
    assert len(requests) == 1


def test_owner_loss_between_admission_and_provider_blocks_operation():
    from app.config import Settings
    owner = Mock()
    gate = WorkGate(Settings(), owner)
    with gate.operation():
        owner.check.side_effect = MaintenanceActive()
        with pytest.raises(MaintenanceActive):
            before_external()
    assert gate.active == 0


def test_job_reset_keeps_generation_monotonic_and_renews_retry_budget(ti, monkeypatch):
    from app.saas.intelligence import enqueue
    from app.saas.models import TrainingSession
    identity = queued_job(ti)
    with SessionLocal() as db:
        job = db.get(EvaluationJob, identity)
        job.status, job.attempts = 'dead', 3
        session_id = job.session_id
        db.commit()
    with SessionLocal() as db:
        assert enqueue(db, db.get(TrainingSession, session_id), 'transcript', reset=True)
        db.commit()
        assert db.get(EvaluationJob, identity).attempts == 3
    seen = []
    monkeypatch.setattr(ti.intel, '_job_transcript', lambda sid, data, attempt: (seen.append(attempt) or 'succeeded', None))
    assert ti.intel.run_job(identity) == 'succeeded'
    assert seen == [1]
    with SessionLocal() as db:
        assert db.get(EvaluationJob, identity).attempts == 4


def test_evaluator_acceptance_timeout_quarantines_paid_request(ti):
    from app.saas.intelligence import EvaluatorError
    def timeout(*args):
        raise EvaluatorError('evaluator_timeout', 'simulated accepted then timeout')
    ti.intel.evaluator.answer = timeout
    sid = finished_session(ti, ti.a, ti.a.t1)
    ti.intel.run_due_jobs()  # transcript queues evaluation
    ti.intel.run_due_jobs()
    with SessionLocal() as db:
        job = db.scalars(select(EvaluationJob).where(EvaluationJob.session_id==sid,
            EvaluationJob.kind=='evaluation')).one()
        assert job.status == 'dead' and job.error_code == 'dispatch_uncertain'
        assert job.job_input['_external_inflight']
    ti.intel.run_due_jobs(now=utcnow()+timedelta(days=1))
    assert len(ti.intel.evaluator.calls) == 1


def test_stale_webhook_finalizer_cannot_overwrite_successor(hook_env):
    from app.db import WebhookEvent
    _, app, *_ = hook_env(event_template='obt')
    proc = app.state.webhooks
    identity = proc.record('event_call', event_payload())
    first = proc._claim(identity)
    with SessionLocal() as db:
        db.get(WebhookEvent, identity).locked_at = utcnow()-timedelta(hours=1)
        db.commit()
    second = proc._claim(identity)
    assert (first, second) == (1, 2)
    assert not proc._finish(identity, first, {'old': True}, None)
    assert proc._finish(identity, second, {'new': True}, None)
    with SessionLocal() as db:
        record = db.get(WebhookEvent, identity)
        assert record.result == {'new': True} and record.status == 'done'


@pytest.mark.parametrize('via_make', [False, True])
def test_veblika_transport_acceptance_failure_has_no_adapter_retry(via_make):
    from app.config import Settings
    from app.integrations import Veblika
    requests = []
    def accepted_then_timeout(request):
        requests.append(request)
        raise httpx.ReadTimeout('simulated', request=request)
    settings = Settings(veblika_url='https://provider.invalid/send',
        veblika_make_hook_url='https://make.invalid/send' if via_make else '')
    with httpx.Client(transport=httpx.MockTransport(accepted_then_timeout)) as client:
        response = Veblika(settings, client).send_template('919810000001')
    assert not response['ok'] and response['status_code'] is None
    assert len(requests) == 1


def test_shutdown_closes_checked_out_pool_and_prevents_reconnection(tmp_path):
    from app.db import make_engine, halt_engine
    engine = make_engine(f'sqlite:///{tmp_path}/shutdown.db')
    held = engine.connect()
    raw = held.connection.driver_connection
    halt_engine(engine)
    with pytest.raises(Exception):
        raw.cursor()
    with pytest.raises(MaintenanceActive):
        engine.connect()
    held.close()


def test_worker_watchdog_is_bounded_and_uses_process_exit(monkeypatch):
    from app import worker
    timer = Mock()
    timer_class = Mock(return_value=timer)
    exit_process = Mock()
    monkeypatch.setattr(worker.threading, 'Timer', timer_class)
    monkeypatch.setattr(worker.os, '_exit', exit_process)
    assert worker.shutdown_watchdog() is timer
    seconds, callback = timer_class.call_args.args
    assert seconds == 30 and timer.daemon is True
    timer.start.assert_called_once()
    exit_process.assert_not_called()
    callback()
    exit_process.assert_called_once_with(1)


def test_lost_owner_cannot_acquire_again(monkeypatch):
    from app import db
    from app.config import Settings
    from app.worker_runtime import WorkerOwner
    from app.db_runtime import DatabaseConfigurationError
    connection = Mock(invalidated=False)
    connection.dialect.name = 'postgresql'
    connection.scalar.side_effect = [True, 42, None]
    engine = Mock()
    engine.connect.return_value = connection
    factory = Mock(return_value=engine)
    monkeypatch.setattr(db, 'make_engine', factory)
    owner = WorkerOwner(Settings(execution_role='worker', worker_enabled=True, worker_owner_id='fixture'))
    owner.acquire()
    with pytest.raises(MaintenanceActive):
        owner.check()
    with pytest.raises(DatabaseConfigurationError):
        owner.acquire()
    factory.assert_called_once()
    owner.close()


def test_unresolved_job_cannot_reset_until_explicit_nonacceptance_evidence(ti):
    from app.saas.intelligence import enqueue
    from app.saas.models import TrainingSession
    identity = queued_job(ti)
    with SessionLocal() as db:
        job = db.get(EvaluationJob, identity)
        job.status, job.attempts, job.job_input = 'dead', 7, {'_external_inflight': True}
        sid = job.session_id
        db.commit()
    with SessionLocal() as db:
        assert not enqueue(db, db.get(TrainingSession, sid), 'transcript', reset=True)
        db.rollback()
    assert not ti.intel.reconcile_dispatch(identity, 6, outcome='not_accepted', evidence_reference='wrong-generation')
    assert ti.intel.reconcile_dispatch(identity, 7, outcome='unresolved', evidence_reference='case-review')
    with SessionLocal() as db:
        assert db.get(EvaluationJob, identity).job_input['_external_inflight']
    assert ti.intel.reconcile_dispatch(identity, 7, outcome='not_accepted', evidence_reference='exact-nonacceptance-proof')
    with SessionLocal() as db:
        assert enqueue(db, db.get(TrainingSession, sid), 'transcript', reset=True)
        db.commit()
        assert db.get(EvaluationJob, identity).attempts == 7


@pytest.mark.parametrize('stale_outcome', ['success', 'failure'])
def test_stale_final_status_compare_and_set(ti, monkeypatch, stale_outcome):
    from app.saas.intelligence import JobRetry
    identity = queued_job(ti)
    def handler(*args):
        with outside_claim(), SessionLocal() as db:
            db.execute(update(EvaluationJob).where(EvaluationJob.id==identity).values(
                attempts=EvaluationJob.attempts+1, locked_until=utcnow()+timedelta(minutes=5)))
            db.commit()
        if stale_outcome == 'failure':
            raise JobRetry('fake', 'must not finalize successor')
        return 'succeeded', None
    monkeypatch.setattr(ti.intel, '_job_transcript', handler)
    assert ti.intel.run_job(identity) is None
    with SessionLocal() as db:
        job = db.get(EvaluationJob, identity)
        assert job.status == 'running' and job.attempts == 2 and job.error_code is None


def test_provider_correlations_persist_without_idempotency_headers(env):
    from app.integrations import Veblika
    _, auto, *_ = env([])
    captured = []
    def response(request):
        captured.append(request)
        return httpx.Response(200, json={'message_id': 'opaque-123'}, headers={'x-request-id':'request-456'})
    with httpx.Client(transport=httpx.MockTransport(response)) as client:
        auto.veblika = Veblika(auto.s, client)
        with SessionLocal() as db:
            result = auto.dispatch_whatsapp(db, PHONE, 'correlation', template='tpl')
            op = result['operation_id']
            assert db.get(Setting, f'wa:{op}:provider').value == 'message_id:opaque-123'
            assert db.get(Setting, f'wa:{op}:request').value == 'x-request-id:request-456'
            assert db.get(WhatsAppClaim, op).state == 'sent'
    assert not any('idempotency' in key.lower() for key in captured[0].headers)


def test_legacy_expired_evaluation_without_marker_requires_reconciliation(ti):
    identity = queued_job(ti)
    with SessionLocal() as db:
        job = db.get(EvaluationJob, identity)
        job.kind, job.status, job.attempts, job.job_input = 'evaluation', 'running', 1, {}
        job.locked_until = utcnow()-timedelta(hours=1)
        db.commit()
    assert ti.intel._claim(identity, utcnow()) is None
    with SessionLocal() as db:
        job = db.get(EvaluationJob, identity)
        assert job.status == 'dead' and job.job_input['_external_inflight']
    with pytest.raises(ValueError, match='durable evaluation result'):
        ti.intel.reconcile_dispatch(identity, 1, outcome='result_recorded', evidence_reference='case', result_id='missing')


def test_shutdown_blocks_already_queued_executor_work():
    from app.config import Settings
    gate = WorkGate(Settings())
    started, release = threading.Event(), threading.Event()
    operations = []
    def work():
        with gate.operation():
            before_external()
            operations.append('accepted')
            started.set()
            assert release.wait(3)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(work)
        assert started.wait(3)
        queued = pool.submit(work)
        gate.stop()
        release.set()
        first.result(timeout=3)
        with pytest.raises(MaintenanceActive):
            queued.result(timeout=3)
    assert operations == ['accepted'] and gate.drain(timeout=0.01)


def test_disabled_whatsapp_blocks_callback_and_direct_dispatch(env):
    _, auto, _, _, provider, _ = env([], whatsapp_enabled=False, event_template='obt', event_whatsapp_live=True)
    assert auto.handle_event_call(event_payload())['whatsapp'] == 'disabled'
    with SessionLocal() as db:
        assert auto.dispatch_whatsapp(db, PHONE, 'disabled', template='tpl')['dispatch'] == 'disabled'
        assert db.scalars(select(WhatsAppClaim)).all() == []
    assert provider.sent == []
