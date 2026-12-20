"""Store derived project display metadata and scrub raw cwd paths from source_files.parser_state.

Revision ID: 0005
Revises: 0004
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from agentos_ingestion.domain import identity
from agentos_ingestion.domain.project_meta import basename_from_path

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("display_name", sa.Text(), nullable=True))
    op.add_column("projects", sa.Column("repository", sa.Text(), nullable=True))
    op.add_column("projects", sa.Column("remote_host", sa.Text(), nullable=True))
    op.add_column("projects", sa.Column("branch", sa.Text(), nullable=True))

    # Backfill display_name (folder basename only) from any legacy parser_state->>'project'
    # entries before scrubbing raw paths from source_files.parser_state.
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            """
            SELECT DISTINCT sf.tenant_id, src.kind, sf.parser_state->>'project' AS raw_project
            FROM source_files sf
            JOIN sources src
              ON src.id = sf.source_id
             AND src.tenant_id = sf.tenant_id
            WHERE sf.parser_state ? 'project'
            """
        )
    ).all()
    for tenant_id, kind, raw_project in rows:
        name = basename_from_path(raw_project)
        if name and isinstance(raw_project, str) and raw_project:
            key = identity.project_key(tenant_id, kind, raw_project)
            bind.execute(
                sa.text(
                    "UPDATE projects SET display_name = :name "
                    "WHERE tenant_id = :tenant_id AND project_key = :project_key "
                    "AND display_name IS NULL"
                ),
                {"name": name, "tenant_id": tenant_id, "project_key": key},
            )

    op.execute(
        "UPDATE source_files SET parser_state = parser_state - 'project' "
        "WHERE parser_state ? 'project'"
    )


def downgrade() -> None:
    op.drop_column("projects", "branch")
    op.drop_column("projects", "remote_host")
    op.drop_column("projects", "repository")
    op.drop_column("projects", "display_name")
