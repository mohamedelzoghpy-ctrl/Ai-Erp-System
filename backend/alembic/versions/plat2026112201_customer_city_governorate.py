"""العملاء: عمودا المدينة والمحافظة (اختياريان) — للإضافة السريعة من نقطة البيع.

Revision ID: plat2026112201
Revises: doc2026112001
Create Date: 2026-11-22 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "plat2026112201"
down_revision = "doc2026112001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("customers", sa.Column("city", sa.String(length=80), nullable=True))
    op.add_column("customers", sa.Column("governorate", sa.String(length=80), nullable=True))


def downgrade() -> None:
    op.drop_column("customers", "governorate")
    op.drop_column("customers", "city")
