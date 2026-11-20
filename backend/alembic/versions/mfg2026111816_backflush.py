"""المرحلة 1 تكملة — backflush (تدقيق 2026-11-18 — خارطة SAP):

products.backflush_enabled: تأكيد الإنتاج يصرف الخامات آليًا بالقائمة
(بدون صرف مسبق) — نمط Backflush القياسي للمنتجات أحادية المستوى.

Revision ID: mfg2026111816
Revises: mfg2026111815
Create Date: 2026-11-19 00:20:00.000000
"""
import sqlalchemy as sa
from alembic import op

revision = "mfg2026111816"
down_revision = "mfg2026111815"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("products", sa.Column("backflush_enabled", sa.Boolean(), nullable=False, server_default="false"))


def downgrade() -> None:
    op.drop_column("products", "backflush_enabled")
