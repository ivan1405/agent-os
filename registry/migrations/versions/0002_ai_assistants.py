"""Classify locally imported coding tools without changing their identities.

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE agents AS a SET kind = 'assistant', revision = revision + 1
        WHERE kind = 'external'
          AND a.provenance->>'source' = 'manual'
          AND (
            EXISTS (
              SELECT 1 FROM idempotency_keys AS k
              WHERE k.tenant_id = a.tenant_id AND k.resource_id = a.id
                AND k.scope = 'agents.register' AND k.key LIKE 'discovered:%'
            )
            OR (
              a.tags @> '["coding-agent", "imported"]'::jsonb
              AND a.provider IN ('Anthropic', 'OpenAI', 'GitHub')
            )
          )
        """
    )


def downgrade() -> None:
    op.execute(
        "UPDATE agents SET kind = 'external', revision = revision + 1 WHERE kind = 'assistant'"
    )
