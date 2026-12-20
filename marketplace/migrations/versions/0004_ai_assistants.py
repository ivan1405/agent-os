"""Remove existing local coding-tool projections from the agent catalog.

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE agent_projections SET kind = 'assistant'
        WHERE kind = 'external' AND tags @> '["coding-agent", "imported"]'::jsonb
          AND provider IN ('Anthropic', 'OpenAI', 'GitHub')
        """
    )


def downgrade() -> None:
    op.execute("UPDATE agent_projections SET kind = 'external' WHERE kind = 'assistant'")
