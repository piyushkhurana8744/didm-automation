"""Runs the Alembic migrations from code, so the app, the tests and the command line all build the same schema."""
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text

ROOT = Path(__file__).resolve().parent.parent
MIGRATION_LOCK = 7340212  # PostgreSQL advisory lock id: only one process migrates at a time


def alembic_config(url: str | None = None) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    if url:
        cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def upgrade_head(engine, *, owner_role=False) -> None:
    cfg = alembic_config()
    with engine.begin() as conn:
        if owner_role:
            # Fixed identifier, never interpolate an environment-supplied role into SQL.
            conn.execute(text("SET LOCAL ROLE didm_automation_owner"))
        if conn.dialect.name == "postgresql":
            # Two instances starting together (or a pre-deploy step racing a start) wait for each other;
            # the second then finds nothing to do. Released when this transaction ends.
            conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": MIGRATION_LOCK})
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")


def schema_status(engine) -> dict:
    """The database's migration revision next to the code's, for the readiness check."""
    head = ScriptDirectory.from_config(alembic_config()).get_current_head()
    with engine.connect() as conn:
        current = MigrationContext.configure(conn).get_current_revision()
    return {"current": current, "head": head, "up_to_date": current == head}


def operator_engine(url):
    """Shared explicit migration gate for both supported operator entry points."""
    from .db_runtime import DatabaseConfigurationError, enabled, environment
    from .db import make_engine
    production = environment() == "production"
    if production:
        from sqlalchemy.engine import make_url
        if not enabled("DIDM_MIGRATION_APPROVED"):
            raise DatabaseConfigurationError("Explicit production migration approval required.")
        try:
            if make_url(url).username == "didm_automation_user":
                raise ValueError()
        except Exception:
            raise DatabaseConfigurationError("Use a separate authorized migration login.") from None
    from sqlalchemy.engine import make_url
    owner_role = production and make_url(url).database == "didm_automation_db"
    return make_engine(url, operator=True), owner_role


def main():
    from .config import settings
    eng, owner_role = operator_engine(settings.database_url)
    try:
        upgrade_head(eng, owner_role=owner_role)
        print(schema_status(eng))
    finally:
        eng.dispose()


if __name__ == "__main__":
    main()
