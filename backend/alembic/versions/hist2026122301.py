"""Start reproducible day-end valuations and transfer custody without rewriting business rows."""
from alembic import op
import sqlalchemy as sa

revision = "hist2026122301"
down_revision = "rep2026122201"
branch_labels = None
depends_on = None


def upgrade():
    from app.exports import LOCAL_TZ
    zone = str(LOCAL_TZ)
    op.create_table(
        "inventory_days",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("legacy_start", sa.Date()),
        sa.Column("sku", sa.String(60), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("cost_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("company_id", "product_id", "day", name="uq_inventory_day"),
    )
    op.create_index("ix_inventory_days_company_id", "inventory_days", ["company_id"])
    op.get_bind().execute(sa.text("""
        INSERT INTO inventory_days (company_id, product_id, day, legacy_start, sku, name, cost_price, quantity, active)
        SELECT company_id, id, CAST(timezone(:zone, now()) AS date),
               CAST(timezone(:zone, created_at) AS date), sku, name, cost_price, quantity, is_active
        FROM products
    """), {"zone": zone})
    op.create_table(
        "transfer_traces",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("transfer_id", sa.Integer(), sa.ForeignKey("stock_transfers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id"), nullable=False),
        sa.Column("allocations", sa.JSON(), nullable=False),
        sa.UniqueConstraint("transfer_id", "product_id", name="uq_transfer_trace"),
    )
    op.create_index("ix_transfer_traces_company_id", "transfer_traces", ["company_id"])


def downgrade():
    raise RuntimeError("Archive valuation and custody history before planning a downgrade")
