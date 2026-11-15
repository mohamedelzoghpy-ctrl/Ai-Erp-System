"""جداول الموازنات: موازنة سنوية + بنود (حساب × شهر).

Revision ID: bud2026111501
Revises: ana2026111501
Create Date: 2026-11-15 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "bud2026111501"
down_revision = "ana2026111501"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "budgets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("year", sa.Integer(), nullable=False, index=True),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("company_id", "year", name="uq_budget_company_year"),
    )
    op.create_table(
        "budget_lines",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("budget_id", sa.Integer(), sa.ForeignKey("budgets.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("account_id", sa.Integer(), sa.ForeignKey("chart_accounts.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("month", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.UniqueConstraint("company_id", "budget_id", "account_id", "month", name="uq_budget_line_company_budget_account_month"),
        sa.CheckConstraint("month BETWEEN 1 AND 12", name="ck_budget_line_month"),
    )


def downgrade() -> None:
    op.drop_table("budget_lines")
    op.drop_table("budgets")
