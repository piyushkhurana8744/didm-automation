"""Database: every call, WhatsApp message, batch and alert is recorded here."""
from datetime import datetime, timezone
from hashlib import sha256
from threading import RLock

from sqlalchemy import (JSON, Boolean, Column, DateTime, Integer, String, Text,
                        UniqueConstraint, create_engine, event)
from sqlalchemy.orm import declarative_base, sessionmaker

Base = declarative_base()


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class CallAttempt(Base):
    __tablename__ = "call_attempts"
    id = Column(Integer, primary_key=True)
    attempt_id = Column(String(64), unique=True, index=True, nullable=True)
    sheet_row = Column(Integer, index=True)
    phone = Column(String(20), index=True)
    name = Column(String(200))
    batch_id = Column(Integer, nullable=True)
    state = Column(String(20), default="calling")  # calling | done | start_failed | stuck
    status = Column(String(30), nullable=True)  # connected | no_answer | busy | failed
    outcome = Column(String(60), nullable=True)
    duration = Column(Integer, nullable=True)
    summary = Column(Text, nullable=True)
    error = Column(Text, nullable=True)
    raw_result = Column(JSON, nullable=True)
    started_at = Column(DateTime, default=utcnow)
    finished_at = Column(DateTime, nullable=True)
    dry_run = Column(Boolean, default=False)


class WhatsAppMessage(Base):
    __tablename__ = "whatsapp_messages"
    id = Column(Integer, primary_key=True)
    sheet_row = Column(Integer, index=True)
    phone = Column(String(20), index=True)
    template = Column(String(100))
    http_status = Column(Integer, nullable=True)
    error = Column(Text, nullable=True)
    sent_at = Column(DateTime, default=utcnow)
    dry_run = Column(Boolean, default=False)


class Batch(Base):
    __tablename__ = "batches"
    id = Column(Integer, primary_key=True)
    requested = Column(Integer)
    dialled = Column(Integer, default=0)
    min_row = Column(Integer, nullable=True)
    max_row = Column(Integer, nullable=True)
    active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=utcnow)
    finished_at = Column(DateTime, nullable=True)
    note = Column(String(200), nullable=True)
    agent_id = Column(String(36), nullable=True)
    agent_name = Column(String(200), nullable=True)
    provider_app_id = Column(String(200), nullable=True)
    provider_app_version = Column(Integer, nullable=True)
    connection_id = Column(String(200), nullable=True)
    agent_phone = Column(String(30), nullable=True)
    dry_run = Column(Boolean, nullable=True)  # legacy batches inherit the process setting


class ImportedLead(Base):
    """A validated Excel row.  ``data`` uses the same column keys as leads.COL."""
    __tablename__ = "imported_leads"
    __table_args__ = (UniqueConstraint("upload_id", "sheet_row", name="uq_imported_leads_upload_row"),)
    id = Column(Integer, primary_key=True)
    upload_id = Column(String(36), index=True, nullable=False)
    sheet_row = Column(Integer, nullable=False)
    data = Column(JSON, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class Alert(Base):
    __tablename__ = "alerts"
    id = Column(Integer, primary_key=True)
    level = Column(String(10))  # info | warn | error
    message = Column(Text)
    created_at = Column(DateTime, default=utcnow)
    emailed = Column(Boolean, default=False)


class WebhookEvent(Base):
    """Every webhook delivery is stored here before it is processed, so none is lost if processing fails."""
    __tablename__ = "webhook_events"
    id = Column(String(36), primary_key=True)  # also the correlation id in logs
    source = Column(String(30), index=True)  # sarvam_result | event_call
    payload = Column(JSON)
    payload_hash = Column(String(64), index=True)
    attempt_id = Column(String(64), index=True, nullable=True)
    status = Column(String(12), default="pending", index=True)  # pending | processing | done | failed | dead
    attempts = Column(Integer, default=0)
    next_attempt_at = Column(DateTime, default=utcnow, index=True)
    locked_at = Column(DateTime, nullable=True)
    redacted_at = Column(DateTime, nullable=True)  # training bodies: replaced by a summary under retention
    last_error = Column(Text, nullable=True)
    result = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)


class WhatsAppClaim(Base):
    """One row per number and message kind. The unique key stops two workers sending the same message."""
    __tablename__ = "whatsapp_claims"
    __table_args__ = (UniqueConstraint("phone", "kind", name="uq_whatsapp_claims_phone_kind"),)
    id = Column(Integer, primary_key=True)
    phone = Column(String(20))
    kind = Column(String(100))  # "followup" or the event template name
    state = Column(String(10))  # sending | sent | failed (confirmed) | uncertain (quarantined)
    updated_at = Column(DateTime, default=utcnow)


class Setting(Base):
    """Runtime switches that survive restarts, such as the stop switch."""
    __tablename__ = "settings"
    key = Column(String(50), primary_key=True)
    value = Column(String(200))


_engine = None
_engine_lock = RLock()
SessionLocal = sessionmaker(expire_on_commit=False)


def normalize_url(url: str) -> str:
    # Hosts often give postgres:// URLs; SQLAlchemy needs the driver named
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def make_engine(url: str, *, settings=None, operator=False, pool_config=None):
    from .db_runtime import (DatabaseUnavailable, PoolConfig, category,
                             check_traffic, connection_policy, connection_circuit)
    policy_env = getattr(settings, "runtime_environment", None)
    parsed, connect_args = connection_policy(url, env=policy_env, operator=operator)
    pool = pool_config or PoolConfig.load()
    if parsed.drivername == "sqlite":
        kwargs = {"connect_args": {"check_same_thread": False}}
    else:
        kwargs = dict(pool_pre_ping=True, pool_size=pool.size, max_overflow=pool.overflow,
                      pool_timeout=pool.timeout, pool_recycle=pool.recycle,
                      connect_args=connect_args, hide_parameters=True)
    engine = create_engine(parsed, **kwargs)
    engine._didm_halted = False
    engine._didm_records = set()
    engine._didm_records_lock = RLock()

    @event.listens_for(engine, "connect")
    def _track_connection(dbapi_connection, record):
        with engine._didm_records_lock:
            engine._didm_records.add(record)

    @event.listens_for(engine, "close")
    def _untrack_connection(dbapi_connection, record):
        with engine._didm_records_lock:
            engine._didm_records.discard(record)

    engine._didm_pool_config = pool
    engine._didm_settings = settings
    engine._didm_circuit = connection_circuit(parsed, connect_args)

    def allowed():
        from .worker_runtime import check_work_allowed
        from .db_runtime import MaintenanceActive
        if engine._didm_halted:
            raise MaintenanceActive()
        check_work_allowed(check_owner=False)
        if not operator:
            check_traffic(settings)
        engine._didm_circuit.check()

    @event.listens_for(engine, "before_cursor_execute")
    def _guard_sql(conn, cursor, statement, parameters, context, executemany):
        allowed()

    @event.listens_for(engine, "commit")
    def _guard_commit(conn):
        allowed()

    @event.listens_for(engine, "do_connect")
    def _connect(dialect, record, args, kwargs):
        # Serialize first attempts, so parallel cold-start threads cannot all fail auth.
        with engine._didm_circuit.connect_lock:
            allowed()
            try:
                raw = dialect.loaded_dbapi.connect(*args, **kwargs)
                try:
                    allowed()  # shutdown may have begun while connect was pending
                except BaseException:
                    raw.close()
                    raise
                return raw
            except Exception as exc:
                kind = category(exc)
                if kind == "transaction":
                    kind = "connection_lost"
                engine._didm_circuit.fail(kind)
                raise DatabaseUnavailable(kind) from None

    @event.listens_for(engine, "handle_error", retval=True)
    def _error(context):
        kind = category(context.original_exception)
        engine._didm_circuit.fail(kind)
        # Preserve expected constraint/transaction errors for existing business handlers.
        if kind in {"authentication", "tls", "connection_lost", "connection_timeout"}:
            return DatabaseUnavailable(kind)

    if parsed.drivername == "sqlite":
        @event.listens_for(engine, "connect")
        def _sqlite_foreign_keys(dbapi_connection, connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
    return engine


def halt_engine(engine):
    """Close this process's tracked sockets, including checked-out ones, on shutdown.

    Mark halted before invalidating: old sessions cannot silently reconnect.
    """
    from sqlalchemy.engine import Engine
    if isinstance(engine, Engine) and hasattr(engine, "_didm_records_lock"):
        engine._didm_halted = True
        with engine._didm_records_lock:
            records = list(engine._didm_records)
        failure = False
        for record in records:
            try:
                record.invalidate()
            except Exception:
                failure = True
        engine.dispose()
        if failure:
            raise RuntimeError("Database pool cleanup incomplete") from None
    else:
        engine.dispose()


def _dispose_db(expected=None):
    """Call only after this process's requests/jobs have drained."""
    global _engine
    if _engine is not None and (expected is None or expected is _engine):
        halt_engine(_engine)
        _engine = None
        SessionLocal.configure(bind=None)


def _initialize_db(url: str, migrate: bool = True, *, settings=None):
    global _engine
    from .db_runtime import DatabaseConfigurationError, PoolConfig, environment
    env = getattr(settings, "runtime_environment", None) or environment()
    if env == "production" and migrate:
        raise DatabaseConfigurationError("Production migrations require the explicit operator command.")
    if (_engine is not None and getattr(_engine, "_didm_source_key", None) == sha256(url.encode()).digest()
            and _engine._didm_settings is settings and not migrate
            and _engine._didm_pool_config == PoolConfig.load()):
        return _engine
    new_engine = make_engine(url, settings=settings)
    new_engine._didm_source_key = sha256(url.encode()).digest()
    try:
        if migrate:
            from .migrate import upgrade_head
            upgrade_head(new_engine)
    except BaseException:
        new_engine.dispose()
        raise
    previous = _engine
    _engine = new_engine
    SessionLocal.configure(bind=_engine)
    if previous is not None:
        previous.dispose()
    return _engine


def init_db(url: str, migrate: bool = True, *, settings=None):
    with _engine_lock:
        return _initialize_db(url, migrate, settings=settings)


def dispose_db(expected=None):
    with _engine_lock:
        _dispose_db(expected)


def get_flag(session, key: str, default: str = "") -> str:
    row = session.get(Setting, key)
    return row.value if row else default


def set_flag(session, key: str, value: str):
    row = session.get(Setting, key)
    if row:
        row.value = value
    else:
        session.add(Setting(key=key, value=value))
    session.commit()
