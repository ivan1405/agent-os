import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, make_url, text

from agentos_observability.adapters.tables import metadata

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[2]


def test_migrations_match_the_models_and_downgrade_cleanly(database_admin_url: str) -> None:
    name = f"observability_migrations_{uuid.uuid4().hex[:8]}"
    admin = create_engine(database_admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = make_url(database_admin_url).set(database=name)
    config = Config(str(ROOT / "alembic.ini"))
    config.attributes["url"] = url
    engine = create_engine(url)
    try:
        command.upgrade(config, "head")
        with engine.connect() as conn:
            assert compare_metadata(MigrationContext.configure(conn), metadata) == []
            assert "runs" in inspect(conn).get_table_names()
        command.downgrade(config, "base")
        with engine.connect() as conn:
            assert inspect(conn).get_table_names() == ["alembic_version"]
        command.upgrade(config, "head")
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()
