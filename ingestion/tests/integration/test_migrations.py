import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from agentos_ingestion.adapters.tables import metadata
from agentos_ingestion.domain import identity

pytestmark = pytest.mark.integration

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


def test_migrated_schema_matches_table_definitions(database_url: str) -> None:
    engine = create_engine(database_url, poolclass=NullPool)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), metadata)
        version = conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
    engine.dispose()
    assert (diff, version) == ([], "0005")


def test_migration_0005_backfills_display_name_and_scrubs_parser_state(database_url: str) -> None:
    cfg = Config(str(ALEMBIC_INI))
    cfg.attributes["url"] = database_url
    command.downgrade(cfg, "0004")

    tenant_id = uuid.uuid4()
    source_id = uuid.uuid4()
    file_id = uuid.uuid4()
    raw_cwd = "/Users/alice/repos/agent-os"
    key = identity.project_key(tenant_id, "codex", raw_cwd)

    engine = create_engine(database_url, poolclass=NullPool)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO sources (id, tenant_id, name, kind, root, simulated, enabled, created_by) "
                "VALUES (:id, :tenant, 'codex', 'codex', 'codex', false, true, 'ada')"
            ),
            {"id": source_id, "tenant": tenant_id},
        )
        conn.execute(
            text(
                "INSERT INTO source_files "
                "(id, tenant_id, source_id, file_id, relative_path, generation, byte_offset, "
                "line_no, size, mtime_ns, inode, device, head_digest, head_len, status, "
                "parser_state) "
                "VALUES (:id, :tenant, :source, 'fil_1', '2026/s.jsonl', 1, 0, 0, 0, 0, 1, 1, "
                "'', 0, 'active', CAST(:state AS jsonb))"
            ),
            {
                "id": file_id,
                "tenant": tenant_id,
                "source": source_id,
                "state": f'{{"session_id": "s1", "project": "{raw_cwd}"}}',
            },
        )
        conn.execute(
            text(
                "INSERT INTO projects (tenant_id, project_key, kind) "
                "VALUES (:tenant, :key, 'codex')"
            ),
            {"tenant": tenant_id, "key": key},
        )

    command.upgrade(cfg, "0005")

    with engine.connect() as conn:
        display_name = conn.execute(
            text("SELECT display_name FROM projects WHERE tenant_id = :t AND project_key = :k"),
            {"t": tenant_id, "k": key},
        ).scalar_one()
        state = conn.execute(
            text("SELECT parser_state FROM source_files WHERE id = :id"),
            {"id": file_id},
        ).scalar_one()
    engine.dispose()

    assert display_name == "agent-os"
    assert state == {"session_id": "s1"}
