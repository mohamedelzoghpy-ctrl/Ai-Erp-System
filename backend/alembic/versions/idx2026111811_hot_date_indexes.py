"""فهارس أعمدة التاريخ الساخنة (تدقيق 2026-11-18):

أهم أعمدة الاستعلام والتقارير كانت بلا فهرس — كل استعلام فترة محاسبية/تقرير نقدي
أو حركة مخزون يتحول لمسح تسلسلي مع نمو البيانات:

- journal_entries (company_id, date)   — ميزان المراجعة، أقفال الفترات، إقفال السنة
- payments (company_id, paid_on)       — تقارير النقدية/السندات بالفترة
- stock_movements (company_id, created_at) — دفتر حركة المخزون الزمني
- sales_orders / purchase_orders / sales_returns (company_id, created_at) — قوائم وتقارير بالتاريخ

كلها مركبة على (company_id, …) لاحترام عزل المستأجرين (نفس نمط الفهارس الموجودة).

Revision ID: idx2026111811
Revises: acc2026111810
Create Date: 2026-11-18 00:00:00.000000
"""
from alembic import op

revision = "idx2026111811"
down_revision = "acc2026111810"
branch_labels = None
depends_on = None

# (الاسم، الجدول، الأعمدة)
_INDEXES = [
    ("ix_journal_entries_company_date", "journal_entries", ["company_id", "date"]),
    ("ix_payments_company_paid_on", "payments", ["company_id", "paid_on"]),
    ("ix_stock_movements_company_created", "stock_movements", ["company_id", "created_at"]),
    ("ix_sales_orders_company_created", "sales_orders", ["company_id", "created_at"]),
    ("ix_purchase_orders_company_created", "purchase_orders", ["company_id", "created_at"]),
    ("ix_sales_returns_company_created", "sales_returns", ["company_id", "created_at"]),
]


def upgrade() -> None:
    for name, table, cols in _INDEXES:
        op.create_index(name, table, cols)


def downgrade() -> None:
    for name, table, _cols in reversed(_INDEXES):
        op.drop_index(name, table)
