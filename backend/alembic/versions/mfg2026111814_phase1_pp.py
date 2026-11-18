"""المرحلة 1 — دفعة أولى من نضج PP (تدقيق 2026-11-18 — خارطة SAP):

- products.lead_time_days: زمن التسليم (يوم) — إزاحة توريد/إنتاج في MRP الزمني
- products.min_order_qty: أرضية كمية التوريد/الإنتاج (lot floor)
- sales_orders.required_date: تاريخ حاجة العميل — أساس دلاء الجدولة الزمنية
- production_orders.priority: أولوية الجدولة (5 افتراضي، 1 أعلى)

كلها إضافية بقيم افتراضية محايدة — صفر تغيير سلوكي.

Revision ID: mfg2026111814
Revises: mfg2026111813
Create Date: 2026-11-18 23:10:00.000000
"""
import sqlalchemy as sa
from alembic import op

revision = "mfg2026111814"
down_revision = "mfg2026111813"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("products", sa.Column("lead_time_days", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("products", sa.Column("min_order_qty", sa.Numeric(12, 3), nullable=False, server_default="0"))
    op.add_column("sales_orders", sa.Column("required_date", sa.Date(), nullable=True))
    op.add_column("production_orders", sa.Column("priority", sa.Integer(), nullable=False, server_default="5"))
    op.create_check_constraint("ck_production_order_priority", "production_orders", "priority BETWEEN 1 AND 9")


def downgrade() -> None:
    op.drop_constraint("ck_production_order_priority", "production_orders", type_="check")
    op.drop_column("production_orders", "priority")
    op.drop_column("sales_orders", "required_date")
    op.drop_column("products", "min_order_qty")
    op.drop_column("products", "lead_time_days")
