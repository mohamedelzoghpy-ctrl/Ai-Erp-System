"""عدّاد الإخفاقات المتتالية لقنوات التنبيهات + إشعار الإدارة عند التعطل والتعافي.

Revision ID: notif2026111802
Revises: notif2026111801
Create Date: 2026-11-18 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "notif2026111802"
down_revision = "notif2026111801"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "notification_channels",
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("notification_channels", "consecutive_failures")
