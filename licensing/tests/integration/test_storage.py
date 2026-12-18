from collections.abc import Iterator

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import DBAPIError

from agentos_licensing.adapters.migrations import downgrade, upgrade
from agentos_licensing.adapters.tables import metadata
from tests.integration.conftest import ALEMBIC_INI, create_database, drop_database

pytestmark = pytest.mark.integration


@pytest.fixture
def empty_database(admin_url: URL) -> Iterator[URL]:
    url = create_database(admin_url)
    try:
        yield url
    finally:
        drop_database(admin_url, url)


def test_migrations_match_the_model_and_downgrade(empty_database: URL) -> None:
    upgrade(empty_database, ALEMBIC_INI)
    engine = create_engine(empty_database)
    try:
        with engine.connect() as conn:
            assert compare_metadata(MigrationContext.configure(conn), metadata) == []
            assert sorted(inspect(conn).get_table_names()) == [
                "alembic_version",
                "event_outbox",
                "grants",
                "license_audit",
                "plans",
            ]
        downgrade(empty_database, ALEMBIC_INI)
        with engine.connect() as conn:
            assert inspect(conn).get_table_names() == ["alembic_version"]
        upgrade(empty_database, ALEMBIC_INI)
    finally:
        engine.dispose()


def test_license_audit_is_append_only(database_url: URL) -> None:
    engine = create_engine(database_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO license_audit (id, actor, action) "
                    "VALUES ('5d6c1f0e-0000-4000-8000-0000000000a1', 'user:x', 'granted')"
                )
            )
        for statement in (
            "UPDATE license_audit SET actor = 'user:y'",
            "DELETE FROM license_audit",
            "TRUNCATE license_audit",
        ):
            with pytest.raises(DBAPIError, match="append-only"), engine.begin() as conn:
                conn.execute(text(statement))
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT actor FROM license_audit")).all()
        assert [row.actor for row in rows] == ["user:x"]
    finally:
        engine.dispose()


def test_grant_constraints(database_url: URL) -> None:
    engine = create_engine(database_url)
    insert = (
        "INSERT INTO grants (id, tenant_id, entitlement, status, valid_from, valid_until, "
        "created_by, updated_by) VALUES (gen_random_uuid(), "
        "'0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01', 'finops', :status, :start, :end, 'u', 'u')"
    )
    try:
        for params in (
            {"status": "paused", "start": None, "end": None},
            {"status": "active", "start": "2027-01-02T00:00:00Z", "end": "2027-01-01T00:00:00Z"},
        ):
            with pytest.raises(DBAPIError), engine.begin() as conn:
                conn.execute(text(insert), params)
        with engine.begin() as conn:
            conn.execute(text(insert), {"status": "active", "start": None, "end": None})
        with (
            pytest.raises(DBAPIError, match="uq_grants_tenant_id_entitlement"),
            engine.begin() as conn,
        ):
            conn.execute(text(insert), {"status": "active", "start": None, "end": None})
    finally:
        engine.dispose()
