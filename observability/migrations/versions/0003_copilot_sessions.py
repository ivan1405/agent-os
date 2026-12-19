"""Sessions imported from GitHub Copilot CLI

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_sessions_source", "sessions", type_="check")
    op.create_check_constraint(
        "ck_sessions_source", "sessions", "source IN ('claude_code', 'codex', 'copilot')"
    )


def downgrade() -> None:
    op.drop_constraint("ck_sessions_source", "sessions", type_="check")
    op.create_check_constraint(
        "ck_sessions_source", "sessions", "source IN ('claude_code', 'codex')"
    )
