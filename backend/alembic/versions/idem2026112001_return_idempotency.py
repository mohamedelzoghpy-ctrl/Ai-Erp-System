"""Add idempotency keys to sales and purchase returns.

Revision ID: idem2026112001
Revises: idx2026111918
Create Date: 2026-11-20
"""
from alembic import op
import sqlalchemy as sa

revision = "idem2026112001"
down_revision = "idx2026111918"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("sales_returns", "purchase_returns"):
        with op.batch_alter_table(table) as batch_op:
            batch_op.add_column(sa.Column("idempotency_key", sa.String(length=128), nullable=True))
            batch_op.add_column(sa.Column("request_fingerprint", sa.String(length=64), nullable=True))
            batch_op.create_unique_constraint(
                f"uq_{table}_company_idempotency",
                ["company_id", "idempotency_key"],
            )


def downgrade() -> None:
    for table in ("purchase_returns", "sales_returns"):
        with op.batch_alter_table(table) as batch_op:
            batch_op.drop_constraint(f"uq_{table}_company_idempotency", type_="unique")
            batch_op.drop_column("request_fingerprint")
            batch_op.drop_column("idempotency_key")
