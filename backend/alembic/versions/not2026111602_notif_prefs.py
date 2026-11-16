"""تفضيلات الإشعارات: إسكات أنواع معينة لكل مستخدم.

Revision ID: not2026111602
Revises: not2026111601
Create Date: 2026-11-16 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "not2026111602"
down_revision = "not2026111601"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_notification_prefs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("company_id", "user_id", "kind", name="uq_notif_pref_user_kind"),
    )


def downgrade() -> None:
    op.drop_table("user_notification_prefs")
