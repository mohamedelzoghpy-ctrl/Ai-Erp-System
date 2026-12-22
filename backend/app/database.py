"""PostgreSQL connection setup: engine, session factory, declarative Base, and get_db."""

import os
from typing import Generator

from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, declarative_base, sessionmaker
from sqlalchemy.engine import make_url
from sqlalchemy.orm import with_loader_criteria

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg2://erp:erp@localhost:5432/erp_db",
)


def _pool_int_setting(name: str, default: int, minimum: int) -> int:
    raw_value = os.getenv(name, str(default))
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if value < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    return value


DATABASE_POOL_SIZE = _pool_int_setting("DATABASE_POOL_SIZE", 10, 1)
DATABASE_MAX_OVERFLOW = _pool_int_setting("DATABASE_MAX_OVERFLOW", 20, 0)
DATABASE_POOL_TIMEOUT = _pool_int_setting("DATABASE_POOL_TIMEOUT", 30, 1)
DATABASE_POOL_RECYCLE = _pool_int_setting("DATABASE_POOL_RECYCLE", 3600, 30)

# صمّام أمان (2026-11-27): أي ترانزاكشن يبقى خاملاً 120 ثانية يُقتل على مستوى قاعدة البيانات —
# يمنع تسريب الجلسات (انقطاع العميل أثناء الطلب) من استنفاد الـ pool وتجميد الخدمة.
_PG_SAFETY_OPTIONS = "-c idle_in_transaction_session_timeout=120000"
# Preserve caller options (notably the schema selected for isolated Alembic runs).
_CONNECT_ARGS: dict[str, str] = {}
if DATABASE_URL.startswith("postgresql"):
    _options = make_url(DATABASE_URL).query.get("options", "")
    if not isinstance(_options, str):
        raise ValueError("DATABASE_URL must specify options at most once")
    _CONNECT_ARGS["options"] = f"{_options} {_PG_SAFETY_OPTIONS}".strip()

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    # الشفاء الذاتي للاتصالات: pre_ping يتحقق قبل الاستخدام، وrecycle يُجدد الاتصال
    # الطويل بعد نوم الجهاز/انقطاعات الشبكة بدل فشل مفاجئ في منتصف العملية
    pool_recycle=DATABASE_POOL_RECYCLE,
    pool_timeout=DATABASE_POOL_TIMEOUT,
    pool_size=DATABASE_POOL_SIZE,
    max_overflow=DATABASE_MAX_OVERFLOW,
    connect_args=_CONNECT_ARGS,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


@event.listens_for(Session, "do_orm_execute")
def _scope_tenant_queries(execute_state) -> None:
    if execute_state.execution_options.get("ignore_tenant_scope", False) or execute_state.session.info.get(
        "ignore_tenant_scope", False
    ):
        return
    company_id = execute_state.session.info.get("company_id")
    if not execute_state.is_select or company_id is None:
        return

    from .models import TenantOwned
    from . import models

    execute_state.statement = execute_state.statement.options(
        with_loader_criteria(
            TenantOwned,
            lambda entity: entity.company_id == company_id,
            include_aliases=True,
        )
    )
    company_role = execute_state.session.info.get("company_role")
    if company_role is not None and company_role not in ("admin", "manager") and not execute_state.session.info.get(
        "is_platform_admin", False
    ):
        branch_ids = execute_state.session.info.get("visible_branch_ids", ())
        warehouse_ids = execute_state.session.info.get("warehouse_ids", ())
        stocked_product_ids = select(models.ProductStock.product_id).where(
            models.ProductStock.warehouse_id.in_(warehouse_ids), models.ProductStock.quantity > 0
        )
        execute_state.statement = execute_state.statement.options(
            with_loader_criteria(
                models.Branch,
                lambda entity: entity.id.in_(branch_ids),
                include_aliases=True,
            ),
            with_loader_criteria(
                models.Warehouse,
                lambda entity: entity.id.in_(warehouse_ids),
                include_aliases=True,
            ),
            with_loader_criteria(
                models.Product,
                # a product is visible through its own warehouse, or through any stock it holds in one of the staff's warehouses
                lambda entity: entity.warehouse_id.is_(None)
                | entity.warehouse_id.in_(warehouse_ids)
                | entity.id.in_(stocked_product_ids),
                include_aliases=True,
            ),
        )
        for model in (
            models.PurchaseOrder,
            models.SalesOrder,
            models.SalesReturn,
            models.PurchaseReturn,
        ):
            execute_state.statement = execute_state.statement.options(
                with_loader_criteria(
                    model,
                    lambda entity: entity.warehouse_id.in_(warehouse_ids),
                    include_aliases=True,
                )
            )
        execute_state.statement = execute_state.statement.options(
            with_loader_criteria(
                models.StockMovement,
                lambda entity: entity.warehouse_id.is_(None) | entity.warehouse_id.in_(warehouse_ids),
                include_aliases=True,
            ),
            with_loader_criteria(
                models.Stocktake,
                lambda entity: entity.warehouse_id.in_(warehouse_ids),
                include_aliases=True,
            ),
            with_loader_criteria(
                models.ProductStock,
                lambda entity: entity.warehouse_id.in_(warehouse_ids),
                include_aliases=True,
            ),
            # a transfer is visible to staff who can access either of its warehouses
            with_loader_criteria(
                models.StockTransfer,
                lambda entity: entity.from_warehouse_id.in_(warehouse_ids) | entity.to_warehouse_id.in_(warehouse_ids),
                include_aliases=True,
            ),
        )
        # Money documents: staff see vouchers recorded against their branches' safes/banks,
        # plus vouchers they recorded themselves. Company-wide (bank) and other-branch
        # accounting stays manager/admin-only.
        user_id = execute_state.session.info.get("user_id")
        visible_safe_ids = select(models.Safe.id).where(models.Safe.branch_id.in_(branch_ids))
        visible_bank_ids = select(models.Bank.id).where(models.Bank.branch_id.in_(branch_ids))
        execute_state.statement = execute_state.statement.options(
            with_loader_criteria(
                models.Payment,
                lambda entity: (entity.created_by == user_id)
                | entity.safe_id.in_(visible_safe_ids)
                | entity.bank_id.in_(visible_bank_ids),
                include_aliases=True,
            ),
            with_loader_criteria(
                models.Cheque,
                lambda entity: (entity.created_by == user_id)
                | entity.bank_id.in_(visible_bank_ids),
                include_aliases=True,
            ),
        )


@event.listens_for(Session, "before_flush")
def _assign_tenant_to_new_rows(session: Session, _flush_context, _instances) -> None:
    company_id = session.info.get("company_id")
    if company_id is None:
        return

    from .models import TenantOwned

    for instance in session.new:
        if isinstance(instance, TenantOwned):
            if instance.company_id not in (None, company_id):
                if not session.info.get("allow_company_provisioning", False):
                    raise ValueError("Cannot create a record for another company")
            else:
                instance.company_id = company_id


def get_db() -> Generator[Session, None, None]:
    """Yield a database session and always close it afterwards."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
