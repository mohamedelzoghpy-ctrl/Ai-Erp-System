"""Add request correlation IDs to error logs.

Revision ID: req2026112401
Revises: plat2026112201
Create Date: 2026-11-24
"""
from alembic import op
import sqlalchemy as sa

revision = "req2026112401"
down_revision = "plat2026112201"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("error_logs", sa.Column("request_id", sa.String(length=32), nullable=True))
    op.create_index("ix_error_logs_request_id", "error_logs", ["request_id"])


def downgrade() -> None:
    op.drop_index("ix_error_logs_request_id", table_name="error_logs")
    op.drop_column("error_logs", "request_id")
