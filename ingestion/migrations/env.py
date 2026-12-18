"""Alembic environment. The URL comes from `agentos-ingestion migrate` or the settings."""

from alembic import context
from sqlalchemy import create_engine, pool

from agentos_ingestion.adapters.tables import metadata

config = context.config


def _url() -> str:
    url = config.attributes.get("url")
    if url:
        return str(url)
    from agentos_service_kit import read_secret

    from agentos_ingestion.config import load_settings

    settings = load_settings()
    return settings.database_url(read_secret(settings.secrets_dir / "db_password"))


def run() -> None:
    engine = create_engine(_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run()
