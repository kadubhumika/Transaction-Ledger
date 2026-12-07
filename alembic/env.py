
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from backend.config import settings
from backend.database import Base

# Import every model module so Base.metadata knows every table (used by
# `alembic check` and the "models match migrations" test).
import backend.models                # noqa: F401
import backend.bank_account_models   # noqa: F401
import backend.transaction_models    # noqa: F401
import backend.transfer_models       # noqa: F401
import backend.ledger_models
import backend.beneficiary_models
import backend.recurring_models  # noqa: F401

config = context.config

if config.config_file_name is not None:
    # disable_existing_loggers=False: do not silence the app's own loggers when
    # migrations are run from inside another process (tests, startup check).
    fileConfig(config.config_file_name, disable_existing_loggers=False)

# "%" must be doubled for ConfigParser (passwords can contain it)
config.set_main_option("sqlalchemy.url", settings.sqlalchemy_url.replace("%", "%%"))

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """`alembic upgrade head --sql`: print the SQL instead of running it."""
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,       # notice Integer -> Numeric changes
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
