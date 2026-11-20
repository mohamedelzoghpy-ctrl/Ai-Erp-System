"""فهارس أعمدة الربط الساخنة غير المفهرسة (تدقيق 2026-11-20 — قياس من القاعدة الحية):

من 98 عمود ربط غير مفهرس — الأغلبية أعمدة تدقيق (created_by…) نادراً ما تُربط عليها،
فاختيرت أربعة فقط تظهر فعليًا في مسارات الاستعلام بالكود:

- bank_statement_lines (matched_payment_id) — المطابقة الآلية تبحث لكل سند عن مطابقه
  (فلتر bank+value_date مغطى مسبقًا بـ ix_bank_stmt_bank_date المركب على company أولاً)
- production_orders (company_id, production_line_id) — لوحة الجدولة ولوحات الخطوط
- payments (company_id, category_id) — تقارير السندات بفئة الدفع
- hr_payslip_lines (advance_id) — حارس استخدام السلفة قبل صرفها في مسير

Revision ID: idx2026111918
Revises: mfg2026111917
Create Date: 2026-11-20 00:00:00.000000
"""
from alembic import op

revision = "idx2026111918"
down_revision = "mfg2026111917"
branch_labels = None
depends_on = None

# (الاسم، الجدول، الأعمدة)
_INDEXES = [
    ("ix_bank_statement_lines_matched_payment", "bank_statement_lines", ["matched_payment_id"]),
    ("ix_production_orders_company_line", "production_orders", ["company_id", "production_line_id"]),
    ("ix_payments_company_category", "payments", ["company_id", "category_id"]),
    ("ix_hr_payslip_lines_advance", "hr_payslip_lines", ["advance_id"]),
]


def upgrade() -> None:
    for name, table, cols in _INDEXES:
        op.create_index(name, table, cols)


def downgrade() -> None:
    for name, table, cols in _INDEXES:
        op.drop_index(name, table)
