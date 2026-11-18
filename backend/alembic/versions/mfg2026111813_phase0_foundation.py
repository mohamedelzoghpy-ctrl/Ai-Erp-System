"""المرحلة 0 من خارطة التصنيع (تدقيق 2026-11-18 — خارطة SAP):

- production_orders.cost_center_id: مركز تكلفة الأمر يُختم على كل قيوده
- production_byproducts.value_applied: القيمة المخصومة فعلاً من WIP (أساس residual صحيح
  بدل افتراض qty×unit_value الذي يخالف min(bp_value, batch_cost) في قيد الائتمان)
- companies.mfg_wip_code / mfg_scrap_code / mfg_variance_code: خرائط حسابات التصنيع
  لكل شركة (كانت ثوابت وحدة 1130/5600 لا تُعاد خرائطها لأشجار مختلفة)

كل الأعمدة nullable/بقيم افتراضية — صفر تغيير سلوكي على البيانات القائمة.

Revision ID: mfg2026111813
Revises: idx2026111812
Create Date: 2026-11-18 22:30:00.000000
"""
import sqlalchemy as sa
from alembic import op

revision = "mfg2026111813"
down_revision = "idx2026111812"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "production_orders",
        sa.Column("cost_center_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_production_orders_cost_center",
        "production_orders",
        "cost_centers",
        ["cost_center_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "production_byproducts",
        sa.Column("value_applied", sa.Numeric(14, 2), nullable=True),
    )
    op.add_column("companies", sa.Column("mfg_wip_code", sa.String(length=20), nullable=False, server_default="1130"))
    op.add_column("companies", sa.Column("mfg_scrap_code", sa.String(length=20), nullable=False, server_default="5600"))
    op.add_column("companies", sa.Column("mfg_variance_code", sa.String(length=20), nullable=False, server_default="5600"))


def downgrade() -> None:
    op.drop_column("companies", "mfg_variance_code")
    op.drop_column("companies", "mfg_scrap_code")
    op.drop_column("companies", "mfg_wip_code")
    op.drop_column("production_byproducts", "value_applied")
    op.drop_constraint("fk_production_orders_cost_center", "production_orders", type_="foreignkey")
    op.drop_column("production_orders", "cost_center_id")
