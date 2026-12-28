from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from news_agent.alerts import storage as alert_storage  # noqa: F401
from news_agent.discovery import delivery as discovery_delivery  # noqa: F401
from news_agent.discovery import models as discovery_models  # noqa: F401
from news_agent.settings import get_settings
from news_agent.storage.models import Base
from news_agent.v2 import feedback as v2_feedback  # noqa: F401
from news_agent.v2 import models as v2_models  # noqa: F401

config = context.config
settings = get_settings()
config.set_main_option("sqlalchemy.url", settings.sync_database_url)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=settings.sync_database_url,
        target_metadata=target_metadata,
        literal_binds=True,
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
        context.configure(connection=connection, target_metadata=target_metadata)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
