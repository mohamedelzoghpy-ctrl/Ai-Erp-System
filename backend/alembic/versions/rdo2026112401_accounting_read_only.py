"""Add company-scoped accounting read-only mode to user memberships.

Revision ID: rdo2026112401
Revises: req2026112401
Create Date: 2026-11-24
"""
from alembic import op
import sqlalchemy as sa

revision = "rdo2026112401"
down_revision = "req2026112401"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "user_company_memberships",
        sa.Column("accounting_read_only", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("user_company_memberships", "accounting_read_only")
