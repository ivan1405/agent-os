from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from agentos_marketplace.adapters.tables import metadata
from agentos_marketplace.config import Settings

url = context.config.attributes.get("database_url") or Settings.from_env().database_url()
engine = create_engine(url, poolclass=NullPool)
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
