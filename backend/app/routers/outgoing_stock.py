"""Supplier-free stock issues for damage, samples, internal use and other reasons."""

from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from .. import accounting, models, schemas, stock
from ..audit import audit
from ..database import get_db
from ..deps import get_current_user

router = APIRouter(prefix="/outgoing-stock", tags=["outgoing stock"])


@router.get("", response_model=list[schemas.StockDocumentOut])
def list_outgoing_stock(
    response: Response,
    search: str = Query(default="", max_length=120),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    """Search saved outgoing-stock documents visible to this user."""
    company_id = db.info["company_id"]
    warehouse_ids = db.info.get("warehouse_ids") or ()
    query = (
        db.query(models.StockMovement, models.Product, models.Warehouse)
        .join(models.Product, models.Product.id == models.StockMovement.product_id)
        .join(models.Warehouse, models.Warehouse.id == models.StockMovement.warehouse_id)
        .filter(
            models.StockMovement.company_id == company_id,
            models.StockMovement.reason == "outgoing_stock",
            models.StockMovement.change < 0,
            models.StockMovement.reference.isnot(None),
        )
    )
    query = query.filter(models.StockMovement.warehouse_id.in_(warehouse_ids or [-1]))
    if search.strip():
        pattern = f"%{search.strip()}%"
        query = query.filter(or_(
            models.StockMovement.reference.ilike(pattern),
            models.StockMovement.reason_note.ilike(pattern),
            models.Product.name.ilike(pattern),
            models.Product.sku.ilike(pattern),
            models.Warehouse.name.ilike(pattern),
        ))
    document_refs = query.with_entities(models.StockMovement.reference).distinct().order_by(models.StockMovement.reference.desc())
    response.headers["X-Total-Count"] = str(document_refs.count())
    page_refs = [value for (value,) in document_refs.offset(skip).limit(limit).all()]
    rows = db.query(models.StockMovement, models.Product, models.Warehouse).join(models.Product, models.Product.id == models.StockMovement.product_id).join(models.Warehouse, models.Warehouse.id == models.StockMovement.warehouse_id).filter(
        models.StockMovement.company_id == company_id,
        models.StockMovement.warehouse_id.in_(warehouse_ids or [-1]),
        models.StockMovement.reason == "outgoing_stock",
        models.StockMovement.change < 0,
        models.StockMovement.reference.in_(page_refs or [""]),
    ).order_by(models.StockMovement.created_at.desc(), models.StockMovement.id.desc()).all()
    from ..permissions import can
    can_view_cost = can("inventory.product.cost_view")
    grouped = {}
    for movement, product, warehouse in rows:
        grouped.setdefault(movement.reference, []).append((movement, product, warehouse))
    return [_outgoing_document_out(db, lines) for lines in grouped.values()]


@router.patch("/{reference}", response_model=schemas.StockDocumentOut)
def update_outgoing_stock(
    reference: str,
    payload: schemas.StockDocumentUpdate,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    company_id = db.info["company_id"]
    movements = db.query(models.StockMovement).filter(
        models.StockMovement.company_id == company_id,
        models.StockMovement.warehouse_id.in_(db.info.get("warehouse_ids", ()) or [-1]),
        models.StockMovement.reference == reference,
        models.StockMovement.reason == "outgoing_stock",
        models.StockMovement.change < 0,
    ).with_for_update().all()
    if not movements:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "إذن المخزون الصادر غير موجود أو غير متاح")
    _ensure_fiscal_open(db, company_id, reference)
    _ensure_no_locked_journal(db, company_id, reference)
    products = {m.id: db.query(models.Product).filter(models.Product.id == m.product_id).with_for_update().one() for m in movements}
    # Keep the historic single-line edit contract for clients that do not send items.
    if payload.items is None:
        movement = movements[0]
        product = products[movement.id]
        old_quantity = abs(stock.q3(movement.change))
        new_quantity = stock.q3(payload.quantity) if payload.quantity is not None else old_quantity
        delta = new_quantity - old_quantity
        if product.serial_tracking and delta:
            raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن تعديل كمية إذن صنف يتتبع أرقامًا تسلسلية؛ احذف الإذن وأعد تسجيله بالأرقام الصحيحة")
        if delta and _has_tracked_lots(db, company_id, product.id, movement.warehouse_id):
            raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن تعديل كمية هذا الإذن لوجود لوطات مخزون مرتبطة؛ استخدم تسوية مخزون موثقة بدلًا من ذلك")
        note = payload.note.strip()[:200] if payload.note is not None else movement.reason_note
        if delta > 0 and stock.available(db, product.id, movement.warehouse_id) < delta:
            raise HTTPException(status.HTTP_409_CONFLICT, "الرصيد المتاح لا يكفي لزيادة كمية إذن الصرف")
        unit_cost = _document_unit_cost(db, reference, old_quantity, product)
        if delta:
            stock.move_stock(db, product, movement.warehouse_id, -delta, "outgoing_stock_edit", f"{reference}-EDIT", user.id, note)
            movement.change = -new_quantity
            accounting.post_stock_variance(db, company_id, user.id, -(unit_cost * delta).quantize(Decimal("0.01")), reference=f"{reference}-EDIT-{uuid4().hex[:8].upper()}", description=f"تعديل كمية إذن صادر {reference}")
        movement.reason_note = note
        audit(db, user, "update", "outgoing_stock", product, f"تعديل الإذن {reference} · الكمية {old_quantity} ← {new_quantity}")
        db.commit()
    else:
        if len({x.product_id for x in payload.items}) != len(payload.items) or len({x.movement_id for x in payload.items if x.movement_id}) != len([x for x in payload.items if x.movement_id]):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "لا يمكن تكرار الصنف أو سطر الحركة نفسه")
        if any(_has_tracked_lots(db, company_id, p.id, movements[0].warehouse_id) or p.serial_tracking for p in products.values()):
            raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن تغيير أصناف إذن مرتبط بلوطات أو أرقام تسلسلية؛ استخدم إجراءً موثقًا لعكس التتبع أولًا")
        if any(_has_tracked_lots(db, company_id, item.product_id, movements[0].warehouse_id) for item in payload.items):
            raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن إضافة صنف مرتبط بلوطات مخزون إلى هذا الإذن")
        note = payload.note.strip()[:200] if payload.note is not None else (movements[0].reason_note or "")
        new_lines = []
        for item in payload.items:
            if item.movement_id and item.movement_id not in products:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "سطر الإذن غير تابع لهذا المستند")
            product = db.query(models.Product).filter(models.Product.id == item.product_id, models.Product.company_id == company_id, models.Product.is_active.is_(True)).with_for_update().one_or_none()
            if product is None or product.serial_tracking:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "اختر صنفًا نشطًا غير متتبع تسلسليًا")
            quantity = stock.q3(item.quantity)
            if quantity < 1:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "الكمية الصادرة يجب ألا تقل عن 1")
            new_lines.append((item.movement_id, product, quantity))
        old_values = abs(_document_book_value(db, reference))
        for movement in movements:
            product = products[movement.id]
            qty = abs(stock.q3(movement.change))
            if _has_tracked_lots(db, company_id, product.id, movement.warehouse_id):
                raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن تعديل إذن استخدمت لوطاته في حركة مخزون")
            stock.move_stock(db, product, movement.warehouse_id, qty, "outgoing_stock_edit", f"{reference}-EDIT", user.id, note)
            db.delete(movement)
        new_values = Decimal("0")
        warehouse_id = movements[0].warehouse_id
        for _, product, quantity in new_lines:
            if stock.available(db, product.id, warehouse_id) < quantity:
                raise HTTPException(status.HTTP_409_CONFLICT, f"الرصيد المتاح للصنف «{product.name}» لا يكفي للكمية المطلوبة")
            unit_cost = Decimal(str(product.cost_price or 0))
            new_values += unit_cost * quantity
            stock.assert_no_pending_qc_lots(db, company_id, product, warehouse_id, quantity)
            stock.move_stock(db, product, warehouse_id, -quantity, "outgoing_stock", reference, user.id, note)
            stock.consume_lots(db, product, warehouse_id, quantity)
        value_delta = (old_values - new_values).quantize(Decimal("0.01"))
        if value_delta:
            accounting.post_stock_variance(db, company_id, user.id, value_delta, reference=f"{reference}-EDIT-{uuid4().hex[:8].upper()}", description=f"تعديل أصناف إذن صادر {reference}")
        audit(db, user, "update", "outgoing_stock", None, f"تعديل أصناف الإذن {reference} · عدد الأصناف {len(new_lines)}")
        db.commit()
    rows = db.query(models.StockMovement, models.Product, models.Warehouse).join(models.Product, models.Product.id == models.StockMovement.product_id).join(models.Warehouse, models.Warehouse.id == models.StockMovement.warehouse_id).filter(models.StockMovement.company_id == company_id, models.StockMovement.reference == reference, models.StockMovement.reason == "outgoing_stock", models.StockMovement.change < 0).all()
    return _outgoing_document_out(db, rows)


@router.delete("/{reference}", status_code=status.HTTP_204_NO_CONTENT)
def delete_outgoing_stock(
    reference: str,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    company_id = db.info["company_id"]
    movements = db.query(models.StockMovement).filter(
        models.StockMovement.company_id == company_id,
        models.StockMovement.warehouse_id.in_(db.info.get("warehouse_ids", ()) or [-1]),
        models.StockMovement.reference == reference,
        models.StockMovement.reason == "outgoing_stock",
        models.StockMovement.change < 0,
    ).with_for_update().all()
    if not movements:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "إذن المخزون الصادر غير موجود أو غير متاح")
    _ensure_fiscal_open(db, company_id, reference)
    _ensure_no_locked_journal(db, company_id, reference)
    products = {m.id: db.query(models.Product).filter(models.Product.id == m.product_id).with_for_update().one() for m in movements}
    total_value = abs(_document_book_value(db, reference))
    total_quantity = Decimal("0")
    for movement in movements:
        product = products[movement.id]
        quantity = abs(stock.q3(movement.change))
        if _has_tracked_lots(db, company_id, product.id, movement.warehouse_id):
            raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن حذف هذا الإذن لوجود لوطات مخزون؛ استخدم تسوية مخزون موثقة بدلًا من ذلك")
        total_quantity += quantity
        # إصلاح انحراف الدفتر 2026-11-27: حركات المستند الأصلية تُحذف أدناه — التعويض للرصيد المُخزَّن فقط
        # (move_stock هنا كان يضيف صفًا ثانيًا في الدفتر فيتضاعف أثر المستند: ledger ≠ cache)
        stock.restore_cached_stock(db, product, movement.warehouse_id, quantity)
        if product.serial_tracking:
            _restore_issued_serials(db, company_id, reference, quantity)
        db.delete(movement)
    accounting.post_stock_variance(db, company_id, user.id, total_value.quantize(Decimal("0.01")), reference=f"{reference}-DELETE-{uuid4().hex[:8].upper()}", description=f"عكس إذن مخزون صادر {reference}")
    audit(db, user, "delete", "outgoing_stock", None, f"حذف الإذن {reference} · +{total_quantity}")
    db.commit()


def _outgoing_movement(db: Session, company_id: int, warehouse_ids, reference: str):
    movement = db.query(models.StockMovement).filter(
        models.StockMovement.company_id == company_id,
        models.StockMovement.warehouse_id.in_(warehouse_ids or [-1]),
        models.StockMovement.reference == reference,
        models.StockMovement.reason == "outgoing_stock",
        models.StockMovement.change < 0,
    ).with_for_update().one_or_none()
    if movement is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "إذن المخزون الصادر غير موجود أو غير متاح")
    _ensure_fiscal_open(db, company_id, reference)
    _ensure_no_locked_journal(db, company_id, reference)
    return movement


def _ensure_fiscal_open(db: Session, company_id: int, reference: str) -> None:
    entry = db.query(models.JournalEntry).filter(models.JournalEntry.company_id == company_id, models.JournalEntry.reference == reference, models.JournalEntry.status == "posted").one_or_none()
    if entry is not None:
        accounting.ensure_fiscal_open(db, company_id, entry.date)


def _ensure_no_locked_journal(db: Session, company_id: int, reference: str) -> None:
    entries = db.query(models.JournalEntry).filter(
        models.JournalEntry.company_id == company_id,
        models.JournalEntry.status == "posted",
        or_(models.JournalEntry.reference == reference, models.JournalEntry.reference.like(f"{reference}-EDIT-%")),
    ).all()
    for entry in entries:
        accounting.ensure_fiscal_open(db, company_id, entry.date)


def _document_book_value(db: Session, reference: str) -> Decimal:
    entries = db.query(models.JournalEntry).filter(
        models.JournalEntry.company_id == db.info["company_id"],
        models.JournalEntry.status == "posted",
        or_(models.JournalEntry.reference == reference, models.JournalEntry.reference.like(f"{reference}-EDIT-%")),
    ).all()
    return sum((item.debit - item.credit for entry in entries for item in entry.items if item.account and item.account.code == accounting.INVENTORY_ACCOUNT_CODE), Decimal("0"))


def _document_unit_cost(db: Session, reference: str, quantity: Decimal, product: models.Product) -> Decimal:
    entries = db.query(models.JournalEntry).filter(
        models.JournalEntry.company_id == db.info["company_id"],
        models.JournalEntry.status == "posted",
        or_(models.JournalEntry.reference == reference, models.JournalEntry.reference.like(f"{reference}-EDIT-%")),
    ).all()
    value = sum((item.debit - item.credit for entry in entries for item in entry.items if item.account and item.account.code == accounting.INVENTORY_ACCOUNT_CODE), Decimal("0"))
    if value and quantity:
        return abs(value) / quantity
    return Decimal(str(product.cost_price or 0))


def _has_tracked_lots(db: Session, company_id: int, product_id: int, warehouse_id: int) -> bool:
    return db.query(models.StockLot.id).filter(
        models.StockLot.company_id == company_id,
        models.StockLot.product_id == product_id,
        models.StockLot.warehouse_id == warehouse_id,
        models.StockLot.qty_received > 0,
    ).first() is not None


def _restore_issued_serials(db: Session, company_id: int, reference: str, quantity: Decimal) -> None:
    serial_rows = db.query(models.ProductSerial).filter(models.ProductSerial.company_id == company_id, models.ProductSerial.sale_ref == reference).with_for_update().all()
    if len(serial_rows) != int(quantity):
        raise HTTPException(status.HTTP_409_CONFLICT, "عدد الأرقام التسلسلية المرتبطة بالإذن غير متوافق مع كميته")
    for row in serial_rows:
        if row.status != "sold":
            raise HTTPException(status.HTTP_409_CONFLICT, "حالة رقم تسلسلي مرتبطة بالإذن غير صالحة للاسترجاع")
        row.status = "in_stock"
        row.sale_ref = None
        row.sold_at = None


def _outgoing_document_out(db: Session, lines):
    from ..permissions import can
    can_view_cost = can("inventory.product.cost_view")
    movement, product, warehouse = lines[0]
    serial_rows = db.query(models.ProductSerial.product_id, models.ProductSerial.serial).filter(
        models.ProductSerial.company_id == movement.company_id,
        models.ProductSerial.sale_ref == movement.reference,
        models.ProductSerial.product_id.in_([p.id for _, p, _ in lines]),
    ).all()
    serials_by_product = {}
    for product_id, serial in serial_rows:
        serials_by_product.setdefault(product_id, []).append(serial)
    items = []
    for line, line_product, line_warehouse in lines:
        qty = abs(stock.q3(line.change))
        cost = Decimal(str(line_product.cost_price or 0))
        items.append(schemas.StockDocumentLineOut(
            movement_id=line.id, product_id=line_product.id, product_name=line_product.name,
            sku=line_product.sku, quantity=float(qty),
            warehouse_balance=float(stock.available(db, line_product.id, line_warehouse.id)),
            unit_cost=cost if can_view_cost else None,
            total_cost=(cost * qty).quantize(Decimal("0.01")) if can_view_cost else None,
            serials=serials_by_product.get(line_product.id, []),
        ))
    return schemas.StockDocumentOut(
        id=movement.id, reference=movement.reference, branch_id=warehouse.branch_id,
        branch_name=warehouse.branch.name if warehouse.branch else "—", warehouse_id=warehouse.id,
        warehouse_name=warehouse.name, product_id=product.id, product_name=product.name,
        sku=product.sku, quantity=sum(abs(float(line.change)) for line, _, _ in lines),
        reason=movement.reason_note or "", created_at=movement.created_at,
        unit_cost=items[0].unit_cost if items else None,
        total_cost=sum((item.total_cost or Decimal("0") for item in items), Decimal("0")) if can_view_cost else None,
        warehouse_balance=float(stock.available(db, product.id, warehouse.id)), items=items,
    )


def _outgoing_out(db: Session, movement: models.StockMovement, product: models.Product, unit_cost: Decimal):
    warehouse = db.get(models.Warehouse, movement.warehouse_id)
    from ..permissions import can
    can_view_cost = can("inventory.product.cost_view")
    qty = abs(stock.q3(movement.change))
    return schemas.OutgoingStockOut(
        reference=movement.reference, branch_id=warehouse.branch_id, branch_name=warehouse.branch.name,
        warehouse_id=warehouse.id, warehouse_name=warehouse.name, product_id=product.id,
        product_name=product.name, sku=product.sku, quantity=float(qty),
        unit_cost=unit_cost if can_view_cost else None,
        total_cost=(unit_cost * qty).quantize(Decimal("0.01")) if can_view_cost else None,
        reason=movement.reason_note or "", created_at=movement.created_at,
    )


@router.post("", response_model=schemas.OutgoingStockOut, status_code=status.HTTP_201_CREATED)
def issue_outgoing_stock(
    payload: schemas.OutgoingStockCreate,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """Issue an existing item from one authorized branch warehouse at its current cost."""
    company_id = db.info["company_id"]
    warehouse = _allowed_location(db, payload.branch_id, payload.warehouse_id)
    product = (
        db.query(models.Product)
        .filter(models.Product.id == payload.product_id, models.Product.company_id == company_id)
        .with_for_update()
        .one_or_none()
    )
    if product is None or not product.is_active:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "اختر صنفًا معرفًا ونشطًا مسبقًا")

    quantity = stock.q3(payload.quantity)
    if quantity < 1:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "الكمية الصادرة يجب ألا تقل عن 1")
    available = stock.available(db, product.id, warehouse.id)
    if quantity > available:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"الكمية المتاحة في مخزن «{warehouse.name}» هي {available} فقط — لا يمكن صرف {quantity}",
        )

    selected_serials: list[models.ProductSerial] = []
    if product.serial_tracking:
        if quantity != quantity.to_integral_value():
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "الصنف يتتبع أرقامًا تسلسلية — أدخل كمية صحيحة")
        serial_values = [value.strip() for value in payload.serials if value.strip()]
        if len(serial_values) != int(quantity):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"اختر {int(quantity)} رقمًا تسلسليًا متاحًا للصرف")
        if len(set(serial_values)) != len(serial_values):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "توجد أرقام تسلسلية مكررة في الإدخال")
        selected_serials = (
            db.query(models.ProductSerial)
            .filter(
                models.ProductSerial.company_id == company_id,
                models.ProductSerial.product_id == product.id,
                models.ProductSerial.warehouse_id == warehouse.id,
                models.ProductSerial.status == "in_stock",
                models.ProductSerial.serial.in_(serial_values),
            )
            .with_for_update()
            .all()
        )
        if {row.serial for row in selected_serials} != set(serial_values):
            raise HTTPException(status.HTTP_409_CONFLICT, "بعض الأرقام المحددة غير متاحة في هذا المخزن")
    elif payload.serials:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "الأرقام التسلسلية غير مطلوبة لهذا الصنف")

    reference = f"OUT-{uuid4().hex[:12].upper()}"
    note = (payload.note or "صرف مخزني داخلي").strip()
    unit_cost = Decimal(str(product.cost_price or 0))
    value = (unit_cost * quantity).quantize(Decimal("0.01"))

    stock.assert_no_pending_qc_lots(db, company_id, product, warehouse.id, quantity)
    stock.move_stock(
        db, product, warehouse.id, -quantity, "outgoing_stock", reference,
        user_id=user.id, reason_note=note[:200],
    )
    stock.consume_lots(db, product, warehouse.id, quantity)
    issued_at = datetime.now(timezone.utc)
    for row in selected_serials:
        row.status = "sold"
        row.sale_ref = reference
        row.sold_at = issued_at

    accounting.post_stock_variance(
        db, company_id, user.id,
        accounting.stock_movement_value(product, -quantity),
        reference=reference,
        description=f"مخزون صادر — {product.name} — {warehouse.name} — {note[:80]}",
    )
    audit(
        db, user, "outgoing_stock", "product", product,
        f"{reference} · {product.name} · -{quantity} · {warehouse.name} · تكلفة الوحدة {unit_cost} · {note[:80]}",
    )
    db.commit()
    db.refresh(product)
    from ..permissions import can
    can_view_cost = can("inventory.product.cost_view")
    return schemas.OutgoingStockOut(
        reference=reference,
        branch_id=payload.branch_id,
        branch_name=warehouse.branch.name,
        warehouse_id=warehouse.id,
        warehouse_name=warehouse.name,
        product_id=product.id,
        product_name=product.name,
        sku=product.sku,
        quantity=float(quantity),
        unit_cost=unit_cost if can_view_cost else None,
        total_cost=value if can_view_cost else None,
        reason=note,
        created_at=issued_at,
    )


def _allowed_location(db: Session, branch_id: int, warehouse_id: int) -> models.Warehouse:
    company_id = db.info["company_id"]
    branch = db.query(models.Branch).filter(
        models.Branch.id == branch_id,
        models.Branch.company_id == company_id,
        models.Branch.is_active.is_(True),
    ).first()
    if branch is None or branch_id not in db.info.get("visible_branch_ids", ()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "الفرع غير متاح لهذا المستخدم")
    warehouse = db.query(models.Warehouse).filter(
        models.Warehouse.id == warehouse_id,
        models.Warehouse.company_id == company_id,
        models.Warehouse.branch_id == branch_id,
        models.Warehouse.is_active.is_(True),
        models.Warehouse.is_transit.is_(False),
    ).first()
    if warehouse is None or warehouse_id not in db.info.get("warehouse_ids", ()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "المخزن غير متاح أو لا يتبع الفرع المحدد")
    return warehouse
