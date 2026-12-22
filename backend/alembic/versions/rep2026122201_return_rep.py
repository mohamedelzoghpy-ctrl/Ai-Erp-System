"""Reconcile sales return representatives on both clean and legacy databases."""
from alembic import op
import sqlalchemy as sa

revision = "rep2026122201"
down_revision = "inv2026120501"
branch_labels = None
depends_on = None

TABLE = "sales_returns"
FK = "fk_sales_returns_rep_id_sales_reps"


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if not any(c["name"] == "rep_id" for c in inspector.get_columns(TABLE)):
        op.add_column(TABLE, sa.Column("rep_id", sa.Integer(), nullable=True))
    if not any(i["column_names"] == ["rep_id"] for i in inspector.get_indexes(TABLE)):
        op.create_index("ix_sales_returns_rep_id", TABLE, ["rep_id"])
    for fk in inspector.get_foreign_keys(TABLE):
        if fk["constrained_columns"] == ["rep_id"]:
            if (fk["referred_table"] != "sales_reps" or fk["referred_columns"] != ["id"]
                    or fk["options"].get("ondelete") != "SET NULL"):
                raise RuntimeError("Review conflicting sales_returns.rep_id foreign key before upgrading")
            return
    op.create_foreign_key(FK, TABLE, "sales_reps", ["rep_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    # The previous application already reads this field. Preserve historical values.
    if any(f["name"] == FK for f in sa.inspect(op.get_bind()).get_foreign_keys(TABLE)):
        op.drop_constraint(FK, TABLE, type_="foreignkey")
