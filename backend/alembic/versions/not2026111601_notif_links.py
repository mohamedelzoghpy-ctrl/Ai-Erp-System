"""ربط الإشعار بصفحه: عمود link لمسار الواجهة في user_notifications.

Revision ID: not2026111601
Revises: not2026111501
Create Date: 2026-11-16 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "not2026111601"
down_revision = "not2026111501"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("user_notifications", sa.Column("link", sa.String(200), nullable=True))


def downgrade() -> None:
    op.drop_column("user_notifications", "link")
