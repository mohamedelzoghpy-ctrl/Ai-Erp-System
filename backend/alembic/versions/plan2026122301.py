"""Persist machine and shift bookings without rewriting existing orders."""
from alembic import op
import sqlalchemy as sa

revision = "plan2026122301"
down_revision = "hist2026122301"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("production_orders", sa.Column("shift_plan", sa.JSON(none_as_null=True), nullable=True))


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM production_orders WHERE shift_plan IS NOT NULL LIMIT 1")).first():
        raise RuntimeError("Archive scheduled work before dropping shift bookings")
    op.drop_column("production_orders", "shift_plan")
