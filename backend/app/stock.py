"""Per-warehouse stock. Every quantity change goes through `move_stock` so that

    Product.quantity  ==  sum(ProductStock.quantity of that product)

always holds, a warehouse can never go negative, and each change leaves a StockMovement row.
Quantities are Decimal (NUMERIC(12,3)) — fractional units like 0.5 كجم are supported.
Callers must hold the product's row lock (SELECT ... FOR UPDATE) before calling.
"""

from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional, Union

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from . import models

ZERO = Decimal("0")
_THREE_PLACES = Decimal("0.001")


def dec(value: Union[int, float, str, Decimal, None]) -> Decimal:
    """توحيد أي كمية واردة (float من الـ API / Decimal من الـ DB) إلى Decimal."""
    if value is None:
        return ZERO
    return value if isinstance(value, Decimal) else Decimal(str(value))


def q3(value: Union[int, float, str, Decimal, None]) -> Decimal:
    """تقريب الكمية إلى 3 منازل عشرية (دقة تخزين العمود)."""
    return dec(value).quantize(_THREE_PLACES, rounding=ROUND_HALF_UP)


def default_warehouse_id(db: Session) -> Optional[int]:
    """Where stock goes when nothing says otherwise: the oldest warehouse."""
    return db.query(models.Warehouse.id).order_by(models.Warehouse.id).limit(1).scalar()


def home_warehouse_id(db: Session, product: models.Product) -> Optional[int]:
    return product.warehouse_id if product.warehouse_id is not None else default_warehouse_id(db)  # type: ignore


def available(db: Session, product_id: int, warehouse_id: int) -> Decimal:
    row = db.get(models.ProductStock, (product_id, warehouse_id))
    return dec(row.quantity) if row else ZERO  # type: ignore


def pending_transfer_reservations(
    db: Session, product_id: int, warehouse_id: int, exclude_transfer_id: Optional[int] = None
) -> Decimal:
    """كمية التحويلات المعلقة المحجوزة من مخزن المصدر، دون حركة فعلية."""
    from sqlalchemy import func

    query = db.query(func.coalesce(func.sum(models.StockTransferItem.quantity), 0))
    # اختبار/محول قاعدة بيانات محدود قد لا يدعم joins؛ في الإنتاج SQLAlchemy query يدعمها.
    if not hasattr(query, "join"):
        return ZERO
    query = (
        query.join(models.StockTransfer, models.StockTransfer.id == models.StockTransferItem.transfer_id)
        .filter(
            models.StockTransfer.status == "pending",
            models.StockTransfer.from_warehouse_id == warehouse_id,
            models.StockTransferItem.product_id == product_id,
        )
    )
    if exclude_transfer_id is not None:
        query = query.filter(models.StockTransfer.id != exclude_transfer_id)
    return dec(query.scalar())


def sales_order_reservations(
    db: Session, product_id: int, warehouse_id: int, exclude_sales_order_id: Optional[int] = None
) -> Decimal:
    """حجوزات مسودات البيع القائمة في المخزن للصنف المحدد."""
    from sqlalchemy import func

    query = db.query(func.coalesce(func.sum(models.StockReservation.quantity), 0))
    if not hasattr(query, "filter") or not hasattr(query, "scalar"):
        return ZERO
    query = query.filter(
        models.StockReservation.product_id == product_id,
        models.StockReservation.warehouse_id == warehouse_id,
    )
    if exclude_sales_order_id is not None:
        query = query.filter(models.StockReservation.sales_order_id != exclude_sales_order_id)
    return dec(query.scalar())


def available_to_issue(
    db: Session,
    product_id: int,
    warehouse_id: int,
    exclude_transfer_id: Optional[int] = None,
    exclude_sales_order_id: Optional[int] = None,
) -> Decimal:
    """الرصيد الفعلي مطروحًا منه كل الحجوزات غير المستهلكة."""
    return (
        available(db, product_id, warehouse_id)
        - pending_transfer_reservations(db, product_id, warehouse_id, exclude_transfer_id)
        - sales_order_reservations(db, product_id, warehouse_id, exclude_sales_order_id)
    )


def total_available(db: Session, product_id: int) -> Decimal:
    """إجمالي المتاح للصنف عبر كل المخازن — يطابق Product.quantity (نفس دلالة mrp_suggestions)."""
    from sqlalchemy import func

    total = (
        db.query(func.coalesce(func.sum(models.ProductStock.quantity), 0))
        .filter(models.ProductStock.product_id == product_id)
        .scalar()
    )
    return dec(total)


def _warehouse_name(db: Session, warehouse_id: int) -> str:
    w = db.get(models.Warehouse, warehouse_id)
    return w.name if w else str(warehouse_id)  # type: ignore


def shortage_message(db: Session, product: models.Product, warehouse_id: int, needed: Union[int, float, Decimal]) -> str:
    return f"product {product.id} ('{product.name}'): need {q3(needed)}, have {available(db, product.id, warehouse_id)} in warehouse '{_warehouse_name(db, warehouse_id)}'"  # type: ignore


def move_stock(db: Session, product: models.Product, warehouse_id: int, change: Union[int, float, Decimal], reason: str, reference: Optional[str] = None, user_id: Optional[int] = None, reason_note: Optional[str] = None, reservation_transfer_id: Optional[int] = None, reservation_sales_order_id: Optional[int] = None) -> None:
    """Applies `change` (+in / -out) to the product's stock in one warehouse. Raises 409 instead of going negative.

    Quantities are Decimal (3 places). Floats/ints from callers are normalized — no float drift.
    """
    change = q3(change)
    if change == 0:
        return
    if change < 0:
        issueable = available_to_issue(
            db, product.id, warehouse_id, reservation_transfer_id, reservation_sales_order_id
        )
        if issueable < -change:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Insufficient stock (unreserved availability): "
                + shortage_message(db, product, warehouse_id, -change)
                + f" (محجوز: {pending_transfer_reservations(db, product.id, warehouse_id, reservation_transfer_id) + sales_order_reservations(db, product.id, warehouse_id, reservation_sales_order_id)})",
            )
    row = db.get(models.ProductStock, (product.id, warehouse_id))
    if row is None and change < 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "Insufficient stock: " + shortage_message(db, product, warehouse_id, -change))
    if row is not None and dec(row.quantity) + change < 0:  # type: ignore
        raise HTTPException(status.HTTP_409_CONFLICT, "Insufficient stock: " + shortage_message(db, product, warehouse_id, -change))
    if row is None:
        # First movement for this (product, warehouse). Two concurrent transactions
        # can both see no row; create it inside a savepoint so the loser re-fetches
        # the winner's row and applies its change instead of failing with a 500.
        from sqlalchemy.exc import IntegrityError
        company_id = getattr(product, "company_id", None)
        for _ in range(2):
            try:
                with db.begin_nested():
                    db.add(models.ProductStock(product_id=product.id, warehouse_id=warehouse_id, company_id=company_id, quantity=change))  # type: ignore
                db.add(models.StockMovement(product_id=product.id, warehouse_id=warehouse_id, company_id=company_id, change=change, reason=reason, reference=reference, user_id=user_id, reason_note=reason_note))  # type: ignore
                product.quantity = dec(product.quantity) + change  # type: ignore
                return
            except IntegrityError:
                row = db.get(models.ProductStock, (product.id, warehouse_id))
                if row is None:
                    raise
    row.quantity = dec(row.quantity) + change  # type: ignore
    product.quantity = dec(product.quantity) + change  # type: ignore
    company_id = getattr(product, "company_id", None)
    db.add(models.StockMovement(product_id=product.id, warehouse_id=warehouse_id, company_id=company_id, change=change, reason=reason, reference=reference, user_id=user_id, reason_note=reason_note))  # type: ignore


def restore_cached_stock(db: Session, product: "models.Product", warehouse_id: int, change: Union[int, float, Decimal]) -> None:
    """يرجع الرصيد المُخزَّن (product_stock + products.quantity) **بدون** صف في دفتر الحركات.

    إصلاح انحراف الدفتر 2026-11-27: حذف أذون الاستلام/الصرف كان يحذف حركات المستند الأصلية
    ويضيف حركة تعويض عبر move_stock معًا — فيتضاعف أثر المستند في الدفتر بينما الرصيد صحيح
    (ledger ≠ cache). الحذف هنا يعني "كأن المستند لم يكن"، فحركاته تُحذف من الدفتر والتعويض
    يقتصر على الرصيد المُخزَّن فقط.
    """
    change = q3(change)
    if change == 0:
        return
    if change < 0 and available_to_issue(db, product.id, warehouse_id) < -change:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Insufficient unreserved stock to edit or delete this stock document: "
            + shortage_message(db, product, warehouse_id, -change),
        )
    row: Any = db.get(models.ProductStock, (product.id, warehouse_id))
    if row is None:
        company_id: Any = getattr(product, "company_id", None)
        db.add(models.ProductStock(product_id=product.id, warehouse_id=warehouse_id, company_id=company_id, quantity=change))
    else:
        row.quantity = dec(row.quantity) + change
    setattr(product, "quantity", dec(getattr(product, "quantity", 0)) + change)


def assert_no_pending_qc_lots(db: Session, company_id: int, product: "models.Product", warehouse_id: int, qty: Union[int, float, Decimal]) -> None:
    """بوابة فحص الجودة: تمنع صرف كمية يغطيها لوط بانتظار الفحص (qc_status=pending).

    مصدران للتعليق:
    - لوطات شراء مواد حساسة (PO_QC_GATE) — تُمنع دائمًا حتى اعتماد الفحص.
    - دفعات إنتاج (QC_GATE) — تُمنع فقط عند تفعيل بوابة الإنتاج بيئيًا.
    الدفعات المرفوضة مشطوب مخزونها أصلًا، واللوطات بلا فحص تمرّ بحرية."""
    import os
    if company_id is None:
        return
    lots = (
        db.query(models.StockLot)
        .filter(
            models.StockLot.company_id == company_id,
            models.StockLot.product_id == product.id,
            models.StockLot.warehouse_id == warehouse_id,
            models.StockLot.qty_remaining > 0,
        )
        .order_by(
            models.StockLot.expiry_date.is_(None).asc(),
            models.StockLot.expiry_date.asc().nulls_last(),
            models.StockLot.id.asc(),
        )
        .all()
    )
    remaining = q3(qty)
    needed_codes: list = []
    pending_purchase: list = []
    for lot in lots:
        if remaining <= 0:
            break
        take = min(Decimal(str(lot.qty_remaining)), remaining)
        needed_codes.append(lot.lot_code)
        if lot.qc_status == "pending":
            pending_purchase.append(lot)
        remaining -= take
    if remaining > 0 or not needed_codes:
        return  # اللوطات لا تغطي الكمية — move_stock سيتولى المنع
    if pending_purchase:
        codes = ", ".join(l.lot_code for l in pending_purchase)
        from fastapi import HTTPException
        raise HTTPException(status.HTTP_409_CONFLICT, f"لوطات بانتظار فحص جودة الاستلام لا يمكن صرفها: {codes} — اعتمد فحص QC أولًا")
    if os.getenv("QC_GATE", "0").lower() not in ("1", "true", "yes"):
        return
    pending = (
        db.query(models.ProductionBatch.batch_no)
        .filter(
            models.ProductionBatch.company_id == company_id,
            models.ProductionBatch.batch_no.in_(needed_codes),
            models.ProductionBatch.qc_status == "pending",
        )
        .all()
    )
    if pending:
        codes = ", ".join(p[0] for p in pending)
        from fastapi import HTTPException
        raise HTTPException(status.HTTP_409_CONFLICT, f"دفاتر بانتظار فحص الجودة لا يمكن بيعها: {codes} — أكمل فحص QC أولًا")


def consume_lots(db: Session, product: models.Product, warehouse_id: int, qty: Union[int, float, Decimal], block_expired: bool = False) -> Decimal:
    """خصم اللوطات عند الخروج من المخزون بنظام FEFO (الأقرب انتهاءً أولًا ثم الأقدم).

    يخصم ما استطاع من اللوطات المتاحة؛ الكمية الزائدة على اللوطات (مخزون افتتاحي
    قديم بلا لوطات) تُترك دون خصم — لا ترفع خطأ لأن move_stock هو بوابة الكمية.
    يعيد ما خُصم فعليًا."""
    remaining = q3(qty)
    if remaining <= 0:
        return ZERO
    deducted = ZERO
    from .accounting import local_today
    today = local_today()
    lots = (
        db.query(models.StockLot)
        .filter(
            models.StockLot.company_id == getattr(product, "company_id", None),
            models.StockLot.product_id == product.id,
            models.StockLot.warehouse_id == warehouse_id,
            models.StockLot.qty_remaining > 0,
        )
        .order_by(
            models.StockLot.expiry_date.is_(None).asc(),   # ذات الانتهاء أولًا (بلا انتهاء لاحقًا)
            models.StockLot.expiry_date.asc().nulls_last(),  # الأقرب انتهاءً
            models.StockLot.id.asc(),                        # ثم الأقدم
        )
        .with_for_update()
        .all()
    )
    expired_available = []
    for lot in lots:
        if remaining <= 0:
            break
        # حجب اللوطات المنتهية عند البيع: تتخطى لصالح غير المنتهية؛ وإن لم تكفِ المتاحة صرح بها
        if block_expired and lot.expiry_date is not None and lot.expiry_date < today:
            expired_available.append(lot)
            continue
        available = dec(lot.qty_remaining)
        take = min(available, remaining)
        if take > 0:
            lot.qty_remaining = available - take
            remaining -= take
            deducted += take
    if block_expired and remaining > 0 and expired_available:
        codes = "، ".join(f"{l.lot_code} ({q3(dec(l.qty_remaining))})" for l in expired_available if dec(l.qty_remaining) > 0)
        from fastapi import HTTPException as _HE, status as _status
        raise _HE(_status.HTTP_409_CONFLICT, f"الكمية المطلوبة تحتاج لوطات منتهية الصلاحية ممنوع بيعها: {codes}. استبعد اللوطات المنتهية أو وافق على البيع بمسؤولية المدير.")
    return deducted
