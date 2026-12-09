"""Transaction fencing for durable jobs, including writes made by nested services.

Generation is the existing monotonically increasing attempts counter. A database
row lock serializes validation and domain writes against atomic lease takeover.
Context variables only carry the token; the database enforces ownership.
"""
from contextlib import contextmanager
from contextvars import ContextVar

from sqlalchemy import event, select
from sqlalchemy.orm import Session

_claims = ContextVar('durable_claims', default=())


class StaleClaim(RuntimeError):
    pass


@contextmanager
def claim_scope(model, identity, generation, state, deadline_field):
    token = _claims.set((*_claims.get(), (model, identity, generation, state, deadline_field)))
    try:
        yield
    finally:
        _claims.reset(token)


@contextmanager
def outside_claim():
    token = _claims.set(())
    try:
        yield
    finally:
        _claims.reset(token)


def validate_claims(session):
    from .db import utcnow
    from .worker_runtime import check_work_allowed
    check_work_allowed()
    # Core execution avoids recursive ORM events/autoflush. Lock lasts until this
    # transaction ends. Revalidate on commit as work may outlive its lease.
    for model, identity, generation, state, deadline in _claims.get():
        t = model.__table__
        row = session.connection().execute(select(t.c.attempts, t.c.status, t.c[deadline])
            .where(t.c.id == identity).with_for_update()).first()
        if (row is None or row[0] != generation or row[1] != state
                or row[2] is None or row[2] <= utcnow()):
            raise StaleClaim('Durable claim expired or replaced')


@event.listens_for(Session, 'before_flush')
def _before_flush(session, context, instances):
    validate_claims(session)


@event.listens_for(Session, 'before_commit')
def _before_commit(session):
    validate_claims(session)


@event.listens_for(Session, 'do_orm_execute')
def _before_bulk_write(execute_state):
    if execute_state.is_update or execute_state.is_delete or execute_state.is_insert:
        validate_claims(execute_state.session)


def assert_current_claim():
    if _claims.get():
        from .db import SessionLocal
        with SessionLocal() as session:
            validate_claims(session)
            session.rollback()


def dispatch_marker(session, *, inflight):
    """Persist an external dispatch boundary on the existing job_input JSON.

    Clearing is performed in the same transaction as the durable result, or after
    a confirmed response deliberately rejected for validation/rate limiting.
    """
    for model, identity, generation, state, deadline in _claims.get():
        if model.__tablename__ != 'evaluation_jobs':
            continue
        validate_claims(session)
        row = session.connection().execute(select(model.__table__.c.job_input)
            .where(model.__table__.c.id == identity)).one()
        data = dict(row[0] or {})
        data['_external_inflight'] = inflight
        session.execute(model.__table__.update().where(
            model.__table__.c.id == identity, model.__table__.c.attempts == generation
        ).values(job_input=data))


def mark_dispatch_started():
    if _claims.get():
        from .db import SessionLocal
        with SessionLocal() as session:
            dispatch_marker(session, inflight=True)
            session.commit()
