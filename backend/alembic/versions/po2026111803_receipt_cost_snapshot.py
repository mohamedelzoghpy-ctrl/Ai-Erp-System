"""حفظ لقطة تكلفة ومخزون المنتج قبل أول استلام لأمر الشراء.

Revision ID: po2026111803
Revises: notif2026111802
Create Date: 2026-11-18 14:30:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "po2026111803"
down_revision = "notif2026111802"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("purchase_order_items", sa.Column("cost_price_before_receipt", sa.Numeric(12, 2), nullable=True))
    op.add_column("purchase_order_items", sa.Column("stock_quantity_before_receipt", sa.Numeric(12, 3), nullable=True))
    op.add_column("purchase_order_items", sa.Column("stock_movement_id_before_receipt", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("purchase_order_items", "stock_movement_id_before_receipt")
    op.drop_column("purchase_order_items", "stock_quantity_before_receipt")
    op.drop_column("purchase_order_items", "cost_price_before_receipt")
