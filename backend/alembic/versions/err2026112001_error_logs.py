"""جدول سجل الأخطاء — error_logs + دمج رأسي السلسلة.

Revision ID: err2026112001
Revises: idem2026112001, l1m2n3o4p5q6
Create Date: 2026-11-20
"""
from alembic import op
import sqlalchemy as sa

revision = "err2026112001"
down_revision = ("idem2026112001", "l1m2n3o4p5q6")
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "error_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("level", sa.String(10), nullable=False, server_default="error"),
        sa.Column("source", sa.String(10), nullable=False, server_default="backend"),
        sa.Column("kind", sa.String(30), nullable=False, server_default="unhandled"),
        sa.Column("path", sa.String(300), nullable=True),
        sa.Column("method", sa.String(10), nullable=True),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("company_id", sa.Integer(), nullable=True),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("username", sa.String(60), nullable=True),
        sa.Column("exception_type", sa.String(120), nullable=True),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("traceback", sa.Text(), nullable=True),
        sa.Column("request_body", sa.Text(), nullable=True),
        sa.Column("user_agent", sa.String(300), nullable=True),
        sa.Column("fingerprint", sa.String(32), nullable=False),
    )
    op.create_index("ix_error_logs_id", "error_logs", ["id"])
    op.create_index("ix_error_logs_created_at", "error_logs", ["created_at"])
    op.create_index("ix_error_logs_fingerprint", "error_logs", ["fingerprint"])
    op.create_index("ix_error_logs_company_id", "error_logs", ["company_id"])
    op.create_index("ix_error_logs_user_id", "error_logs", ["user_id"])
    op.create_index("ix_error_logs_status_code", "error_logs", ["status_code"])


def downgrade() -> None:
    op.drop_table("error_logs")
