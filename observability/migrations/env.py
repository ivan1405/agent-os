from alembic import context
from sqlalchemy import URL, create_engine, make_url, pool

from agentos_observability.adapters.tables import metadata
from agentos_observability.settings import Settings

config = context.config


def _url() -> URL:
    configured = config.attributes.get("url")
    if isinstance(configured, URL):
        return configured
    if isinstance(configured, str):
        return make_url(configured)
    return Settings.from_env().database_url()


def run_migrations_online() -> None:
    engine = create_engine(_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    raise SystemExit("offline migrations are not supported")
run_migrations_online()
