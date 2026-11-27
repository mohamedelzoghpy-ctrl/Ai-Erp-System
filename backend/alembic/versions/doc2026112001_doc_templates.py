"""نماذج المستندات — doc_templates + user_doc_templates (الربط بالمستخدمين).

Revision ID: doc2026112001
Revises: err2026112001
Create Date: 2026-11-20
"""
from alembic import op
import sqlalchemy as sa

revision = "doc2026112001"
down_revision = "err2026112001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "doc_templates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("doc_type", sa.String(30), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("layout", sa.String(20), nullable=False, server_default="classic"),
        sa.Column("config", sa.JSON(), nullable=True),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.UniqueConstraint("company_id", "doc_type", "name", name="uq_doc_template_name"),
    )
    op.create_index("ix_doc_templates_id", "doc_templates", ["id"])
    op.create_index("ix_doc_templates_company_type", "doc_templates", ["company_id", "doc_type"])
    op.create_index("ix_doc_templates_is_default", "doc_templates", ["is_default"])
    op.create_index("ix_doc_templates_doc_type", "doc_templates", ["doc_type"])

    op.create_table(
        "user_doc_templates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("doc_type", sa.String(30), nullable=False),
        sa.Column("template_id", sa.Integer(), sa.ForeignKey("doc_templates.id", ondelete="CASCADE"), nullable=False),
        sa.UniqueConstraint("user_id", "doc_type", name="uq_user_doc_template"),
    )
    op.create_index("ix_user_doc_templates_id", "user_doc_templates", ["id"])
    op.create_index("ix_user_doc_templates_user", "user_doc_templates", ["user_id"])
    op.create_index("ix_user_doc_templates_company_type", "user_doc_templates", ["company_id", "doc_type"])
    op.create_index("ix_user_doc_templates_doc_type", "user_doc_templates", ["doc_type"])


def downgrade() -> None:
    op.drop_table("user_doc_templates")
    op.drop_table("doc_templates")
