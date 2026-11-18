"""تنفيذ الموازنة عند الترحيل (تدقيق 2026-11-18 — أولوية 5):

companies.budget_enforcement: off (الموازنة تقرير فقط — السلوك السابق) |
warn (الترحيل ينجح مع تحذير في السجل) | hard (منع أي قيد يتجاوز ميزانية الحساب للشهر).

العمود نصي بثلاث قيم مسموحة فقط (CHECK) — الافتراضي off لا يغير سلوك أي شركة قائمة.

Revision ID: idx2026111812
Revises: idx2026111811
Create Date: 2026-11-18 20:30:00.000000
"""
import sqlalchemy as sa
from alembic import op

revision = "idx2026111812"
down_revision = "idx2026111811"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "companies",
        sa.Column("budget_enforcement", sa.String(length=6), nullable=False, server_default="off"),
    )
    op.create_check_constraint(
        "ck_company_budget_enforcement",
        "companies",
        "budget_enforcement IN ('off', 'warn', 'hard')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_company_budget_enforcement", "companies", type_="check")
    op.drop_column("companies", "budget_enforcement")
