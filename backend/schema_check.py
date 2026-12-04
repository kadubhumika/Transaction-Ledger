
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from backend.config import PROJECT_ROOT
from backend.database import engine


def alembic_config() -> Config:
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(PROJECT_ROOT) / "alembic"))
    return cfg


def expected_revision() -> str:
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def current_revision(bind=engine):
    if not inspect(bind).has_table("alembic_version"):
        return None
    with bind.connect() as conn:
        return conn.execute(text("SELECT version_num FROM alembic_version")).scalar()


def check_schema_is_current(bind=engine) -> None:
    expected, current = expected_revision(), current_revision(bind)
    if current != expected:
        raise RuntimeError(
            f"Database schema is out of date (database: {current or 'not migrated'}, "
            f"code needs: {expected}).\n"
            "Run this once, then start the app again:\n"
            "    alembic upgrade head"
        )
