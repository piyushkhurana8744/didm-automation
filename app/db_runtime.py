"""Fail-closed database policy. No connections or application imports at module load."""
import hashlib
import ipaddress
import os
import random
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.engine import make_url
from sqlalchemy.exc import TimeoutError as PoolTimeout

from .postgresql_ca import selfhost_connect_args


class DatabaseConfigurationError(ValueError):
    pass


class DatabaseUnavailable(RuntimeError):
    def __init__(self, category="unavailable"):
        self.category = category
        super().__init__(f"Database unavailable ({category}).")


class MaintenanceActive(RuntimeError):
    def __init__(self):
        super().__init__("Application temporarily unavailable.")


def environment():
    # Hosting signals take precedence: a production Vercel deployment cannot opt into dev.
    hosted = os.getenv("VERCEL_ENV", "").lower()
    explicit = os.getenv("DIDM_ENV", "development").lower()
    if hosted in {"production", "preview"}:
        return hosted
    if explicit not in {"development", "test", "preview", "production"}:
        raise DatabaseConfigurationError("Invalid DIDM_ENV.")
    return explicit


def enabled(name):
    return os.getenv(name, "false").lower() in {"true", "1", "yes", "on"}


def check_traffic(settings=None):
    detected = environment()
    env = detected if detected in {"production", "preview"} else (getattr(settings, "runtime_environment", None) or detected)
    if enabled("DIDM_MAINTENANCE") or getattr(settings, "maintenance", False):
        raise MaintenanceActive()
    if env == "preview":
        # Preview must be deliberately isolated; never accept copied PostgreSQL credentials.
        raise MaintenanceActive()


def category(exc):
    original = getattr(exc, "orig", exc)
    state = getattr(original, "sqlstate", None)
    message = str(original).lower()  # classification only; never return/log this text
    if type(original).__name__ in {"IntegrityError", "DataError"}:
        return "transaction"
    if state and state.startswith("28"):
        return "authentication"
    if any(word in message for word in ("certificate", "ssl", "tls", "channel binding")):
        return "tls"
    if "password authentication" in message or "no password supplied" in message:
        return "authentication"
    if isinstance(exc, PoolTimeout):
        return "pool_exhausted"
    if "timeout" in message or "timed out" in message:
        return "connection_timeout"
    if state and state.startswith("42"):
        return "schema"
    if state and state.startswith(("23", "40", "25")):
        return "transaction"
    if (state and state.startswith("08")) or any(word in message for word in
        ("connection refused", "connection is closed", "server closed", "connection lost", "connection reset", "could not connect")):
        return "connection_lost"
    if "no such table" in message or "syntax error" in message:
        return "schema"
    return "transaction"


class Circuit:
    """Local only: auth/TLS stays open until process/config replacement. No automatic probe."""
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.until = 0
        self.failure = None
        self.lock = threading.Lock()
        self.connect_lock = threading.Lock()

    def check(self):
        with self.lock:
            if self.failure and self.clock() < self.until:
                raise DatabaseUnavailable(self.failure)

    def fail(self, kind):
        if kind not in {"authentication", "tls", "connection_timeout", "connection_lost"}:
            return
        with self.lock:
            self.failure = kind
            self.until = float("inf") if kind in {"authentication", "tls"} else self.clock() + 5


_circuits = {}
_circuits_lock = threading.Lock()


def connection_circuit(url, connect_args):
    # Share auth failure suppression across ordinary/coordination pools in this process.
    key = hashlib.sha256((url.render_as_string(hide_password=False) +
                          repr(sorted(connect_args.items()))).encode()).digest()
    with _circuits_lock:
        return _circuits.setdefault(key, Circuit())


def safe_read(operation, *, sleep=time.sleep):
    """Opt-in only for independent idempotent reads; never wrap a transaction or side effect.

    Operation must open/close its own connection. No automatic retry in Session/commit paths.
    """
    for attempt in range(2):
        try:
            return operation()
        except DatabaseUnavailable as exc:
            if attempt or exc.category not in {"connection_lost", "connection_timeout"}:
                raise
            sleep(random.uniform(5, 7))


def integer(name, default, minimum, maximum):
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        raise DatabaseConfigurationError(f"Invalid {name}.") from None
    if not minimum <= value <= maximum:
        raise DatabaseConfigurationError(f"Invalid {name}.")
    return value


@dataclass(frozen=True)
class PoolConfig:
    size: int
    overflow: int
    timeout: int
    connect_timeout: int
    recycle: int

    @classmethod
    def load(cls):
        config = cls(integer("DB_POOL_SIZE", 2, 1, 12),
                     integer("DB_MAX_OVERFLOW", 0, 0, 11),
                     integer("DB_POOL_TIMEOUT", 5, 1, 60),
                     integer("DB_CONNECT_TIMEOUT", 5, 1, 60),
                     integer("DB_POOL_RECYCLE", 1800, 30, 86400))
        if config.size + config.overflow > 12:
            raise DatabaseConfigurationError("Per-process pool exceeds application budget.")
        return config


def connection_policy(raw, *, env=None, operator=False):
    detected = environment()
    env = detected if detected in {"production", "preview"} else (env or detected)
    try:
        url = make_url(raw)
        if url.drivername in {"postgres", "postgresql"}:
            url = url.set(drivername="postgresql+psycopg")
        if url.drivername == "sqlite":
            if env == "production":
                raise ValueError()
            return url, {}
        if url.drivername != "postgresql+psycopg" or env == "preview":
            raise ValueError()
        if not url.host or not url.database or not url.username or not url.password:
            raise ValueError()
        if url.port is not None and not 1 <= url.port <= 65535:
            raise ValueError()
        allowed = {"sslmode", "sslrootcert", "channel_binding", "connect_timeout", "application_name", "gssencmode", "require_auth"}
        if set(url.query) - allowed or any(not isinstance(v, str) for v in url.query.values()):
            raise ValueError()
        if any(k.startswith("PG") for k in os.environ):
            # libpq service/pass files, options and SSL variables can change omitted defaults.
            raise DatabaseConfigurationError("Unexpected libpq PG* environment override.")
        args = dict(url.query)
        if args.get("require_auth", "scram-sha-256") != "scram-sha-256":
            raise ValueError()
        if args.get("gssencmode", "disable") != "disable":
            raise ValueError()
        args["gssencmode"] = "disable"  # libpq must negotiate TLS rather than prefer GSS encryption
        # Preserve legacy Neon URL compatibility while upgrading identity verification.
        # The connection never receives the weaker require mode.
        if url.host.lower().endswith(".neon.tech") and args.get("sslmode") == "require":
            args["sslmode"] = "verify-full"
        if env == "production":
            if args.get("sslmode", "verify-full") != "verify-full":
                raise ValueError()
            args["sslmode"] = "verify-full"
            args["sslrootcert"] = os.getenv("DB_SSL_ROOT_CERT") or args.get("sslrootcert", "system")
            if args.get("channel_binding", "require") != "require":
                raise ValueError()
            args["channel_binding"] = "require"
            if not url.host.lower().endswith(".neon.tech"):
                if url.database != "didm_automation_db":
                    raise ValueError()
                ipaddress.IPv4Address(url.host)
                if (not operator and url.username != "didm_automation_user") or (url.port or 5432) != 5432:
                    raise ValueError()
        # Never accept a URL that explicitly weakens transport verification, even in dev.
        if args.get("sslmode") and args["sslmode"] != "verify-full":
            raise ValueError()
        if env != "production":
            args.setdefault("sslmode", "verify-full")
            args.setdefault("sslrootcert", os.getenv("DB_SSL_ROOT_CERT") or "system")
        args.update(selfhost_connect_args(url, root=args.get("sslrootcert")))
        root = args.get("sslrootcert")
        if root and root != "system" and not Path(root).is_file():
            raise DatabaseConfigurationError("Configured CA bundle is unavailable.")
        from psycopg import pq
        from psycopg.conninfo import conninfo_to_dict
        if root == "system" and pq.version() < 170000:
            raise DatabaseConfigurationError("System trust requires libpq 17 or newer.")
        args["connect_timeout"] = str(PoolConfig.load().connect_timeout)
        args.setdefault("application_name", "didm-automation")
        conninfo_to_dict("", **args)  # actual installed libpq option validation; no socket
        return url.set(query={}), args
    except DatabaseConfigurationError:
        raise
    except Exception:
        raise DatabaseConfigurationError("Invalid database configuration; use PostgreSQL with verified TLS.") from None
