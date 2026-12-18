import os

import psycopg
import pytest
from alembic import command
from alembic.config import Config

from agentos_distribution.adapters.migrations import upgrade
from agentos_distribution.settings import Settings
from tests.integration.conftest import MODULE_ROOT, create_database, drop_database
from tests.integration.helpers import libpq

pytestmark = pytest.mark.integration

TABLES = [
    "alembic_version",
    "approvals",
    "audit_events",
    "channel_evidence",
    "channels",
    "credentials",
    "event_inbox",
    "invocations",
]


def tables(url: str) -> list[str]:
    with psycopg.connect(libpq(url)) as conn:
        rows = conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
        ).fetchall()
    return [row[0] for row in rows]


def test_migrations_upgrade_downgrade_and_upgrade_again(backing_services: tuple[str, str]) -> None:
    admin_url = backing_services[0]
    name = f"distribution_migrations_{os.getpid()}"
    drop_database(admin_url, name)
    url = create_database(admin_url, name)
    try:
        settings = Settings(database_url=url, migrations_path=MODULE_ROOT / "migrations")
        upgrade(settings)
        assert tables(url) == TABLES
        config = Config()
        config.set_main_option("script_location", str(settings.migrations_path))
        config.attributes["database_url"] = url
        command.downgrade(config, "base")
        assert tables(url) == ["alembic_version"]
        upgrade(settings)
        assert tables(url) == TABLES
    finally:
        drop_database(admin_url, name)
