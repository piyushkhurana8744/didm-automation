"""Explicit continuous worker ownership. Session lock is not exactly-once delivery."""
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps

from sqlalchemy import text

from .db_runtime import DatabaseConfigurationError, MaintenanceActive, check_traffic

WORKER_LOCK = 7340213
_current_gate = ContextVar("worker_operation_gate", default=None)


class WorkGate:
    """Process admission/drain gate; durable claims remain the cross-process fence."""
    def __init__(self, settings, owner=None):
        self.settings, self.owner = settings, owner
        self.stopping = False
        self.active = 0
        self.condition = threading.Condition()

    def check(self, *, check_owner=True):
        if self.stopping:
            raise MaintenanceActive()
        check_traffic(self.settings)
        if check_owner and self.owner is not None:
            try:
                self.owner.check()
            except Exception:
                self.stop()
                raise

    @contextmanager
    def operation(self):
        self.check()
        if _current_gate.get() is self:
            yield
            return
        with self.condition:
            self.check(check_owner=False)
            self.active += 1
        token = _current_gate.set(self)
        try:
            yield
        finally:
            _current_gate.reset(token)
            with self.condition:
                self.active -= 1
                self.condition.notify_all()

    def stop(self):
        with self.condition:
            self.stopping = True
            self.condition.notify_all()

    def drain(self, timeout=15):
        with self.condition:
            return self.condition.wait_for(lambda: self.active == 0, timeout=timeout)


def check_work_allowed(*, check_owner=True):
    gate = _current_gate.get()
    if gate is not None:
        gate.check(check_owner=check_owner)


def before_external():
    # Recheck at the actual boundary, after any reads/queueing and before a fake
    # or real provider. This cannot revoke a request accepted after the check.
    check_work_allowed()
    from .claim_runtime import assert_current_claim
    assert_current_claim()



class WorkerOwner:
    def __init__(self, settings):
        self.settings = settings
        self.engine = self.connection = None
        self.pid = None
        self.lost = False
        self.attempted = False
        self.mutex = threading.Lock()

    def acquire(self):
        if self.attempted:
            raise DatabaseConfigurationError("Ownership acquisition requires a new worker process.")
        self.attempted = True
        s = self.settings
        check_traffic(s)
        if s.execution_role != "worker" or not s.worker_enabled or not s.worker_owner_id:
            raise DatabaseConfigurationError("Explicit worker role, enablement and owner ID required.")
        from .db import make_engine
        from .db_runtime import PoolConfig
        self.engine = make_engine(s.database_url, settings=s, pool_config=PoolConfig(1, 0, 5, 5, 1800))
        try:
            self.connection = self.engine.connect()
            if self.connection.dialect.name != "postgresql":
                raise DatabaseConfigurationError("Continuous ownership requires PostgreSQL advisory locks.")
            if not self.connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": WORKER_LOCK}):
                raise DatabaseConfigurationError("Another automation worker owns the database.")
            self.pid = self.connection.scalar(text("""SELECT pg_backend_pid() WHERE EXISTS (
                    SELECT FROM pg_catalog.pg_locks WHERE locktype='advisory'
                    AND pid=pg_backend_pid() AND granted AND mode='ExclusiveLock'
                    AND classid::bigint=:high AND objid::bigint=:low AND objsubid=1
                    AND database=(SELECT oid FROM pg_catalog.pg_database WHERE datname=current_database()))"""),
                    {"high": (WORKER_LOCK >> 32) & 0xffffffff, "low": WORKER_LOCK & 0xffffffff})
            if self.pid is None:
                raise DatabaseConfigurationError("Worker lock was not observed")
            self.connection.commit()
            self.lost = False
        except BaseException:
            self.close()
            raise

    def check(self):
        check_traffic(self.settings)
        with self.mutex:
            if self.lost or self.connection is None or self.connection.invalidated:
                self.lost = True
                raise MaintenanceActive()
            try:
                pid = self.connection.scalar(text("""SELECT pg_backend_pid() WHERE EXISTS (
                    SELECT FROM pg_catalog.pg_locks WHERE locktype='advisory'
                    AND pid=pg_backend_pid() AND granted AND mode='ExclusiveLock'
                    AND classid::bigint=:high AND objid::bigint=:low AND objsubid=1
                    AND database=(SELECT oid FROM pg_catalog.pg_database WHERE datname=current_database()))"""),
                    {"high": (WORKER_LOCK >> 32) & 0xffffffff, "low": WORKER_LOCK & 0xffffffff})
                self.connection.commit()
                if pid is None or pid != self.pid:
                    raise MaintenanceActive()
            except BaseException:
                self.lost = True  # no silent reconnect/reacquire/takeover
                raise MaintenanceActive() from None

    def close(self):
        self.lost = True
        with self.mutex:
            connection, engine = self.connection, self.engine
            self.connection = self.engine = None
            self.lost = True
            try:
                if connection is not None:
                    connection.close()
            finally:
                if engine is not None:
                    from .db import halt_engine
                    halt_engine(engine)


def protect_methods(service, settings, names, owner=None, gate=None):
    """Recheck background work when executed, not only when enqueued by HTTP."""
    gate = gate or getattr(service, "_work_gate", None) or WorkGate(settings, owner)
    service._work_gate = gate
    if owner is not None:
        gate.owner = owner
    for name in names:
        original = getattr(service, name, None)
        if original is None:
            continue
        def guarded(*args, _method=original, **kwargs):
            with gate.operation():
                return _method(*args, **kwargs)
        setattr(service, name, wraps(original)(guarded))


class AutomationFence:
    """Serialize campaign entry points across backends using one explicit extra connection.

    This protects concurrent runs on one PostgreSQL authority, not an external operation
    that outlives a lost lock connection. Such ambiguous outcomes require reconciliation.
    """
    KEY = 7340214

    def __init__(self, settings):
        self.settings = settings
        self.engine = None
        self.local = threading.local()
        self.mutex = threading.Lock()

    def wrap(self, method):
        @wraps(method)
        def run(*args, **kwargs):
            check_traffic(self.settings)
            if self.settings.database_url.startswith("sqlite") or getattr(self.local, "active", False):
                return method(*args, **kwargs)
            with self.mutex:
                if self.engine is None:
                    from .db import make_engine
                    from .db_runtime import PoolConfig
                    self.engine = make_engine(self.settings.database_url, settings=self.settings,
                                              pool_config=PoolConfig(1, 0, 5, 5, 1800))
            with self.engine.begin() as conn:
                if not conn.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": self.KEY}):
                    raise MaintenanceActive()
                self.local.active = True
                try:
                    return method(*args, **kwargs)
                finally:
                    self.local.active = False
        return run

    def close(self):
        if self.engine is not None:
            from .db import halt_engine
            halt_engine(self.engine)
            self.engine = None
