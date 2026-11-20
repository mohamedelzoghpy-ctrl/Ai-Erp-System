"""خرائط حساب مخزون الخامات لكل شركة (تدقيق 2026-11-19):

companies.mfg_inventory_code — كان 1101 ثابتًا في مواقع تتجاوز خرائط التصنيع
(add/delete_production_cost وqc.py) خلافًا لـwip/scrap/variance المُخّرطة.

Revision ID: mfg2026111917
Revises: mfg2026111816
Create Date: 2026-11-19 22:00:00.000000
"""
import sqlalchemy as sa
from alembic import op

revision = "mfg2026111917"
down_revision = "mfg2026111816"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("companies", sa.Column("mfg_inventory_code", sa.String(20), nullable=False, server_default="1101"))


def downgrade() -> None:
    op.drop_column("companies", "mfg_inventory_code")
