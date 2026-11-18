"""Sales-rep mobile kit: login link, devices, notifications.

Revision ID: rep2026111201
Revises: eta2026111203
Create Date: 2026-11-12 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "rep2026111201"
down_revision = "eta2026111203"
branch_labels = None
depends_on = None


def _ensure_sales_rep_tables() -> None:
    """Create sales-rep base tables absent from historical migrations.

    Some deployments got these tables from SQLAlchemy create_all; clean installs
    must create them here before later revisions add foreign keys to sales_reps.
    """
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "sales_reps" not in tables:
        op.create_table(
            "sales_reps",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("company_id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(length=150), nullable=False),
            sa.Column("code", sa.String(length=50), nullable=False),
            sa.Column("phone", sa.String(length=40), nullable=True),
            sa.Column("commission_percent", sa.Numeric(5, 2), nullable=False, server_default="0"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="RESTRICT"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_sales_reps_id", "sales_reps", ["id"])
        op.create_index("ix_sales_reps_company_id", "sales_reps", ["company_id"])
        op.create_index("ix_sales_reps_name", "sales_reps", ["name"])
        op.create_index("ix_sales_reps_code", "sales_reps", ["code"])

    inspector = sa.inspect(bind)
    rep_columns = {column["name"] for column in inspector.get_columns("sales_reps")}
    if "user_id" not in rep_columns:
        op.add_column(
            "sales_reps",
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        )

    inspector = sa.inspect(bind)
    has_user_unique = any(
        constraint.get("column_names") == ["user_id"]
        for constraint in inspector.get_unique_constraints("sales_reps")
    ) or any(
        index.get("unique") and index.get("column_names") == ["user_id"]
        for index in inspector.get_indexes("sales_reps")
    )
    if not has_user_unique:
        op.create_unique_constraint("uq_sales_rep_user", "sales_reps", ["user_id"])

    if "sales_rep_branch_access" not in tables:
        op.create_table(
            "sales_rep_branch_access",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("rep_id", sa.Integer(), nullable=False),
            sa.Column("branch_id", sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(["rep_id"], ["sales_reps.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["branch_id"], ["branches.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("rep_id", "branch_id", name="uq_sales_rep_branch_access"),
        )
        op.create_index("ix_sales_rep_branch_access_id", "sales_rep_branch_access", ["id"])
        op.create_index("ix_sales_rep_branch_access_rep_id", "sales_rep_branch_access", ["rep_id"])
        op.create_index("ix_sales_rep_branch_access_branch_id", "sales_rep_branch_access", ["branch_id"])


def upgrade() -> None:
    _ensure_sales_rep_tables()

    op.create_table(
        "rep_devices",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("rep_id", sa.Integer(), nullable=False),
        sa.Column("fcm_token", sa.String(length=255), nullable=False),
        sa.Column("platform", sa.String(length=10), nullable=False, server_default="android"),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["rep_id"], ["sales_reps.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("rep_id", "fcm_token", name="uq_rep_device_token"),
    )
    op.create_index("ix_rep_devices_id", "rep_devices", ["id"])
    op.create_index("ix_rep_devices_rep_id", "rep_devices", ["rep_id"])

    op.create_table(
        "rep_notifications",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("rep_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=30), nullable=False, server_default="general"),
        sa.Column("title", sa.String(length=150), nullable=False),
        sa.Column("body", sa.String(length=500), nullable=False),
        sa.Column("ref_id", sa.Integer(), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pushed", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["rep_id"], ["sales_reps.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_rep_notifications_id", "rep_notifications", ["id"])
    op.create_index("ix_rep_notif_rep_read", "rep_notifications", ["company_id", "rep_id", "read_at"])


def downgrade() -> None:
    op.drop_table("rep_notifications")
    op.drop_table("rep_devices")
    # Base sales_rep tables are retained: later revisions and application data
    # may depend on them, and they may predate this revision via create_all.
