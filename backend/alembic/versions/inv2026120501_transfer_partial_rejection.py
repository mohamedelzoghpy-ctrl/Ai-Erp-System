"""Track rejected transfer quantities separately from accepted receipts.

Revision ID: inv2026120501
Revises: rdo2026112401
Create Date: 2026-12-05 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "inv2026120501"
down_revision = "rdo2026112401"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "stock_transfer_items",
        sa.Column("rejected_quantity", sa.Numeric(12, 3), nullable=False, server_default="0"),
    )
    op.create_check_constraint(
        "ck_transfer_item_resolved_quantity",
        "stock_transfer_items",
        "received_quantity + rejected_quantity <= quantity",
    )


def downgrade() -> None:
    op.drop_constraint("ck_transfer_item_resolved_quantity", "stock_transfer_items", type_="check")
    op.drop_column("stock_transfer_items", "rejected_quantity")
