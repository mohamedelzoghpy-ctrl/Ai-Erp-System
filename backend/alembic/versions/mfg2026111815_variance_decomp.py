"""المرحلة 1 — تفكيك انحرافات التكلفة (تدقيق 2026-11-18 — خارطة SAP):

production_order_items.std_cost: التكلفة القياسية لوحدة المكوّن المجمدة عند إنشاء
أمر التصنيع — تمييز انحراف السعر (التكلفة تغيّرت) عن انحراف الاستخدام (الكمية تغيّرت).
NULL = أوامر قديمة قبل التدقيق (تتحول لاحقًا للسعر الحالي في التقرير).

Revision ID: mfg2026111815
Revises: mfg2026111814
Create Date: 2026-11-18 23:40:00.000000
"""
import sqlalchemy as sa
from alembic import op

revision = "mfg2026111815"
down_revision = "mfg2026111814"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("production_order_items", sa.Column("std_cost", sa.Numeric(14, 4), nullable=True))


def downgrade() -> None:
    op.drop_column("production_order_items", "std_cost")
