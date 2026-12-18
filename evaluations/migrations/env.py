from alembic import context
from sqlalchemy import create_engine

from agentos_evaluations.adapters.tables import metadata


def run_migrations() -> None:
    url = context.config.attributes.get("url")
    if url is None:
        from agentos_evaluations.settings import Settings

        url = Settings.from_env().database_url()
    engine = create_engine(url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run_migrations()
