"""قنوات التنبيهات الخارجية: Webhook عام + بوت Telegram لكل شركة.

Revision ID: notif2026111801
Revises: not2026111602
Create Date: 2026-11-18 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "notif2026111801"
down_revision = "not2026111602"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notification_channels",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False, server_default="webhook"),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("url", sa.String(300), nullable=False),
        sa.Column("chat_id", sa.String(80), nullable=True),
        sa.Column("secret", sa.String(120), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("on_digest", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("on_alerts", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("last_status", sa.String(20), nullable=True),
        sa.Column("last_error", sa.String(300), nullable=True),
        sa.Column("last_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("company_id", "name", name="uq_notif_channel_name"),
    )
    op.create_index("ix_notification_channels_company_id", "notification_channels", ["company_id"])


def downgrade() -> None:
    op.drop_index("ix_notification_channels_company_id", table_name="notification_channels")
    op.drop_table("notification_channels")
