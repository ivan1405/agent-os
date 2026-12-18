from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect

from agentos_governance.adapters.tables import metadata
from agentos_governance.cli import alembic_config


def test_migrations_match_the_tables_and_downgrade_cleanly(database_url: str) -> None:
    engine = create_engine(database_url)
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []
    command.downgrade(alembic_config(database_url), "base")
    assert inspect(engine).get_table_names() == ["alembic_version"]
    command.upgrade(alembic_config(database_url), "head")
    assert sorted(inspect(engine).get_table_names()) == [
        "agent_versions",
        "alembic_version",
        "approvals",
        "audit_events",
        "evaluation_results",
        "event_inbox",
        "event_outbox",
        "policies",
    ]
    engine.dispose()
