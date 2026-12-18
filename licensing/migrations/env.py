from alembic import context
from sqlalchemy import create_engine, pool

from agentos_licensing.adapters.tables import metadata

config = context.config


def _url() -> object:
    url = config.attributes.get("url")
    if url is None:
        from agentos_licensing.config import Settings

        url = Settings.from_env().database_url
    return url


def run_migrations() -> None:
    engine = create_engine(_url(), poolclass=pool.NullPool)  # type: ignore[call-overload]
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=metadata, compare_type=True)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


run_migrations()
