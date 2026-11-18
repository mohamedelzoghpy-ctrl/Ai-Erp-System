"""Mobile sync: idempotent client reference on sales orders.

Revision ID: plat2026111204
Revises: plat2026111203
Create Date: 2026-11-12 00:00:00.000000

عمود sales_orders.client_ref: معرف فريد يولده التطبيق لكل أوردر أوفلاين —
يضمن عدم تكرار الأوردر عند إعادة المحاولة/المزامنة أكثر من مرة.
"""
from alembic import op
import sqlalchemy as sa

revision = "plat2026111204"
down_revision = "plat2026111203"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Sales-order ownership by a sales rep existed in the ORM but had no
    # migration. Add it here before acc2026111402 builds an index on rep_id.
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("sales_orders")}
    if "rep_id" not in columns:
        op.add_column(
            "sales_orders",
            sa.Column("rep_id", sa.Integer(), sa.ForeignKey("sales_reps.id", ondelete="SET NULL"), nullable=True),
        )
        op.create_index("ix_sales_orders_rep_id", "sales_orders", ["rep_id"])

    if "client_ref" not in columns:
        op.add_column("sales_orders", sa.Column("client_ref", sa.String(length=64), nullable=True))
        op.create_index("ix_sales_orders_client_ref", "sales_orders", ["client_ref"])


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("sales_orders")}
    if "client_ref" in columns:
        indexes = {index["name"] for index in inspector.get_indexes("sales_orders")}
        if "ix_sales_orders_client_ref" in indexes:
            op.drop_index("ix_sales_orders_client_ref", table_name="sales_orders")
        op.drop_column("sales_orders", "client_ref")
    if "rep_id" in columns:
        indexes = {index["name"] for index in inspector.get_indexes("sales_orders")}
        if "ix_sales_orders_rep_id" in indexes:
            op.drop_index("ix_sales_orders_rep_id", table_name="sales_orders")
        op.drop_column("sales_orders", "rep_id")
