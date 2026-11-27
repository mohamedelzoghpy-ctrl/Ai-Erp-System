"""Supplier-free incoming inventory receipts at the product's current cost."""

import os
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from .. import accounting, models, schemas, stock
from ..audit import audit
from ..database import get_db
from ..deps import get_current_user

router = APIRouter(prefix="/incoming-stock", tags=["incoming stock"])


@router.get("", response_model=list[schemas.StockDocumentOut])
def list_incoming_stock(
    response: Response,
    search: str = Query(default="", max_length=120),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    """Search saved incoming-stock documents visible to this user."""
    company_id = db.info["company_id"]
    warehouse_ids = db.info.get("warehouse_ids") or ()
    query = (
        db.query(models.StockMovement, models.Product, models.Warehouse)
        .join(models.Product, models.Product.id == models.StockMovement.product_id)
        .join(models.Warehouse, models.Warehouse.id == models.StockMovement.warehouse_id)
        .filter(
            models.StockMovement.company_id == company_id,
            models.StockMovement.reason == "incoming_stock",
            models.StockMovement.change > 0,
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
        models.StockMovement.reason == "incoming_stock",
        models.StockMovement.change > 0,
        models.StockMovement.reference.in_(page_refs or [""]),
    ).order_by(models.StockMovement.created_at.desc(), models.StockMovement.id.desc()).all()
    qc_refs = {row.reference for row, _, _ in rows if row.reference}
    qc_pending_refs = set(
        value for (value,) in db.query(models.StockLot.reference).filter(
            models.StockLot.company_id == company_id,
            models.StockLot.reference.in_(qc_refs or [""]),
            models.StockLot.qc_status == "pending",
        ).all()
    )
    from ..permissions import can
    can_view_cost = can("inventory.product.cost_view")
    grouped = {}
    for movement, product, warehouse in rows:
        grouped.setdefault(movement.reference, []).append((movement, product, warehouse))
    return [_incoming_document_out(db, lines) for lines in grouped.values()]


def _incoming_document_out(db: Session, lines):
    from ..permissions import can

    can_view_cost = can("inventory.product.cost_view")
    movement, product, warehouse = lines[0]
    serial_rows = db.query(models.ProductSerial.product_id, models.ProductSerial.serial).filter(
        models.ProductSerial.company_id == movement.company_id,
        models.ProductSerial.source_ref == movement.reference,
        models.ProductSerial.product_id.in_([p.id for _, p, _ in lines]),
    ).all()
    serials_by_product = {}
    for product_id, serial in serial_rows:
        serials_by_product.setdefault(product_id, []).append(serial)
    item_outputs = []
    for line, line_product, line_warehouse in lines:
        cost = Decimal(str(line_product.cost_price or 0))
        qty = stock.q3(line.change)
        item_outputs.append(schemas.StockDocumentLineOut(
            movement_id=line.id,
            product_id=line_product.id,
            product_name=line_product.name,
            sku=line_product.sku,
            quantity=float(qty),
            warehouse_balance=float(stock.available(db, line_product.id, line_warehouse.id)),
            unit_cost=cost if can_view_cost else None,
            total_cost=(cost * qty).quantize(Decimal("0.01")) if can_view_cost else None,
            serials=serials_by_product.get(line_product.id, []),
        ))
    total_quantity = sum((stock.q3(line.change) for line, _, _ in lines), Decimal("0"))
    return schemas.StockDocumentOut(
        id=movement.id,
        reference=movement.reference,
        branch_id=warehouse.branch_id,
        branch_name=warehouse.branch.name if warehouse.branch else "—",
        warehouse_id=warehouse.id,
        warehouse_name=warehouse.name,
        product_id=product.id,
        product_name=product.name,
        sku=product.sku,
        quantity=float(total_quantity),
        reason=movement.reason_note or "",
        created_at=movement.created_at,
        qc_pending=db.query(models.StockLot.id).filter(
            models.StockLot.company_id == movement.company_id,
            models.StockLot.reference == movement.reference,
            models.StockLot.qc_status == "pending",
        ).first() is not None,
        unit_cost=Decimal(str(product.cost_price or 0)) if can_view_cost else None,
        total_cost=sum((Decimal(str(p.cost_price or 0)) * stock.q3(m.change) for m, p, _ in lines), Decimal("0")).quantize(Decimal("0.01")) if can_view_cost else None,
        warehouse_balance=float(stock.available(db, product.id, warehouse.id)),
        items=item_outputs,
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


@router.patch("/{reference}", response_model=schemas.StockDocumentOut)
def update_incoming_stock(
    reference: str,
    payload: schemas.StockDocumentUpdate,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    company_id = db.info["company_id"]
    old_lines = db.query(models.StockMovement).filter(
        models.StockMovement.company_id == company_id,
        models.StockMovement.warehouse_id.in_(db.info.get("warehouse_ids", ()) or [-1]),
        models.StockMovement.reference == reference,
        models.StockMovement.reason == "incoming_stock",
        models.StockMovement.change > 0,
    ).with_for_update().all()
    if not old_lines:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "إذن المخزون الوارد غير موجود أو غير متاح")
    _ensure_fiscal_open(db, company_id, reference)
    _ensure_no_locked_journal(db, company_id, reference)
    if db.query(models.StockLot.id).filter(models.StockLot.company_id == company_id, models.StockLot.reference == reference).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن تعديل أصناف إذن مرتبط بلوطات أو فحص جودة؛ احذف الإذن وأعد تسجيله بعد معالجة التتبع")
    if db.query(models.ProductSerial.id).filter(models.ProductSerial.company_id == company_id, models.ProductSerial.source_ref == reference).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن تعديل أصناف إذن مرتبطة بأرقام تسلسلية؛ احذف الإذن وأعد تسجيله بالأرقام الصحيحة")
    old_products = {line.id: db.query(models.Product).filter(models.Product.id == line.product_id).with_for_update().one() for line in old_lines}
    if any(product.serial_tracking for product in old_products.values()):
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن تعديل أصناف إذن يتتبع أرقامًا تسلسلية؛ احذف الإذن وأعد تسجيله بالأرقام الصحيحة")
    if payload.items is not None:
        requested = payload.items
    else:
        line = old_lines[0]
        requested = [schemas.StockDocumentLineUpdate(
            movement_id=line.id, product_id=payload.product_id or line.product_id,
            quantity=payload.quantity or stock.q3(line.change),
        )]
    if len({item.movement_id for item in requested if item.movement_id}) != len([item for item in requested if item.movement_id]) or len({item.product_id for item in requested}) != len(requested):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "لا يمكن تكرار سطر الصنف نفسه")
    if any(item.movement_id and item.movement_id not in old_products for item in requested):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "سطر الإذن غير تابع لهذا المستند")
    note = payload.note.strip()[:200] if payload.note is not None else (old_lines[0].reason_note or "")
    new_lines = []
    for item in requested:
        product = db.query(models.Product).filter(models.Product.id == item.product_id, models.Product.company_id == company_id, models.Product.is_active.is_(True)).with_for_update().one_or_none()
        if product is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "اختر صنفًا نشطًا ومسجلًا في الشركة")
        if product.serial_tracking:
            raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن إضافة أو استبدال صنف يتتبع أرقامًا تسلسلية من نافذة التعديل؛ سجّل الإذن من نموذج الإضافة مع الأرقام التسلسلية")
        quantity = stock.q3(item.quantity)
        if quantity < 1:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "الكمية الواردة يجب ألا تقل عن 1")
        new_lines.append((item.movement_id, product, quantity))
    old_value = _document_book_value(db, reference)
    for line in old_lines:
        product = old_products[line.id]
        qty = stock.q3(line.change)
        if stock.available(db, product.id, line.warehouse_id) < qty:
            raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن تعديل الإذن لأن جزءًا من كميته لم يعد متاحًا في المخزن")
        stock.move_stock(db, product, line.warehouse_id, -qty, "incoming_stock_edit", f"{reference}-EDIT", user.id, note)
        db.delete(line)
    new_value = Decimal("0")
    warehouse_id = old_lines[0].warehouse_id
    for _, product, quantity in new_lines:
        unit_cost = Decimal(str(product.cost_price or 0))
        new_value += unit_cost * quantity
        stock.move_stock(db, product, warehouse_id, quantity, "incoming_stock", reference, user.id, note)
        if os.getenv("PO_QC_GATE", "0").lower() in ("1", "true", "yes") and product.qc_required:
            db.add(models.StockLot(
                company_id=company_id, product_id=product.id, warehouse_id=warehouse_id,
                lot_code=f"{reference}-{product.sku}", source="manual", reference=reference,
                qty_received=quantity, qty_remaining=quantity, qc_status="pending",
            ))
    value_delta = (new_value - old_value).quantize(Decimal("0.01"))
    if value_delta:
        accounting.post_stock_variance(db, company_id, user.id, value_delta, reference=f"{reference}-EDIT-{uuid4().hex[:8].upper()}", description=f"تعديل أصناف إذن وارد {reference}")
    audit(db, user, "update", "incoming_stock", None, f"تعديل أصناف الإذن {reference} · عدد الأصناف {len(new_lines)}")
    db.commit()
    rows = db.query(models.StockMovement, models.Product, models.Warehouse).join(models.Product, models.Product.id == models.StockMovement.product_id).join(models.Warehouse, models.Warehouse.id == models.StockMovement.warehouse_id).filter(models.StockMovement.company_id == company_id, models.StockMovement.reference == reference, models.StockMovement.reason == "incoming_stock", models.StockMovement.change > 0).all()
    return _incoming_document_out(db, rows)


@router.delete("/{reference}", status_code=status.HTTP_204_NO_CONTENT)
def delete_incoming_stock(
    reference: str,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    company_id = db.info["company_id"]
    movements = db.query(models.StockMovement).filter(
        models.StockMovement.company_id == company_id,
        models.StockMovement.warehouse_id.in_(db.info.get("warehouse_ids", ()) or [-1]),
        models.StockMovement.reference == reference,
        models.StockMovement.reason == "incoming_stock",
        models.StockMovement.change > 0,
    ).with_for_update().all()
    if not movements:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "إذن المخزون الوارد غير موجود أو غير متاح")
    _ensure_fiscal_open(db, company_id, reference)
    _ensure_no_locked_journal(db, company_id, reference)
    products = {m.id: db.query(models.Product).filter(models.Product.id == m.product_id).with_for_update().one() for m in movements}
    total_quantity = sum((stock.q3(m.change) for m in movements), Decimal("0"))
    for movement in movements:
        product = products[movement.id]
        quantity = stock.q3(movement.change)
        if stock.available(db, product.id, movement.warehouse_id) < quantity:
            raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن حذف الإذن لأن جزءًا من كميته لم يعد متاحًا في المخزن")
    lots = db.query(models.StockLot).filter(models.StockLot.company_id == company_id, models.StockLot.reference == reference).all()
    if any(lot.qc_status != "pending" for lot in lots):
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن حذف إذن بعد اعتماد فحص الجودة")
    if any(stock.q3(lot.qty_remaining) != stock.q3(lot.qty_received) for lot in lots):
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن حذف إذن استُخدم لوطه في حركة لاحقة")
    serial_rows = db.query(models.ProductSerial).filter(models.ProductSerial.company_id == company_id, models.ProductSerial.source_ref == reference).all()
    if any(row.status != "in_stock" for row in serial_rows):
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن حذف الإذن لأن رقمًا تسلسليًا مرتبطًا بعملية لاحقة")
    for row in serial_rows:
        db.delete(row)
    for lot in lots:
        db.delete(lot)
    book_value = _document_book_value(db, reference)
    for movement in movements:
        # إصلاح انحراف الدفتر 2026-11-27: حركات المستند الأصلية تُحذف أدناه — التعويض للرصيد المُخزَّن فقط
        # (move_stock هنا كان يضيف صفًا ثانيًا في الدفتر فيتضاعف أثر المستند: ledger ≠ cache)
        stock.restore_cached_stock(db, products[movement.id], movement.warehouse_id, -stock.q3(movement.change))
        db.delete(movement)
    accounting.post_stock_variance(db, company_id, user.id, -book_value.quantize(Decimal("0.01")), reference=f"{reference}-DELETE-{uuid4().hex[:8].upper()}", description=f"عكس إذن مخزون وارد {reference}")
    audit(db, user, "delete", "incoming_stock", None, f"حذف الإذن {reference} · -{total_quantity}")
    db.commit()


def _document_movement(db: Session, company_id: int, warehouse_ids, reference: str):
    movement = db.query(models.StockMovement).filter(
        models.StockMovement.company_id == company_id,
        models.StockMovement.warehouse_id.in_(warehouse_ids or [-1]),
        models.StockMovement.reference == reference,
        models.StockMovement.reason == "incoming_stock",
        models.StockMovement.change > 0,
    ).with_for_update().one_or_none()
    if movement is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "إذن المخزون الوارد غير موجود أو غير متاح")
    return movement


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


def _incoming_out(db: Session, movement: models.StockMovement, product: models.Product):
    warehouse = db.get(models.Warehouse, movement.warehouse_id)
    from ..permissions import can
    can_view_cost = can("inventory.product.cost_view")
    qty = stock.q3(movement.change)
    unit_cost = _document_unit_cost(db, movement.reference, qty, product)
    qc_pending = db.query(models.StockLot.id).filter(models.StockLot.company_id == movement.company_id, models.StockLot.reference == movement.reference, models.StockLot.qc_status == "pending").first() is not None
    return schemas.IncomingStockOut(
        reference=movement.reference, branch_id=warehouse.branch_id, branch_name=warehouse.branch.name,
        warehouse_id=warehouse.id, warehouse_name=warehouse.name, product_id=product.id,
        product_name=product.name, sku=product.sku, quantity=float(qty),
        unit_cost=unit_cost if can_view_cost else None,
        total_cost=(unit_cost * qty).quantize(Decimal("0.01")) if can_view_cost else None,
        reason=movement.reason_note or "", created_at=movement.created_at, qc_pending=qc_pending,
    )


@router.post("", response_model=schemas.IncomingStockOut, status_code=status.HTTP_201_CREATED)
def receive_incoming_stock(
    payload: schemas.IncomingStockCreate,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """Add an existing item to a branch warehouse at its current cost; no supplier or PO is created."""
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
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "الكمية الواردة يجب ألا تقل عن 1")
    if product.serial_tracking:
        if quantity != quantity.to_integral_value():
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "الصنف يتتبع أرقامًا تسلسلية — أدخل كمية صحيحة")
        serials = [value.strip() for value in payload.serials if value.strip()]
        if len(serials) != int(quantity):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"أدخل {int(quantity)} رقمًا تسلسليًا للصنف")
        if len(set(serials)) != len(serials):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "توجد أرقام تسلسلية مكررة في الإدخال")
        existing = set(
            db.query(models.ProductSerial.serial)
            .filter(models.ProductSerial.company_id == company_id, models.ProductSerial.product_id == product.id,
                    models.ProductSerial.serial.in_(serials))
            .all()
        )
        if existing:
            raise HTTPException(status.HTTP_409_CONFLICT, "بعض الأرقام التسلسلية مسجلة مسبقًا")
    elif payload.serials:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "الأرقام التسلسلية غير مطلوبة لهذا الصنف")

    reference = f"IN-{uuid4().hex[:12].upper()}"
    note = (payload.note or "هدية / مخزون وارد بدون مورد").strip()
    unit_cost = Decimal(str(product.cost_price or 0))
    value = (unit_cost * quantity).quantize(Decimal("0.01"))

    stock.move_stock(
        db, product, warehouse.id, quantity, "incoming_stock", reference,
        user_id=user.id, reason_note=note[:200],
    )

    # المواد التي تخضع لبوابة الجودة تظل معلقة حتى اجتياز الفحص، تمامًا مثل الاستلام المعتاد.
    qc_gate = os.getenv("PO_QC_GATE", "0").lower() in ("1", "true", "yes") and product.qc_required
    if qc_gate:
        db.add(models.StockLot(
            company_id=company_id, product_id=product.id, warehouse_id=warehouse.id,
            lot_code=reference, source="manual", reference=reference,
            qty_received=quantity, qty_remaining=quantity,
            qc_status="pending",
        ))

    for serial in (payload.serials if product.serial_tracking else []):
        db.add(models.ProductSerial(
            company_id=company_id, product_id=product.id, warehouse_id=warehouse.id,
            serial=serial.strip(), status="in_stock", source_ref=reference,
        ))

    accounting.post_stock_variance(
        db, company_id, user.id,
        accounting.stock_movement_value(product, quantity),
        reference=reference,
        description=f"مخزون وارد بدون مورد — {product.name} — {warehouse.name} — {note[:80]}",
    )
    audit(
        db, user, "incoming_stock", "product", product,
        f"{reference} · {product.name} · +{quantity} · {warehouse.name} · تكلفة الوحدة {unit_cost} · {note[:80]}",
    )
    db.commit()
    db.refresh(product)
    from ..permissions import can
    can_view_cost = can("inventory.product.cost_view")
    return schemas.IncomingStockOut(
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
        created_at=datetime.now(timezone.utc),
        qc_pending=qc_gate,
    )
