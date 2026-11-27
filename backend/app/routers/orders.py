"""Purchase orders (stock in) and sales orders (stock out).

Lifecycle
  purchases: draft -> received            (received adds stock)      | draft -> cancelled
  sales:     draft -> confirmed           (confirmed removes stock)  | draft -> cancelled
Stock is only touched on the transition, inside one transaction, with row locks.
"""

from datetime import datetime, timezone
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..accounts import attach_settlement
from ..audit import audit
from ..deps import get_current_user, require_manager
from ..pagination import paginate
from ..permissions import user_has_permission
from .. import doctemplates, exports, models, schemas, stock
from ..database import get_db
from ..accounting import AccountingEngine

purchases = APIRouter(prefix="/purchase-orders", tags=["purchases"], dependencies=[Depends(get_current_user)])
sales = APIRouter(prefix="/sales-orders", tags=["sales"], dependencies=[Depends(get_current_user)])


def _require(db: Session, model, obj_id: int, label: str):
    obj = db.get(model, obj_id)
    if obj is None:
        raise HTTPException(422, f"{label} {obj_id} does not exist")
    return obj


def _order_or_404(db: Session, model, order_id: int, label: str):
    order = db.get(model, order_id)
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{label} {order_id} not found")
    return order


def _locked_order_or_404(db: Session, model, order_id: int, label: str):
    """Fetch the order with a row lock (SELECT ... FOR UPDATE) so concurrent
    lifecycle transitions of the same order are serialized before the status
    is checked and mutated. Ignored gracefully on SQLite (tests)."""
    if db.info.get("company_id") is not None and hasattr(model, "company_id"):
        query = db.query(model).filter(model.id == order_id, model.company_id == db.info["company_id"])  # type: ignore[attr-defined]
    else:
        query = db.query(model).filter(model.id == order_id)
    order = query.with_for_update().first()
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{label} {order_id} not found")
    return order


def _locked_product(db: Session, product_id: int) -> models.Product:
    product = (
        db.query(models.Product).filter(models.Product.id == product_id).with_for_update().one_or_none()
    )
    if product is None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Product {product_id} no longer exists")
    return product


def _require_draft(order, action: str):
    if order.status != "draft":
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Cannot {action}: order is already '{order.status}'"
        )


def _register_serials(db: Session, order, received_map: dict, serials_map: Optional[dict], ref: str) -> None:
    """تسجيل أرقام استلام الأصناف المتتبعة — إلزامي بمقدار الكمية المستلمة (فريدة لكل صنف)."""
    for pid, qty in received_map.items():
        product = db.get(models.Product, pid)
        if product is None or not product.serial_tracking:
            continue
        qty_d = Decimal(str(qty))
        if qty_d != qty_d.to_integral_value():
            raise HTTPException(422, f"الصنف «{product.name}» متتبع بالأرقام التسلسلية — الكميات تكون وحدات كاملة")
        qty_i = int(qty_d)
        provided = [s.strip() for s in ((serials_map or {}).get(pid) or []) if s and s.strip()]
        if len(provided) != qty_i:
            raise HTTPException(409, f"الصنف «{product.name}» متتبع بالأرقام التسلسلية — تسجيل {qty_i} رقمًا مطلوب عند الاستلام (وصل {len(provided)})")
        existing = {
            s for (s,) in db.query(models.ProductSerial.serial)
            .filter(
                models.ProductSerial.company_id == db.info["company_id"],
                models.ProductSerial.product_id == pid,
                models.ProductSerial.serial.in_(provided),
            )
            .all()
        }
        if existing:
            raise HTTPException(409, f"أرقام مسجلة بالفعل للصنف «{product.name}»: " + "، ".join(sorted(existing)))
        for s in provided:
            db.add(models.ProductSerial(  # type: ignore
                company_id=db.info["company_id"], product_id=pid, warehouse_id=order.warehouse_id,
                serial=s, status="in_stock", source_ref=ref,
            ))


def _bind_sale_serials(db: Session, order, serials_map: Optional[dict] = None) -> None:
    """ربط أرقام الأصناف المتتبعة بالبيع: المعطاة تتحقق من توفرها، والمفقودة تُختار آليًا (الأقدم أولًا)."""
    for item in order.items:
        product = db.get(models.Product, item.product_id)
        if product is None or not product.serial_tracking:
            continue
        qty_d = Decimal(str(item.quantity))
        if qty_d != qty_d.to_integral_value():
            raise HTTPException(422, f"الصنف «{product.name}» متتبع بالأرقام التسلسلية — البيع بوحدات كاملة")
        qty_i = int(qty_d)
        provided = [s.strip() for s in ((serials_map or {}).get(item.product_id) or []) if s and s.strip()]
        if provided and len(provided) != qty_i:
            raise HTTPException(422, f"الصنف «{product.name}»: ربط {qty_i} رقمًا مطلوب بالبيع (وصل {len(provided)})")
        q = (
            db.query(models.ProductSerial)
            .filter(
                models.ProductSerial.company_id == db.info["company_id"],
                models.ProductSerial.product_id == item.product_id,
                models.ProductSerial.warehouse_id == order.warehouse_id,
                models.ProductSerial.status == "in_stock",
            )
        )
        if provided:
            rows = q.filter(models.ProductSerial.serial.in_(provided)).all()
            missing = set(provided) - {r.serial for r in rows}
            if missing:
                raise HTTPException(409, f"أرقام غير متاحة للبيع للصنف «{product.name}»: " + "، ".join(sorted(missing)))
        else:
            rows = q.order_by(models.ProductSerial.id.asc()).limit(qty_i).all()
            if len(rows) < qty_i:
                raise HTTPException(409, f"لا توجد أرقام متاحة كافية للصنف «{product.name}» في مخزن البيع ({len(rows)} من {qty_i}) — سجل الأرقام أولًا")
        for r in rows:
            r.status = "sold"  # type: ignore
            r.sale_ref = f"SO-{order.id}"  # type: ignore
            r.sold_at = datetime.now(timezone.utc)  # type: ignore


def _release_sale_serials(db: Session, order, product_ids=None) -> None:
    """تحرير أرقام الفاتورة من البيع (تُعاد «متاحة» في مخزنها) — يُستخدم عند تعديل الفاتورة
    أو إلغائها حتى تُعاد الأرقام للمخزون ثم تُختار الأرقام الجديدة عند التعديل."""
    ids = set(product_ids) if product_ids is not None else {item.product_id for item in order.items}
    if not ids:
        return
    rows = (
        db.query(models.ProductSerial)
        .filter(
            models.ProductSerial.company_id == db.info["company_id"],
            models.ProductSerial.product_id.in_(ids),
            models.ProductSerial.sale_ref == f"SO-{order.id}",
            models.ProductSerial.status == "sold",
        )
        .all()
    )
    for row in rows:
        row.status = "in_stock"  # type: ignore
        row.sale_ref = None  # type: ignore
        row.sold_at = None  # type: ignore


def _lot_qc_status(product: models.Product) -> str:
    """حالة لوط الاستلام: المواد الحساسة (qc_required) تُستقبل «بانتظار الفحص» مع بوابة PO_QC_GATE."""
    import os
    if os.getenv("PO_QC_GATE", "0").lower() in ("1", "true", "yes") and getattr(product, "qc_required", False):
        return "pending"
    return "passed"


def _upsert_po_lot(db: Session, order, product: models.Product, qty: Decimal) -> None:
    """لوط تلقائي لاستلام شراء — كود اللوط = رقم أمر الشراء (التتبع العكسي)، يُراكم الاستلامات الجزئية."""
    lot = (
        db.query(models.StockLot)
        .filter(
            models.StockLot.company_id == db.info["company_id"],
            models.StockLot.product_id == product.id,
            models.StockLot.warehouse_id == order.warehouse_id,
            models.StockLot.lot_code == f"PO-{order.id}",
        )
        .first()
    )
    if lot is None:
        db.add(models.StockLot(  # type: ignore
            company_id=db.info["company_id"],
            product_id=product.id,
            warehouse_id=order.warehouse_id,
            lot_code=f"PO-{order.id}",
            source="purchase",
            reference=f"PO-{order.id}",
            qty_received=qty,
            qty_remaining=qty,
            qc_status=_lot_qc_status(product),
        ))
    else:
        lot.qty_received = Decimal(str(lot.qty_received)) + qty  # type: ignore
        lot.qty_remaining = Decimal(str(lot.qty_remaining)) + qty  # type: ignore


def _notify_po_received(db, order, *, partial: bool) -> None:
    """إشعار فوري للإدارة عند وصول أمر شراء (كليًا أو جزئيًا) — الصامت لا يُسقط الاستلام."""
    try:
        from ..notifications import notify_managers
        supplier = db.get(models.Supplier, order.supplier_id)
        name = supplier.name if supplier else f"#{order.supplier_id}"
        notify_managers(
            db, kind="event",
            title=f"📦 {'استلام جزئي' if partial else 'استلام'} أمر شراء PO-{order.id}",
            body=f"{'استُلم جزء من' if partial else 'استُلم'} أمر الشراء من «{name}» بإجمالي {order.total_amount}",
            ref=f"PO-{order.id}",
            link="/purchase-orders",
        )
    except Exception:  # noqa: BLE001 — الإشعار لا يُسقط الاستلام
        db.rollback()


def _apply_po_receipt(db: Session, order, received: dict, products: dict) -> Decimal:
    """يطبق كميات الاستلام (كليًا أو جزئيًا) بلا commit: متوسط مرجّح + حركة مخزون + لوط + received_quantity.

    received: {product_id: qty} — يُعدَّل داخل الدالة بتوزيعه على البنود بالترتيب.
    يعيد القيمة الإجمالية المستلمة (Σ كمية مستلمة × تكلفة البند) لأساس القيد المحاسبي.
    """
    gross = Decimal("0")
    # وزّع الاستلام على أسطر الصنف بالترتيب، كي تُحتسب تكلفة كل سطر مرة واحدة
    # حتى عند تكرار الصنف بتكاليف مختلفة داخل الفاتورة.
    remaining_by_product = {pid: Decimal(str(qty)) for pid, qty in received.items()}
    received_by_line: dict[int, Decimal] = {}
    items_by_product: dict[int, list] = {}
    per_product_value: dict[int, Decimal] = {}
    for item in order.items:
        items_by_product.setdefault(item.product_id, []).append(item)
        remaining = remaining_by_product.get(item.product_id, Decimal("0"))
        if remaining <= 0:
            continue
        line_remaining = max(
            Decimal(str(item.quantity)) - Decimal(str(item.received_quantity or 0)),
            Decimal("0"),
        )
        take = min(remaining, line_remaining)
        if take > 0:
            received_by_line[id(item)] = take
            remaining_by_product[item.product_id] = remaining - take
    # الاستلام الزائد المصرح به يُسجّل على آخر سطر للصنف بدل إسقاطه من الفاتورة.
    for pid, remaining in remaining_by_product.items():
        if remaining > 0 and items_by_product.get(pid):
            last_item = items_by_product[pid][-1]
            received_by_line[id(last_item)] = received_by_line.get(id(last_item), Decimal("0")) + remaining
            remaining_by_product[pid] = Decimal("0")
    for item in order.items:
        qty = received_by_line.get(id(item), Decimal("0"))
        if qty <= 0:
            continue
        value = Decimal(str(item.unit_cost)) * qty
        gross += value
        per_product_value[item.product_id] = per_product_value.get(item.product_id, Decimal("0")) + value
    for pid in per_product_value:
        matching = [it for it in order.items if it.product_id == pid]
        already_received = any(Decimal(str(it.received_quantity or 0)) > 0 for it in matching)
        if not already_received and all(it.cost_price_before_receipt is None for it in matching):
            product = products[pid]
            movement_id = db.query(func.max(models.StockMovement.id)).filter(
                models.StockMovement.company_id == db.info["company_id"],
                models.StockMovement.product_id == pid,
            ).scalar() or 0
            for it in matching:
                it.cost_price_before_receipt = Decimal(str(product.cost_price or 0))
                it.stock_quantity_before_receipt = Decimal(str(product.quantity or 0))
                it.stock_movement_id_before_receipt = movement_id
    for pid, value in per_product_value.items():
        product = products[pid]
        qty = received[pid]
        old_qty = max(Decimal(str(product.quantity or 0)), Decimal("0"))
        old_cost = Decimal(str(product.cost_price or 0))
        new_qty = old_qty + qty
        product.cost_price = ((old_qty * old_cost + value) / new_qty).quantize(Decimal("0.01")) if new_qty > 0 else product.cost_price
    for pid, qty in received.items():
        if qty <= 0:
            continue
        product = products[pid]
        stock.move_stock(db, product, order.warehouse_id, qty, "purchase_receipt", f"PO-{order.id}")  # type: ignore
        _upsert_po_lot(db, order, product, qty)
    for item in order.items:
        take = received_by_line.get(id(item), Decimal("0"))
        if take > 0:
            item.received_quantity = Decimal(str(item.received_quantity or 0)) + take  # type: ignore
    return gross


# ======================= Purchases =======================
@purchases.post("/from-suggestions", response_model=schemas.PurchaseOrderOut, status_code=status.HTTP_201_CREATED)
def create_purchase_order_from_suggestions(
    payload: dict,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """مسودة أمر شراء من اقتراحات الشراء: كميات مقترحة بتكلفة المتوسط المرجح — بلا حركة مخزون حتى الاستلام."""

    supplier = db.query(models.Supplier).filter(
        models.Supplier.id == payload.get("supplier_id"), models.Supplier.company_id == db.info["company_id"]
    ).first()
    if supplier is None:
        raise HTTPException(422, "المورد غير موجود")
    from .reports import _purchase_suggestion_rows  # مصدر الحقيقة نفسه (استيراد متأخر لتفادي الدورية)
    warehouse = db.query(models.Warehouse).filter(
        models.Warehouse.id == payload.get("warehouse_id"), models.Warehouse.company_id == db.info["company_id"]
    ).first()
    if warehouse is None:
        raise HTTPException(422, "المخزن غير موجود")
    wanted_ids = set(payload.get("product_ids") or [])
    rows = _purchase_suggestion_rows(db, warehouse_id=warehouse.id, supplier_id=supplier.id)
    rows = [r for r in rows if not wanted_ids or r["product_id"] in wanted_ids]
    if not rows:
        raise HTTPException(409, "لا اقتراحات مطابقة لهذا المورد/المخزن")

    order = models.PurchaseOrder(
        supplier_id=supplier.id, warehouse_id=warehouse.id,  # type: ignore
        notes="مسودة من اقتراحات الشراء", status="draft",
    )
    total = Decimal("0")
    for r in rows:
        qty = Decimal(str(r["suggested_qty"])).quantize(Decimal("0.001"))
        cost = Decimal(str(r["cost_price"]))
        order.items.append(models.PurchaseOrderItem(
            product_id=r["product_id"], quantity=qty, unit_cost=cost,  # type: ignore
        ))
        total += cost * qty
    order.total_amount = total.quantize(Decimal("0.01"))  # type: ignore
    db.add(order)
    db.flush()
    audit(db, user, "create", "purchase_order", order,
          f"مسودة من اقتراحات الشراء · {len(rows)} صنف · الإجمالي {order.total_amount}")
    db.commit()
    db.refresh(order)
    return order


@purchases.post("", response_model=schemas.PurchaseOrderOut, status_code=status.HTTP_201_CREATED)
def create_purchase_order(payload: schemas.PurchaseOrderCreate, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    supplier = _require(db, models.Supplier, payload.supplier_id, "Supplier")
    _require(db, models.Warehouse, payload.warehouse_id, "Warehouse")
    safe = None
    if payload.payment_mode == "cash":
        if payload.safe_id is None:
            raise HTTPException(422, "Choose a safe for a cash purchase")
        safe = db.get(models.Safe, payload.safe_id)
        if safe is None or safe.company_id != db.info["company_id"] or not safe.is_active:
            raise HTTPException(422, "Safe not found or inactive")

    order = models.PurchaseOrder(
        supplier_id=payload.supplier_id, warehouse_id=payload.warehouse_id, notes=payload.notes  # type: ignore
    )
    total = Decimal("0")
    products = {}
    for item in payload.items:
        if getattr(item, "uom", "piece") == "pack":
            prod = db.get(models.Product, item.product_id)
            if prod is not None:
                item.quantity = float(Decimal(str(item.quantity)) * Decimal(str(prod.pack_qty or 1)))
        product = _require(db, models.Product, item.product_id, "Product")
        products[product.id] = product
        order.items.append(
            models.PurchaseOrderItem(
                product_id=product.id, quantity=item.quantity, unit_cost=item.unit_cost  # type: ignore
            )
        )
        total += item.unit_cost * Decimal(str(item.quantity))
    discount = total * payload.discount_value / Decimal("100") if payload.discount_mode == "percent" else payload.discount_value
    if discount > total:
        raise HTTPException(422, "Purchase discount cannot exceed the subtotal")
    taxable = total - discount
    tax = (taxable * payload.tax_rate / Decimal("100")).quantize(Decimal("0.01"))
    total = taxable + tax
    order.total_amount = total  # type: ignore
    order.discount_amount = discount  # type: ignore
    order.tax_amount = tax  # type: ignore
    from ..pricing import resolve_currency
    _currency, _rate = resolve_currency(db, getattr(payload, "currency_id", None))
    if _currency is not None:
        order.currency_id = _currency.id  # type: ignore
        order.exchange_rate = _rate  # type: ignore
        order.foreign_total = (total / _rate).quantize(Decimal("0.01"))  # type: ignore
    if payload.discount_value or payload.tax_rate:
        discount_note = f"الخصم: {discount:.2f}" + (f" ({payload.discount_value}%)" if payload.discount_mode == "percent" else "")
        tax_note = f"ضريبة القيمة المضافة {payload.tax_rate}%: {tax:.2f}"
        order.notes = " · ".join(x for x in (payload.notes, discount_note, tax_note) if x)  # type: ignore
    db.add(order)
    db.flush()

    if not payload.auto_receive:
        # مسودة بلا استلام: المخزون والقيد والدفع كلها لاحقًا (/receive أو /receive-partial)
        if payload.payment_mode == "cash":
            db.rollback()
            raise HTTPException(422, "الدفع النقدي يتطلب استلامًا فوريًا — أنشئ الأمر آجلًا كمسودة ثم استلم وادفع")
        audit(db, user, "create", "purchase_order", order, f"مسودة — استلام لاحق · الإجمالي {total}")
        db.commit()
        db.refresh(order)
        attach_settlement(db, "supplier", order)
        return order

    # Receipt is immediate; stock, cost, payable, and cash settlement commit atomically.
    # المتوسط المرجح: تكلفة الاستلام تُحتسب مرة واحدة لكل منتج (بنوده مجتمعة)
    received_qty: dict = {}
    for item in order.items:
        received_qty[item.product_id] = received_qty.get(item.product_id, Decimal("0")) + Decimal(str(item.quantity))
    _apply_po_receipt(db, order, dict(received_qty), products)
    _register_serials(db, order, received_qty, payload.serials, f"PO-{order.id}")
    order.status = "received"  # type: ignore

    from ..accounting import VAT_INPUT_CODE, link_party_coa, link_safe_coa, seed_default_coa
    company_id = db.info["company_id"]
    seed_default_coa(db, company_id)
    link_party_coa(db, supplier, company_id, is_customer=False)
    inventory_acc = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == "1101").first()
    if not inventory_acc or not supplier.chart_account_id:
        db.rollback()
        raise HTTPException(409, "Purchase accounting accounts could not be initialized")
    # فصل ضريبة المدخلات: مدين المخزون (صافي) + مدين 1145 (ضريبة) · دائن المورد (إجمالي)
    po_tax = tax if payload.tax_rate else Decimal("0")  # ضريبة أمر الشراء المحسوبة أعلاه
    po_items = [
        {"account_id": inventory_acc.id, "debit": total - po_tax, "credit": 0},
        {"account_id": supplier.chart_account_id, "debit": 0, "credit": total},
    ]
    if po_tax > 0:
        vat_in_acc = db.query(models.ChartAccount).filter(
            models.ChartAccount.company_id == company_id, models.ChartAccount.code == VAT_INPUT_CODE
        ).first()
        if vat_in_acc is None or vat_in_acc.is_group:
            db.rollback()
            raise HTTPException(409, "حساب ضريبة المشتريات (1145) غير موجود — حدّث شجرة الحسابات")
        po_items.insert(1, {"account_id": vat_in_acc.id, "debit": po_tax, "credit": 0})
    AccountingEngine.create_entry(
        db=db,
        company_id=company_id,
        user_id=user.id,
        description=f"Purchase Receipt PO-{order.id}",
        items=po_items,
        reference=f"PO-{order.id}",
    )

    payment = None
    if payload.payment_mode == "cash":
        link_safe_coa(db, safe, company_id)
        if not safe.chart_account_id:
            db.rollback()
            raise HTTPException(409, "Safe accounting account could not be initialized")
        payment = models.Payment(
            supplier_id=supplier.id,
            safe_id=safe.id,
            amount=total,
            method="cash",
            reference=f"PO-{order.id}",
            paid_on=datetime.now(exports.LOCAL_TZ).date(),
            created_by=user.id,
        )
        db.add(payment)
        db.flush()
        AccountingEngine.create_entry(
            db=db,
            company_id=company_id,
            user_id=user.id,
            description=f"Cash purchase payment PO-{order.id}",
            items=[
                {"account_id": supplier.chart_account_id, "debit": total, "credit": 0},
                {"account_id": safe.chart_account_id, "debit": 0, "credit": total},
            ],
            reference=f"PO-{order.id}",
        )
        safe.balance = (safe.balance or 0) - total

    audit(db, user, "create", "purchase_order", order, f"{'نقدي' if payment else 'آجل'} · استلام فوري · الإجمالي {total}")
    if payment:
        audit(db, user, "create", "payment", payment, f"دفع نقدي للمورد {supplier.name} · {total}")
    db.commit()
    db.refresh(order)
    attach_settlement(db, "supplier", order)
    return order


@purchases.get("", response_model=List[schemas.PurchaseOrderOut])
def list_purchase_orders(
    response: Response,
    status_filter: Optional[str] = None,
    supplier_id: Optional[int] = None,
    search: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
):
    query = db.query(models.PurchaseOrder)
    if status_filter:
        query = query.filter(models.PurchaseOrder.status == status_filter)
    if supplier_id is not None:
        query = query.filter(models.PurchaseOrder.supplier_id == supplier_id)
    if search:
        # محرك البحث كصفحة الموردين: اسم/كود/هاتف المورد · ملاحظات الأمر · رقم الأمر (أرقام)
        like = f"%{search.strip()}%"
        conds: list = [
            models.Supplier.name.ilike(like),
            models.Supplier.phone.ilike(like),
            models.Supplier.code.ilike(like),
            models.PurchaseOrder.notes.ilike(like),
        ]
        if search.strip().isdigit():
            conds.append(models.PurchaseOrder.id == int(search.strip()))
        query = query.join(models.PurchaseOrder.supplier).filter(or_(*conds))
    rows = paginate(query, response, skip, limit, models.PurchaseOrder.id.desc())
    attach_settlement(db, "supplier", rows)
    return rows


@purchases.get("/{order_id}", response_model=schemas.PurchaseOrderOut)
def get_purchase_order(order_id: int, db: Session = Depends(get_db)):
    order = _order_or_404(db, models.PurchaseOrder, order_id, "Purchase order")
    attach_settlement(db, "supplier", order)
    return order


@purchases.post("/{order_id}/receive", response_model=schemas.PurchaseOrderOut)
def receive_purchase_order(order_id: int, request: Request, payload: Optional[schemas.PartialReceiveIn] = None, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """Mark goods as received: adds stock, updates each product's cost price, logs movements."""
    order = _locked_order_or_404(db, models.PurchaseOrder, order_id, "Purchase order")
    _require_draft(order, "receive")
    # فحص سقف المديونية للمورد قبل استلام المشتريات وتوليد التزام الدفع
    from ..accounts import check_supplier_credit_limit
    check_supplier_credit_limit(db, order.supplier_id, Decimal(str(order.total_amount)), perms=getattr(request.state, "permissions", None))
    # المتوسط المرجّح — نفس منطق الاستلام الفوري في الإنشاء (لا تكلفة آخر سطر)
    received_qty: dict = {}
    products: dict = {}
    for item in order.items:
        products[item.product_id] = _locked_product(db, item.product_id)
        received_qty[item.product_id] = received_qty.get(item.product_id, Decimal("0")) + Decimal(str(item.quantity))
    _apply_po_receipt(db, order, dict(received_qty), products)
    _register_serials(db, order, received_qty, payload.serials if payload is not None else None, f"PO-{order.id}")
    order.status = "received"  # type: ignore
    # إشعار فوري للإدارة: وصل أمر الشراء (بيان فوري — ليس بانتظار دورة المجدول)
    _notify_po_received(db, order, partial=False)

    # Accounting: Debit Inventory, Credit Supplier
    from ..accounting import VAT_INPUT_CODE, seed_default_coa, link_party_coa
    seed_default_coa(db, db.info["company_id"])
    supplier = db.get(models.Supplier, order.supplier_id)
    if supplier is not None:
        link_party_coa(db, supplier, db.info["company_id"], is_customer=False)
    inventory_acc = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == db.info["company_id"], models.ChartAccount.code == "1101").first()
    if not inventory_acc or not supplier or not supplier.chart_account_id:
        db.rollback()
        raise HTTPException(409, "Purchase accounting accounts could not be initialized")
    # فصل ضريبة المدخلات (نفس سياسة الاستلام الفوري): مدين المخزون (صافي الضريبة)
    # + مدين 1145 (ضريبة أمر الشراء المحفوظة) · دائن المورد (الإجمالي).
    # أوامر قديمة سبقت التخزين (tax_amount=0) تُرحّل كالسابق دون تفكيك.
    po_tax = Decimal(str(order.tax_amount or 0))
    po_items = [
        {"account_id": inventory_acc.id, "debit": Decimal(str(order.total_amount)) - po_tax, "credit": 0},
        {"account_id": supplier.chart_account_id, "debit": 0, "credit": order.total_amount},
    ]
    if po_tax > 0:
        vat_in_acc = db.query(models.ChartAccount).filter(
            models.ChartAccount.company_id == db.info["company_id"], models.ChartAccount.code == VAT_INPUT_CODE
        ).first()
        if vat_in_acc is None or vat_in_acc.is_group:
            db.rollback()
            raise HTTPException(409, "حساب ضريبة المشتريات (1145) غير موجود — حدّث شجرة الحسابات")
        po_items.insert(1, {"account_id": vat_in_acc.id, "debit": po_tax, "credit": 0})
    AccountingEngine.create_entry(
        db=db,
        company_id=db.info["company_id"],
        user_id=user.id,
        description=f"Purchase Receipt PO-{order.id}",
        items=po_items,
        reference=f"PO-{order.id}"
    )

    audit(db, user, 'receive', 'purchase_order', order, f"إجمالي {order.total_amount}")
    db.commit()
    db.refresh(order)
    return order


@purchases.post("/{order_id}/receive-partial", response_model=schemas.PurchaseOrderOut)
def receive_purchase_order_partial(
    order_id: int,
    payload: schemas.PartialReceiveIn,
    request: Request,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """استلام جزئي لأمر شراء: كميات محددة تُجمع على الاستلامات السابقة.

    التكلفة (متوسط مرجّح) والقيد المحاسبي على الجزء المستلم فقط — الخصم والضريبة
    يُوزَّعان بنسبة ما استُلم من إجمالي الأمر. التجاوز فوق المطلوب يتطلب
    صلاحية purchasing.order.over_receive."""
    from ..accounts import check_supplier_credit_limit

    order = _locked_order_or_404(db, models.PurchaseOrder, order_id, "Purchase order")
    if order.status not in ("draft", "partial"):
        raise HTTPException(409, f"الاستلام الجزئي يتطلب أمرًا مسودة أو جزئي الاستلام (الحالة: {order.status})")

    items_by_pid: dict = {}
    for it in order.items:
        items_by_pid.setdefault(it.product_id, []).append(it)
    wanted: dict = {}
    for ln in payload.items:
        wanted[ln.product_id] = wanted.get(ln.product_id, Decimal("0")) + Decimal(str(ln.quantity))

    perms = getattr(request.state, "permissions", None) or set()
    over_allowed = user_has_permission(perms, "purchasing.order.over_receive")
    for pid, qty in wanted.items():
        lines = items_by_pid.get(pid)
        if not lines:
            raise HTTPException(422, f"الصنف {pid} ليس في أمر الشراء")
        remaining = sum(
            (Decimal(str(it.quantity)) - Decimal(str(it.received_quantity or 0)) for it in lines), Decimal("0")
        )
        if qty > remaining and not over_allowed:
            raise HTTPException(409, f"الصنف {pid}: المتبقي للاستلام {remaining} فقط — التجاوز يتطلب صلاحية «استلام أكثر من المطلوب»")

    products = {pid: _locked_product(db, pid) for pid in sorted(wanted)}
    gross = _apply_po_receipt(db, order, dict(wanted), products)
    _register_serials(db, order, dict(wanted), payload.serials, f"PO-{order.id}")

    # القيد بالنسبة المستلمة: الخصم يُوزَّع بنسبة القيمة المستلمة، والضريبة بنسبة الصافي
    order_gross = sum((Decimal(str(it.quantity)) * it.unit_cost for it in order.items), Decimal("0"))
    discount_share = (Decimal(str(order.discount_amount or 0)) * gross / order_gross) if order_gross > 0 else Decimal("0")
    net = gross - discount_share
    order_net = order_gross - Decimal(str(order.discount_amount or 0))
    tax_share = (Decimal(str(order.tax_amount or 0)) * net / order_net) if order_net > 0 else Decimal("0")
    credit_total = net + tax_share

    check_supplier_credit_limit(db, order.supplier_id, credit_total, perms=perms)

    supplier = None
    if credit_total != 0 or net != 0:
        from ..accounting import VAT_INPUT_CODE, seed_default_coa, link_party_coa
        seed_default_coa(db, db.info["company_id"])
        supplier = db.get(models.Supplier, order.supplier_id)
        if supplier is not None:
            link_party_coa(db, supplier, db.info["company_id"], is_customer=False)
        inventory_acc = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == db.info["company_id"], models.ChartAccount.code == "1101").first()
        if not inventory_acc or not supplier or not supplier.chart_account_id:
            db.rollback()
            raise HTTPException(409, "Purchase accounting accounts could not be initialized")
        po_items = [
            {"account_id": inventory_acc.id, "debit": net, "credit": 0},
            {"account_id": supplier.chart_account_id, "debit": 0, "credit": credit_total},
        ]
        if tax_share > 0:
            vat_in_acc = db.query(models.ChartAccount).filter(
                models.ChartAccount.company_id == db.info["company_id"], models.ChartAccount.code == VAT_INPUT_CODE
            ).first()
            if vat_in_acc is None or vat_in_acc.is_group:
                db.rollback()
                raise HTTPException(409, "حساب ضريبة المشتريات (1145) غير موجود — حدّث شجرة الحسابات")
            po_items.insert(1, {"account_id": vat_in_acc.id, "debit": tax_share, "credit": 0})
        AccountingEngine.create_entry(
            db=db,
            company_id=db.info["company_id"],
            user_id=user.id,
            description=f"Purchase Receipt (partial) PO-{order.id}",
            items=po_items,
            reference=f"PO-{order.id}",
        )

    fully = all(
        Decimal(str(it.received_quantity or 0)) >= Decimal(str(it.quantity))
        for it in order.items
    )
    order.status = "received" if fully else "partial"  # type: ignore
    _notify_po_received(db, order, partial=not fully)
    audit(db, user, "receive", "purchase_order", order, f"استلام جزئي بقيمة {gross} — الحالة {order.status}")
    db.commit()
    db.refresh(order)
    attach_settlement(db, "supplier", order)
    return order


@purchases.post("/{order_id}/cancel", response_model=schemas.PurchaseOrderOut)
def cancel_purchase_order(order_id: int, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    order = _locked_order_or_404(db, models.PurchaseOrder, order_id, "Purchase order")
    _require_draft(order, "cancel")
    order.status = "cancelled"  # type: ignore
    audit(db, user, 'cancel', 'purchase_order', order, None)
    db.commit()
    db.refresh(order)
    return order


def _receipt_reversal_guards(db: Session, order) -> None:
    """حراس عكس الاستلام: مرتجع مسجل · دفعة مسددة · أصناف متتبعة بالأرقام التسلسلية.
    تخطئ 409 برسالة عربية واضحة — تستدعى قبل أي تعديل على الجلسة."""
    if db.query(models.PurchaseReturn).filter(models.PurchaseReturn.order_id == order.id).first():
        raise HTTPException(409, "سُجل مرتجع شراء على هذا الأمر — لا يمكن تعديله أو حذفه")
    attach_settlement(db, "supplier", order)
    if Decimal(str(order.paid_amount or 0)) > 0:
        raise HTTPException(409, "سُددت دفعة على هذا الأمر — لا يمكن تعديله أو حذفه قبل إلغاء سند الدفع")
    for it in order.items:
        product = db.get(models.Product, it.product_id)
        if product is not None and product.serial_tracking:
            raise HTTPException(409, f"الصنف «{product.name}» متتبع بالأرقام التسلسلية — لا يمكن عكس استلامه من الشاشة")
        if Decimal(str(it.received_quantity or 0)) > 0 and (
            it.cost_price_before_receipt is None
            or it.stock_quantity_before_receipt is None
            or it.stock_movement_id_before_receipt is None
        ):
            raise HTTPException(409, "لا توجد لقطة تكلفة تاريخية لهذا الاستلام القديم — لا يمكن عكس متوسط التكلفة بأمان")
    # حافظ على الحارس الصريح لنفاد البضاعة، قبل فحص بقية الحركات اللاحقة.
    received_by_product: dict[int, Decimal] = {}
    for it in order.items:
        qty = Decimal(str(it.received_quantity or 0))
        if qty > 0:
            received_by_product[it.product_id] = received_by_product.get(it.product_id, Decimal("0")) + qty
    for pid, qty in received_by_product.items():
        if stock.available(db, pid, order.warehouse_id) < qty:
            product = db.get(models.Product, pid)
            raise HTTPException(409, f"الصنف «{product.name if product else pid}» تم صرفه من المخزون — لا يمكن عكس الاستلام")
    # لا تستعد متوسطًا تاريخيًا إذا حدثت أي حركة أخرى بعد الاستلام؛ قد تكون
    # مبيعات/تحويلات/استلامات لاحقة قد استهلكت أو أعادت تقييم المخزون.
    for pid in sorted(received_by_product):
        baseline = min(
            it.stock_movement_id_before_receipt or 0
            for it in order.items
            if it.product_id == pid and Decimal(str(it.received_quantity or 0)) > 0
        )
        later = db.query(models.StockMovement.id).filter(
            models.StockMovement.company_id == db.info["company_id"],
            models.StockMovement.product_id == pid,
            models.StockMovement.id > baseline,
            or_(models.StockMovement.reference.is_(None), models.StockMovement.reference != f"PO-{order.id}"),
        ).first()
        if later is not None:
            product = db.get(models.Product, pid)
            raise HTTPException(409, f"حدثت حركة أخرى للصنف «{product.name if product else pid}» بعد استلام الأمر — لا يمكن عكس التكلفة بأمان")
        product = db.get(models.Product, pid)
        matching = [it for it in order.items if it.product_id == pid and Decimal(str(it.received_quantity or 0)) > 0]
        received_qty = sum((Decimal(str(it.received_quantity or 0)) for it in matching), Decimal("0"))
        baseline_qty = Decimal(str(matching[0].stock_quantity_before_receipt))
        baseline_cost = Decimal(str(matching[0].cost_price_before_receipt))
        expected_qty = baseline_qty + received_qty
        expected_cost = (
            (baseline_qty * baseline_cost + sum((Decimal(str(it.unit_cost)) * Decimal(str(it.received_quantity or 0)) for it in matching), Decimal("0")))
            / expected_qty
        ).quantize(Decimal("0.01")) if expected_qty > 0 else baseline_cost
        if product is None or Decimal(str(product.quantity or 0)) != expected_qty or Decimal(str(product.cost_price or 0)) != expected_cost:
            raise HTTPException(409, "تغير رصيد أو تكلفة الصنف منذ تسجيل لقطة الاستلام — لا يمكن عكس المتوسط بأمان")


def _reverse_po_receipt(db: Session, order, user: models.User) -> None:
    """عكس استلام أمر شراء مستلم: خصم الكميات المُستلمة من المخزن + حذف أرقامه التسلسلية + قيد عكسي.
    بلا commit — المتصل يكمل أو يتراجع. ترفع 409 عند عدم كفاية الأرصدة (بضاعة تم صرفها)."""
    received: dict = {}
    for item in order.items:
        qty = Decimal(str(item.received_quantity or 0))
        if qty > 0:
            received[item.product_id] = received.get(item.product_id, Decimal("0")) + qty
    for pid in sorted(received):
        product = _locked_product(db, pid)
        qty = received[pid]
        on_shelf = stock.available(db, pid, order.warehouse_id)
        if on_shelf < qty:
            db.rollback()
            raise HTTPException(409, f"الصنف «{product.name}» تم صرفه من المخزون — لا يمكن عكس الاستلام (المتاح {stock.q3(on_shelf)} والمطلوب عكسه {stock.q3(qty)})")
        stock.move_stock(db, product, order.warehouse_id, -qty, "purchase_reversal", f"PO-{order.id}", user_id=user.id)
        # اعكس لوط أمر الشراء نفسه، لا تستهلك لوطًا افتتاحيًا أقدم بالخطأ.
        po_lot = db.query(models.StockLot).filter(
            models.StockLot.company_id == db.info["company_id"],
            models.StockLot.product_id == pid,
            models.StockLot.warehouse_id == order.warehouse_id,
            models.StockLot.lot_code == f"PO-{order.id}",
        ).with_for_update().first()
        if po_lot is not None:
            lot_remaining = Decimal(str(po_lot.qty_remaining or 0))
            if lot_remaining < qty:
                db.rollback()
                raise HTTPException(409, f"رصيد لوط الاستلام PO-{order.id} للصنف «{product.name}» لا يكفي لعكس الفاتورة بأمان")
            po_lot.qty_remaining = lot_remaining - qty  # type: ignore
        else:
            # أوامر قديمة قبل إنشاء لوطات الاستلام: حافظ على سلوك التوافق السابق.
            stock.consume_lots(db, product, order.warehouse_id, qty)
        # اللقطة واحدة لكل صنف داخل الأمر (تكرار الصنف في البنود لا يغيرها).
        snapshot = next(it for it in order.items if it.product_id == pid and it.cost_price_before_receipt is not None)
        product.cost_price = Decimal(str(snapshot.cost_price_before_receipt))  # type: ignore
    db.query(models.ProductSerial).filter(  # أرقام الأمر المسجلة (in_stock بعد الحارس أعلاه)
        models.ProductSerial.company_id == db.info["company_id"],
        models.ProductSerial.source_ref == f"PO-{order.id}",
        models.ProductSerial.status == "in_stock",
    ).delete(synchronize_session=False)
    # قيد عكسي وفق دفاتر المشروع (لا حذف قيود): مدين المورد · دائن المخزون (صافي) + دائن ضريبة المدخلات
    # اعكس القيود المرحّلة الفعلية للاستلام (كاملة/جزئية/تعديلات سابقة) بندًا
    # بندًا؛ لا تستخدم إجمالي الأمر لأن partial لا يرحّل إلا الجزء المستلم.
    company_id = db.info["company_id"]
    entries = db.query(models.JournalEntry).filter(
        models.JournalEntry.company_id == company_id,
        models.JournalEntry.reference == f"PO-{order.id}",
        models.JournalEntry.description.like("Purchase Receipt%"),
        models.JournalEntry.status == "posted",
    ).all()
    if not entries:
        db.rollback()
        raise HTTPException(409, "لا يوجد قيد استلام مرحّل يمكن عكسه — راجع الأستاذ العام قبل حذف الأمر")
    net_by_account: dict[tuple[int, Optional[int]], Decimal] = {}
    for entry in entries:
        for line in entry.items:
            key = (line.account_id, line.cost_center_id)
            net_by_account[key] = net_by_account.get(key, Decimal("0")) + Decimal(str(line.debit or 0)) - Decimal(str(line.credit or 0))
    rev_items = []
    for (account_id, cost_center_id), net in sorted(net_by_account.items()):
        if net > 0:
            rev_items.append({"account_id": account_id, "debit": 0, "credit": net, "cost_center_id": cost_center_id})
        elif net < 0:
            rev_items.append({"account_id": account_id, "debit": -net, "credit": 0, "cost_center_id": cost_center_id})
    if not rev_items:
        db.rollback()
        raise HTTPException(409, "صافي قيود الاستلام يساوي صفرًا — لا يمكن إنشاء قيد عكسي آمن")
    AccountingEngine.create_entry(
        db=db, company_id=company_id, user_id=user.id,
        description=f"Purchase Receipt Reversal PO-{order.id}",
        items=rev_items, reference=f"PO-{order.id}",
    )


@purchases.put("/{order_id}", response_model=schemas.PurchaseOrderOut)
def update_purchase_order(order_id: int, payload: schemas.PurchaseOrderUpdate, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """تعديل أمر شراء: المسودة تُعدَّل مباشرة · المستلم يُعكس استلامه ثم يُعاد استلام البيانات الجديدة
    (متوسط التكلفة يُحسب من جديد وقيود الاستلام تُعكس بقيد عكسي ثم قيد جديد)."""
    order = _locked_order_or_404(db, models.PurchaseOrder, order_id, "Purchase order")
    if order.status == "cancelled":
        raise HTTPException(409, "لا يمكن تعديل أمر شراء ملغاة — أنشئ أمرًا جديدًا")
    if order.status == "partial":
        raise HTTPException(409, "أكمل استلام الأمر أولًا ثم عدّله، أو استخدم مرتجع الشراء")
    was_received = order.status != "draft"
    if was_received:
        _receipt_reversal_guards(db, order)
        for item in payload.items:
            product = db.get(models.Product, item.product_id)
            if product is not None and product.serial_tracking:
                raise HTTPException(
                    409,
                    f"الصنف «{product.name}» متتبع بالأرقام التسلسلية — لا يمكن إضافته إلى فاتورة مستلمة من شاشة التعديل؛ استخدم الاستلام مع إدخال الأرقام التسلسلية",
                )
        _reverse_po_receipt(db, order, user)
    supplier = _require(db, models.Supplier, payload.supplier_id, "Supplier")
    _require(db, models.Warehouse, payload.warehouse_id, "Warehouse")

    total = Decimal("0")
    converted: list = []
    products: dict = {}
    for item in payload.items:
        if getattr(item, "uom", "piece") == "pack":
            prod = db.get(models.Product, item.product_id)
            if prod is not None:
                item.quantity = float(Decimal(str(item.quantity)) * Decimal(str(prod.pack_qty or 1)))
        product = _locked_product(db, item.product_id)
        products[product.id] = product
        converted.append(models.PurchaseOrderItem(
            product_id=product.id, quantity=item.quantity, unit_cost=item.unit_cost  # type: ignore
        ))
        total += item.unit_cost * Decimal(str(item.quantity))
    discount = total * payload.discount_value / Decimal("100") if payload.discount_mode == "percent" else payload.discount_value
    if discount > total:
        raise HTTPException(422, "Purchase discount cannot exceed the subtotal")
    taxable = total - discount
    tax = (taxable * payload.tax_rate / Decimal("100")).quantize(Decimal("0.01"))
    total = taxable + tax

    order.supplier_id = supplier.id  # type: ignore
    order.warehouse_id = payload.warehouse_id  # type: ignore
    order.total_amount = total  # type: ignore
    order.discount_amount = discount  # type: ignore
    order.tax_amount = tax  # type: ignore
    from ..pricing import resolve_currency
    _currency, _rate = resolve_currency(db, payload.currency_id)
    if _currency is not None:
        order.currency_id = _currency.id  # type: ignore
        order.exchange_rate = _rate  # type: ignore
        order.foreign_total = (total / _rate).quantize(Decimal("0.01"))  # type: ignore
    else:
        order.currency_id = None  # type: ignore
        order.exchange_rate = None  # type: ignore
        order.foreign_total = None  # type: ignore
    order.notes = payload.notes  # type: ignore
    if payload.discount_value or payload.tax_rate:
        discount_note = f"الخصم: {discount:.2f}" + (f" ({payload.discount_value}%)" if payload.discount_mode == "percent" else "")
        tax_note = f"ضريبة القيمة المضافة {payload.tax_rate}%: {tax:.2f}"
        order.notes = " · ".join(x for x in (payload.notes, discount_note, tax_note) if x)  # type: ignore

    order.items = converted  # type: ignore
    if was_received:
        # إعادة الاستلام بالبيانات الجديدة: متوسط مرجّح + حركة مخزون + لوط + قيد استلام جديد
        received_qty: dict = {}
        for item in converted:
            received_qty[item.product_id] = received_qty.get(item.product_id, Decimal("0")) + Decimal(str(item.quantity))
        _apply_po_receipt(db, order, received_qty, products)
        order.status = "received"  # type: ignore
        from ..accounting import VAT_INPUT_CODE, seed_default_coa
        company_id = db.info["company_id"]
        seed_default_coa(db, company_id)
        inventory_acc = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == "1101").first()
        if not inventory_acc or not supplier.chart_account_id:
            db.rollback()
            raise HTTPException(409, "حسابات قيد الاستلام غير متوفرة — حدّث شجرة الحسابات")
        receipt_items = [
            {"account_id": inventory_acc.id, "debit": total - tax, "credit": 0},
            {"account_id": supplier.chart_account_id, "debit": 0, "credit": total},
        ]
        if tax > 0:
            vat_in_acc = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == VAT_INPUT_CODE).first()
            if vat_in_acc is None or vat_in_acc.is_group:
                db.rollback()
                raise HTTPException(409, "حساب ضريبة المشتريات (1145) غير موجود — حدّث شجرة الحسابات")
            receipt_items.insert(1, {"account_id": vat_in_acc.id, "debit": tax, "credit": 0})
        AccountingEngine.create_entry(
            db=db, company_id=company_id, user_id=user.id,
            description=f"Purchase Receipt PO-{order.id} (edited)",
            items=receipt_items, reference=f"PO-{order.id}",
        )
        audit(db, user, "update", "purchase_order", order, f"تعديل أمر مستلم (عكس وإعادة استلام) · الإجمالي {total}")
    else:
        audit(db, user, "update", "purchase_order", order, f"تعديل مسودة · الإجمالي {total}")
    db.commit()
    db.refresh(order)
    return order


@purchases.delete("/{order_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_purchase_order(order_id: int, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """حذف أمر شراء: المسودة/الملغاة تُحذف مباشرة · المستلم/الجزئي يُعكس استلامه (خصم مخزون + قيد عكسي) ثم يُحذف."""
    order = _locked_order_or_404(db, models.PurchaseOrder, order_id, "Purchase order")
    if order.status in ("received", "partial"):
        _receipt_reversal_guards(db, order)
        _reverse_po_receipt(db, order, user)
        audit(db, user, "delete", "purchase_order", order, f"حذف أمر مستلم مع عكس الاستلام · {order.total_amount}")
    else:
        audit(db, user, "delete", "purchase_order", order, f"PO-{order.id} · {order.party_name} · {order.total_amount}")
    db.delete(order)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ======================= Sales =======================
def apply_sale_stock(db: Session, order, allow_expired: bool = False) -> None:
    """Locks the products, verifies stock for the whole order and deducts it (all-or-nothing).
    Does not commit. On a shortage the session is rolled back and a 409 is raised."""
    # Aggregate per product so duplicate lines are validated together.
    needed: dict = {}
    for item in order.items:
        needed[item.product_id] = needed.get(item.product_id, 0) + item.quantity

    products = {pid: _locked_product(db, pid) for pid in sorted(needed)}
    shortages = [
        stock.shortage_message(db, p, order.warehouse_id, needed[pid])
        for pid, p in products.items()
        if stock.available(db, pid, order.warehouse_id) < needed[pid]
    ]
    if shortages:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Insufficient stock: " + "; ".join(shortages))

    # بوابة فحص الجودة (QC_GATE): تمنع صرف دفعات إنتاج بانتظار الفحص —
    # قبل أي خصم حتى يفشل الطلب كله ذريًا إن وُجدت دفعة معلقة
    for pid, qty in needed.items():
        company_id = getattr(db, "info", {}).get("company_id") or getattr(products[pid], "company_id", None)
        stock.assert_no_pending_qc_lots(db, company_id, products[pid], order.warehouse_id, qty)

    for pid, qty in needed.items():
        stock.move_stock(db, products[pid], order.warehouse_id, -qty, "sale", f"SO-{order.id}", user_id=order.created_by)
        stock.consume_lots(db, products[pid], order.warehouse_id, qty, block_expired=not allow_expired)  # FEFO + حجب المنتهية


@sales.post("", response_model=schemas.SalesOrderOut, status_code=status.HTTP_201_CREATED)
def create_sales_order(payload: schemas.SalesOrderCreate, request: Request, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    customer = _require(db, models.Customer, payload.customer_id, "Customer")
    _require(db, models.Warehouse, payload.warehouse_id, "Warehouse")
    # خريطة أسعار قائمة العميل (مرة واحدة للأمر كله)
    from ..pricing import list_price_map
    list_prices = list_price_map(db, getattr(customer, "price_list_id", None) or 0)
    # صلاحية تعديل سعر البيع: بدونها يُباع بسعر البيع المعتمد فقط، ومعها الزيادة فقط.
    perms = getattr(request.state, "permissions", None)
    price_edit_locked = perms is not None and "*" not in perms
    doc_type = getattr(payload, "document_type", "order") or "order"
    order = models.SalesOrder(
        status="quotation" if doc_type == "quotation" else "draft",
        customer_id=payload.customer_id, warehouse_id=payload.warehouse_id, notes=payload.notes, created_by=user.id,  # type: ignore
        rep_id=payload.rep_id if payload.rep_id and db.get(models.SalesRep, payload.rep_id) else None,
        lead_id=getattr(payload, "lead_id", None),
        required_date=getattr(payload, "required_date", None),  # أساس دلاء MRP الزمني
    )
    # تحويل وحدة الحزمة: الطلب بالكرتون يُحوَّل للقطع (الكمية المخزنة دائمًا بالقطعة)
    for it in payload.items:
        if getattr(it, "uom", "piece") == "pack":
            prod = db.get(models.Product, it.product_id)
            if prod is not None:
                it.quantity = float(Decimal(str(it.quantity)) * Decimal(str(prod.pack_qty or 1)))
    if payload.safe_id:
        safe = db.get(models.Safe, payload.safe_id)
        company_id = db.info["company_id"]
        if safe is not None and safe.company_id == company_id and safe.is_active:
            order.safe_id = safe.id  # type: ignore
    total = Decimal("0")
    for item in payload.items:
        product = _require(db, models.Product, item.product_id, "Product")
        # السعر المعتمد: قائمة العميل إن ورد الصنف فيها — وإلا سعر البيع العام
        base_price = list_prices.get(product.id) or product.sale_price
        if price_edit_locked and item.unit_price is not None and base_price is not None:
            if item.unit_price > base_price:
                if not user_has_permission(perms, "sales.order.price_increase"):
                    raise HTTPException(status.HTTP_403_FORBIDDEN, "لا تملك صلاحية تعديل سعر البيع (الزيادة فقط)")
            elif item.unit_price < base_price:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "تعديل سعر البيع مسموح بالزيادة فقط")
        price = item.unit_price if item.unit_price is not None else base_price
        order.items.append(
            models.SalesOrderItem(
                product_id=product.id, quantity=item.quantity, unit_price=price, unit_cost=product.cost_price  # type: ignore
            )
        )
        total += price * Decimal(str(item.quantity))
    # خصم على مستوى الأوردر (يُخصم قبل الضريبة) — يُوثق عموداً لشفافية ETA والتقارير
    discount_amount = Decimal("0")
    if getattr(payload, "discount_value", None):
        dv = Decimal(str(payload.discount_value))
        if payload.discount_mode == "percent":
            if dv < 0 or dv > 100:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "نسبة الخصم يجب أن تكون بين 0 و 100")
            discount_amount = (total * dv / Decimal("100")).quantize(Decimal("0.01"))
        else:
            discount_amount = dv.quantize(Decimal("0.01"))
        if discount_amount < 0 or discount_amount > total:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "الخصم لا يمكن أن يتجاوز الإجمالي")

    # ضريبة القيمة المضافة على البيع: total_amount = الصافي بعد الخصم + الضريبة
    subtotal = total.quantize(Decimal("0.01"))
    taxable = (subtotal - discount_amount).quantize(Decimal("0.01"))
    tax_rate = Decimal(str(payload.tax_rate or 0))
    tax_amount = (taxable * tax_rate / Decimal("100")).quantize(Decimal("0.01"))
    order.subtotal = taxable  # type: ignore
    order.discount_amount = discount_amount  # type: ignore
    order.tax_rate = tax_rate  # type: ignore
    order.tax_amount = tax_amount  # type: ignore
    order.total_amount = taxable + tax_amount  # type: ignore
    # عملة الفاتورة (اختياري): تُثبّت على المستند — الدفاتر تبقى بالجنيه
    from ..pricing import resolve_currency
    currency, rate = resolve_currency(db, getattr(payload, "currency_id", None))
    if currency is not None:
        order.currency_id = currency.id  # type: ignore
        order.exchange_rate = rate  # type: ignore
        order.foreign_total = (Decimal(str(order.total_amount)) / rate).quantize(Decimal("0.01"))  # type: ignore
    db.add(order)
    audit(db, user, 'create', 'sales_order', order, f"{len(order.items)} بند · {order.total_amount}")
    db.commit()
    db.refresh(order)
    order.reserved = False
    return order


@sales.get("", response_model=List[schemas.SalesOrderOut])
def list_sales_orders(
    response: Response,
    status_filter: Optional[str] = None,
    customer_id: Optional[int] = None,
    cashier: Optional[str] = None,
    rep_id: Optional[int] = None,
    search: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
):
    query = db.query(models.SalesOrder)
    if cashier:  # username of whoever created the order
        query = query.join(models.User, models.User.id == models.SalesOrder.created_by).filter(
            func.lower(models.User.username) == cashier.strip().lower()
        )
    if status_filter:
        query = query.filter(models.SalesOrder.status == status_filter)
    if customer_id is not None:
        query = query.filter(models.SalesOrder.customer_id == customer_id)
    if rep_id is not None:  # invoices handled by a sales rep
        query = query.filter(models.SalesOrder.rep_id == rep_id)
    if search:
        # محرك البحث: اسم/كود/هاتف العميل · ملاحظات الأمر · رقم الأمر (أرقام)
        like = f"%{search.strip()}%"
        conds: list = [
            models.Customer.name.ilike(like),
            models.Customer.phone.ilike(like),
            models.Customer.code.ilike(like),
            models.SalesOrder.notes.ilike(like),
        ]
        if search.strip().isdigit():
            conds.append(models.SalesOrder.id == int(search.strip()))
        query = query.join(models.SalesOrder.customer).filter(or_(*conds))
    rows = paginate(query, response, skip, limit, models.SalesOrder.id.desc())
    attach_settlement(db, "customer", rows)
    if rows:  # علم الحجز للمسودات (م3) — استعلام واحد لكل الصفحة
        reserved_ids = set(
            db.query(models.StockReservation.sales_order_id)
            .filter(models.StockReservation.sales_order_id.in_([o.id for o in rows]))
            .all()
        )
        reserved_ids = {r[0] for r in reserved_ids}
        for o in rows:
            o.reserved = o.id in reserved_ids
    return rows


@sales.get("/{order_id}", response_model=schemas.SalesOrderOut)
def get_sales_order(order_id: int, db: Session = Depends(get_db)):
    order = _order_or_404(db, models.SalesOrder, order_id, "Sales order")
    order.reserved = (
        db.query(models.StockReservation.id)
        .filter(models.StockReservation.sales_order_id == order.id)
        .first()
        is not None
    )
    attach_settlement(db, "customer", order)
    return order


@sales.post("/{order_id}/confirm", response_model=schemas.SalesOrderOut)
def confirm_sales_order(order_id: int, request: Request, db: Session = Depends(get_db), user: models.User = Depends(get_current_user), payload: Optional[schemas.ConfirmOptions] = None):
    """Confirm the sale: removes stock (all-or-nothing) and logs movements."""
    order = _locked_order_or_404(db, models.SalesOrder, order_id, "Sales order")
    _require_draft(order, "confirm")
    allow_expired = bool(payload and payload.allow_expired)
    if allow_expired:
        from ..deps import user_role
        if user_role(user) not in ("admin", "manager") and not user.is_platform_admin:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "البيع من لوطات منتهية يتطلب مديرًا")
    # الحد الائتماني: الدين الجديد كامل الفاتورة (المديونية تُسجّل هنا)
    from ..accounts import check_credit_limit
    check_credit_limit(db, order.customer_id, Decimal(str(order.total_amount)), perms=getattr(request.state, "permissions", None))
    apply_sale_stock(db, order, allow_expired=allow_expired)
    order.status = "confirmed"  # type: ignore
    # ربط أرقام الأصناف المتتبعة بالبيع (المعطاة تتحقق، والباقي اختيار آلي) ثم تحرير الحجوزات
    _bind_sale_serials(db, order, payload.serials if payload is not None else None)
    # الحجز يُستهلك بالمطابقة — المخزون خرج فعليًا فلا يظل محسوبًا على «متاح للبيع»
    _release_reservations(db, order.id)

    # Accounting: Debit Customer (gross), Credit Sales Revenue (net), Credit VAT output (tax)
    from ..accounting import VAT_OUTPUT_CODE, seed_default_coa, link_party_coa
    seed_default_coa(db, db.info["company_id"])
    customer = db.get(models.Customer, order.customer_id)
    if customer is not None:
        link_party_coa(db, customer, db.info["company_id"], is_customer=True)
    revenue_acc = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == db.info["company_id"], models.ChartAccount.code == "4101").first()
    if not revenue_acc or not customer or not customer.chart_account_id:
        db.rollback()
        raise HTTPException(409, "Sales accounting accounts could not be initialized")
    sale_items = [
        {"account_id": customer.chart_account_id, "debit": order.total_amount, "credit": 0},
        {"account_id": revenue_acc.id, "debit": 0, "credit": order.subtotal if order.subtotal is not None else order.total_amount},
    ]
    if (order.tax_amount or Decimal("0")) > 0:
        vat_acc = db.query(models.ChartAccount).filter(
            models.ChartAccount.company_id == db.info["company_id"], models.ChartAccount.code == VAT_OUTPUT_CODE
        ).first()
        if vat_acc is None or vat_acc.is_group:
            db.rollback()
            raise HTTPException(409, "حساب ضريبة القيمة المضافة (2130) غير موجود — حدّث شجرة الحسابات")
        sale_items.append({"account_id": vat_acc.id, "debit": 0, "credit": order.tax_amount})
    AccountingEngine.create_entry(
        db=db,
        company_id=db.info["company_id"],
        user_id=user.id,
        description=f"Sales Confirmation SO-{order.id}",
        items=sale_items,
        reference=f"SO-{order.id}"
    )

    # Accounting: Debit COGS, Credit Inventory — relieve stock value at the cost frozen on the order lines.
    cogs_total = sum(((it.unit_cost or Decimal("0")) * it.quantity for it in order.items), Decimal("0"))
    if cogs_total > 0:
        inventory_acc = db.query(models.ChartAccount).filter(
            models.ChartAccount.company_id == db.info["company_id"], models.ChartAccount.code == "1101"
        ).first()
        cogs_acc = db.query(models.ChartAccount).filter(
            models.ChartAccount.company_id == db.info["company_id"], models.ChartAccount.code == "5100"
        ).first()
        if not inventory_acc or not cogs_acc:
            db.rollback()
            raise HTTPException(409, "COGS accounting accounts could not be initialized")
        AccountingEngine.create_entry(
            db=db,
            company_id=db.info["company_id"],
            user_id=user.id,
            description=f"COGS SO-{order.id}",
            items=[
                {"account_id": cogs_acc.id, "debit": cogs_total, "credit": 0},
                {"account_id": inventory_acc.id, "debit": 0, "credit": cogs_total},
            ],
            reference=f"SO-{order.id}"
        )

    audit(db, user, 'confirm', 'sales_order', order, f"إجمالي {order.total_amount}")
    db.commit()
    db.refresh(order)
    # تنبيه تطبيق المندوب: فاتورته اتأكدت (صندوق + Push إن ضُبط FCM)
    if order.rep_id:
        from ..push import notify_rep
        try:
            notify_rep(db, order.rep_id, kind="order_confirmed",
                       title=f"تم تأكيد فاتورتك SO-{order.id}",
                       body=f"الإجمالي {order.total_amount} ج.م — العميل {order.party_name or ''}",
                       ref_id=order.id)
        except Exception:
            pass  # الإشعار لا يعطل التأكيد أبدًا
    return order


@sales.post("/{order_id}/convert", response_model=schemas.SalesOrderOut)
def convert_quotation_to_order(order_id: int, request: Request, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """تحويل عرض سعر إلى أوردر فعلي: status quotation → draft — ثم يُؤكد كأي أوردر."""
    order = _order_or_404(db, models.SalesOrder, order_id, "Sales order")
    if order.status != "quotation":  # type: ignore[union-attr]
        raise HTTPException(status.HTTP_409_CONFLICT, f"Only quotations can be converted (current: {order.status})")
    order.status = "draft"  # type: ignore[assignment]
    audit(db, user, "convert", "sales_order", order, f"تحويل عرض السعر SO-{order.id} إلى أوردر")
    db.commit()
    db.refresh(order)
    return order


class DeliveryLineIn(BaseModel):
    product_id: int
    quantity: float = Field(gt=0)


class DeliveryIn(BaseModel):
    items: List[DeliveryLineIn] = Field(min_length=1)
    notes: Optional[str] = None


@sales.post("/{order_id}/deliveries", response_model=schemas.SalesOrderOut, status_code=status.HTTP_201_CREATED)
def create_delivery(
    order_id: int,
    payload: DeliveryIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """تسليم جزئي: يخصم الكمية المسلَّمة من المخزن (بأقفال ومنع النقص) ويزيد delivered_quantity.

    المحاسبة بقيت كاملة عند التأكيد (الإيراد والـ COGS) — التسليم لوجستي فقط.
    عند اكتمال كل البنود تُعلَّم الفاتورة «مُسلَّمة كاملة» في الملاحظات."""
    order = _locked_order_or_404(db, models.SalesOrder, order_id, "Sales order")
    if order.status != "confirmed":  # type: ignore
        raise HTTPException(status.HTTP_409_CONFLICT, "التسليم يتطلب فاتورة مؤكدة")
    items_by_pid: dict = {}
    for it in order.items:
        items_by_pid[it.product_id] = it
    wanted: dict = {}
    for ln in payload.items:
        wanted[ln.product_id] = wanted.get(ln.product_id, 0) + Decimal(str(ln.quantity))
    for pid, qty in wanted.items():
        item = items_by_pid.get(pid)
        if item is None:
            raise HTTPException(422, f"الصنف {pid} ليس في الفاتورة")
        remaining = Decimal(str(item.quantity)) - Decimal(str(item.delivered_quantity or 0))
        if qty > remaining:
            raise HTTPException(409, f"الصنف {pid}: المتبقي للتسليم {remaining} فقط")
    # حركة المخزون all-or-nothing (أقفال + منع النقص) ثم خصم لوطات FEFO
    for pid, qty in wanted.items():
        product = _locked_product(db, pid)
        if stock.available(db, pid, order.warehouse_id) < qty:
            db.rollback()
            raise HTTPException(status.HTTP_409_CONFLICT, "Insufficient stock: " + stock.shortage_message(db, product, order.warehouse_id, qty))
        stock.move_stock(db, product, order.warehouse_id, -qty, "delivery", f"DLV-SO-{order.id}")
        stock.consume_lots(db, product, order.warehouse_id, qty, block_expired=True)
    delivered_note_lines = []
    for it in order.items:
        if it.product_id in wanted:
            it.delivered_quantity = Decimal(str(it.delivered_quantity or 0)) + wanted[it.product_id]  # type: ignore
        delivered_note_lines.append(f"{it.product_id}:{it.delivered_quantity or 0}/{it.quantity}")
    fully = all(
        Decimal(str(it.delivered_quantity or 0)) >= Decimal(str(it.quantity))
        for it in order.items
    )
    if fully and "مُسلَّمة كاملة" not in (order.notes or ""):
        order.notes = ((order.notes or "") + " · مُسلَّمة كاملة").strip(" ·")  # type: ignore
    audit(db, user, "deliver", "sales_order", order,
          "تسليم جزئي: " + "، ".join(f"{p}×{q}" for p, q in wanted.items()) + (" — اكتمل" if fully else ""))
    db.commit()
    db.refresh(order)
    return order


@sales.get("/{order_id}/deliveries")
def list_deliveries(
    order_id: int,
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    """سجل حركات تسليم هذه الفاتورة (من سجل حركة المخزون بمرجع DLV-SO-{id})."""
    moves = (
        db.query(models.StockMovement, models.Product.sku, models.Product.name, models.Warehouse.name)
        .join(models.Product, models.Product.id == models.StockMovement.product_id)
        .outerjoin(models.Warehouse, models.Warehouse.id == models.StockMovement.warehouse_id)
        .filter(
            models.StockMovement.company_id == db.info["company_id"],
            models.StockMovement.reference == f"DLV-SO-{order_id}",
        )
        .order_by(models.StockMovement.id.desc())
        .all()
    )
    return [
        {
            "id": m.id,
            "created_at": m.created_at.isoformat() if m.created_at else None,
            "product_id": m.product_id, "sku": sku, "product_name": name,
            "warehouse_name": wname, "change": float(m.change),
        }
        for m, sku, name, wname in moves
    ]


@sales.post("/{order_id}/cancel", response_model=schemas.SalesOrderOut)
def cancel_sales_order(order_id: int, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    order = _locked_order_or_404(db, models.SalesOrder, order_id, "Sales order")
    _require_draft(order, "cancel")
    order.status = "cancelled"  # type: ignore
    db.query(models.StockReservation).filter(models.StockReservation.sales_order_id == order.id).delete(synchronize_session=False)
    audit(db, user, 'cancel', 'sales_order', order, None)
    db.commit()
    db.refresh(order)
    return order


@sales.post("/{order_id}/reverse", response_model=schemas.SalesOrderOut)
def reverse_sales_order(order_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    """إلغاء فاتورة بيع مؤكدة: مرتجع كامل آلي يعكس المخزون وتكلفته وقيود الإيراد والضريبة،
    وتُبقى الفاتورة موثقة بحالة «ملغاة» — حذف الفاتورة من نقطة البيع (طلب 2026-11-22).
    المبلغ المدفوع لا يُرد نقديًا تلقائيًا: يظل رصيدًا دائنًا على حساب العميل (يُرد من شاشة السداد).
    للمدراء فقط؛ الاستدعاء يمرر بنود الأمر كاملة للمرتجع القائم فلا يكرر منطق العكس."""
    from ..routers.returns import _create
    order = _locked_order_or_404(db, models.SalesOrder, order_id, "Sales order")
    _assert_eta_editable(db, order_id)
    items = [
        schemas.ReturnItemIn(
            order_item_id=it.id,
            quantity=float(it.quantity) - float(it.returned_quantity or 0),
        )
        for it in order.items
        if float(it.quantity) - float(it.returned_quantity or 0) > 0
    ]
    if not items:
        raise HTTPException(status.HTTP_409_CONFLICT, "كل بنود الفاتورة مرتجعة بالفعل — لا شيء للحذف")
    payload = schemas.ReturnCreate(
        order_id=order.id,
        items=items,
        method="cash",
        notes="حذف الفاتورة من نقطة البيع — مرتجع كامل آلي (رصيد دائن للعميل)",
    )
    _create("sales", payload, db, user)
    _release_sale_serials(db, order)
    order.status = "cancelled"  # type: ignore
    audit(db, user, "reverse", "sales_order", order, "مرتجع كامل آلي — حذف من نقطة البيع")
    db.commit()
    db.refresh(order)
    return order


def _assert_eta_editable(db: Session, order_id: int) -> None:
    """فاتورة أُرسلت للمنظومة الإلكترونية لا تُعدَّل ولا تُلغى محليًا — وإلا انفصلت نسختنا عن نسخة ETA."""
    submission = (
        db.query(models.EtaSubmission)
        .filter(
            models.EtaSubmission.company_id == db.info["company_id"],
            models.EtaSubmission.order_id == order_id,
            models.EtaSubmission.document_type == "I",
        )
        .first()
    )
    if submission is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"الفاتورة مُرسلة للمنظومة الإلكترونية (حالة {submission.status}) — لا يمكن تعديلها أو إلغاؤها محليًا؛ ألغِ الإرسال أولًا من ETA",
        )


def _void_legacy_automatic_edit_returns(db: Session, order, user: models.User) -> None:
    """Undo the return documents made by the retired edit flow.

    Older POS builds implemented an invoice edit as a full sales return followed
    by a new sale.  If that second step crashed, it left a return with this
    exact note behind.  It is neither a customer return nor a cash refund, and
    must be reversed before the invoice can be edited with the delta workflow.
    Real returns are deliberately never touched here.
    """
    legacy_returns = (
        db.query(models.SalesReturn)
        .filter(
            models.SalesReturn.order_id == order.id,
            models.SalesReturn.notes == "تعديل الفاتورة — مرتجع آلي",
            models.SalesReturn.refund_amount == 0,
        )
        .with_for_update()
        .all()
    )
    if not legacy_returns:
        return

    from ..accounting import VAT_OUTPUT_CODE, seed_default_coa, link_party_coa

    company_id = db.info["company_id"]
    customer = db.get(models.Customer, order.customer_id)
    seed_default_coa(db, company_id)
    if customer is not None:
        link_party_coa(db, customer, company_id, is_customer=True)
    revenue_acc = db.query(models.ChartAccount).filter(
        models.ChartAccount.company_id == company_id, models.ChartAccount.code == "4101"
    ).first()
    inventory_acc = db.query(models.ChartAccount).filter(
        models.ChartAccount.company_id == company_id, models.ChartAccount.code == "1101"
    ).first()
    cogs_acc = db.query(models.ChartAccount).filter(
        models.ChartAccount.company_id == company_id, models.ChartAccount.code == "5100"
    ).first()
    vat_acc = db.query(models.ChartAccount).filter(
        models.ChartAccount.company_id == company_id, models.ChartAccount.code == VAT_OUTPUT_CODE
    ).first()
    if customer is None or not customer.chart_account_id or not revenue_acc or not inventory_acc or not cogs_acc:
        raise HTTPException(409, "تعذّر عكس المرتجع الآلي القديم: الحسابات المحاسبية غير مكتملة")

    for ret in legacy_returns:
        per_product: dict[int, Decimal] = {}
        cogs_total = Decimal("0")
        for line in ret.items:
            qty = stock.q3(line.quantity)
            per_product[line.product_id] = per_product.get(line.product_id, Decimal("0")) + qty
            original_line = db.get(models.SalesOrderItem, line.order_item_id) if line.order_item_id else None
            cogs_total += qty * Decimal(str((original_line.unit_cost if original_line else 0) or 0))

        # The automatic return had put these goods back.  Its void consumes the
        # same quantities again, atomically, before removing the false document.
        for product_id, qty in per_product.items():
            product = _locked_product(db, product_id)
            if stock.available(db, product_id, ret.warehouse_id) < qty:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    "لا يمكن إصلاح المرتجع الآلي لأن مخزونه صُرف لاحقًا: "
                    + stock.shortage_message(db, product, ret.warehouse_id, qty),
                )
        for product_id, qty in per_product.items():
            product = _locked_product(db, product_id)
            stock.move_stock(db, product, ret.warehouse_id, -qty, "sales_return_void", f"SR-{ret.id}", user_id=user.id)
            stock.consume_lots(db, product, ret.warehouse_id, qty, block_expired=True)

        net = Decimal(str(ret.total_amount or 0)) - Decimal(str(ret.discount_share or 0))
        tax = Decimal(str(ret.tax_amount or 0))
        entry_items = [
            {"account_id": customer.chart_account_id, "debit": net + tax, "credit": 0},
            {"account_id": revenue_acc.id, "debit": 0, "credit": net},
        ]
        if tax > 0:
            if vat_acc is None or vat_acc.is_group:
                raise HTTPException(409, "تعذّر عكس المرتجع الآلي القديم: حساب ضريبة المخرجات غير موجود")
            entry_items.insert(1, {"account_id": vat_acc.id, "debit": 0, "credit": tax})
        AccountingEngine.create_entry(
            db=db, company_id=company_id, user_id=user.id,
            description=f"Sales Return Void SR-{ret.id}", items=entry_items, reference=f"SR-{ret.id}",
            date=ret.created_at.date() if ret.created_at else None,
        )
        if cogs_total > 0:
            AccountingEngine.create_entry(
                db=db, company_id=company_id, user_id=user.id,
                description=f"COGS Re-applied SR-{ret.id}",
                items=[
                    {"account_id": cogs_acc.id, "debit": cogs_total, "credit": 0},
                    {"account_id": inventory_acc.id, "debit": 0, "credit": cogs_total},
                ],
                reference=f"SR-{ret.id}", date=ret.created_at.date() if ret.created_at else None,
            )
        audit(db, user, "void", "sales_return", ret, "إلغاء مرتجع آلي تركته نسخة تعديل قديمة")
        db.delete(ret)


@sales.post("/{order_id}/update", response_model=schemas.SalesOrderOut)
def update_sales_order(order_id: int, payload: schemas.SalesOrderCreate, request: Request, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    """تعديل فاتورة بيع مؤكدة مع الاحتفاظ بنفس رقمها (طلب 2026-11-22).

    التعديل يُطبَّق **كفروق فقط (delta)** بدل عكس الفاتورة بالكامل: المخزون يتحرك بفرق الكميات،
    والقيود تُسجَّل بفرق الإيراد والضريبة والتكلفة، ورصيد العميل يتحرك بفرق الإجمالي فقط.
    بذلك تبقى الفاتورة ورقمها وبنودها في مكانها، ويظل رصيد العميل وكشف حسابه مطابقًا
    لدفتر الأستاذ (لا مرتجعات آلية ولا أرصدة دائنة وهمية).

    القيود: فاتورة مؤكدة فقط · بلا مرتجعات أو تسليمات سابقة · للمدراء فقط.
    """
    company_id = db.info["company_id"]
    order = _locked_order_or_404(db, models.SalesOrder, order_id, "Sales order")
    _assert_eta_editable(db, order_id)
    _void_legacy_automatic_edit_returns(db, order, user)
    # تاريخ الفاتورة هو تاريخها المحاسبي في الكشف والتقارير (updated_at) — لا ينقله التعديل لليوم
    invoice_date = order.updated_at
    if order.status != "confirmed":  # type: ignore
        raise HTTPException(status.HTTP_409_CONFLICT, "تعديل الفاتورة يتطلب فاتورة مؤكدة")
    if db.query(models.SalesReturn.id).filter(models.SalesReturn.order_id == order.id).first() is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "الفاتورة عليها مرتجعات — لا يمكن تعديلها؛ أنشئ فاتورة جديدة")
    old_rows = (
        db.query(models.SalesOrderItem)
        .filter(models.SalesOrderItem.order_id == order.id)
        .order_by(models.SalesOrderItem.id)
        .all()
    )
    if any((row.returned_quantity or 0) > 0 for row in old_rows):
        raise HTTPException(status.HTTP_409_CONFLICT, "الفاتورة عليها مرتجعات — لا يمكن تعديلها؛ أنشئ فاتورة جديدة")
    if any(Decimal(str(row.delivered_quantity or 0)) > 0 for row in old_rows):
        raise HTTPException(status.HTTP_409_CONFLICT, "الفاتورة عليها تسليمات — لا يمكن تعديلها")

    customer = _require(db, models.Customer, payload.customer_id, "Customer")
    warehouse = _require(db, models.Warehouse, payload.warehouse_id, "Warehouse")
    if getattr(customer, "company_id", None) != company_id or getattr(warehouse, "company_id", None) != company_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Customer or warehouse not found")

    old_customer = db.get(models.Customer, order.customer_id)
    old_customer_id = order.customer_id
    old_warehouse_id = order.warehouse_id
    old_subtotal = (
        Decimal(str(order.subtotal))
        if order.subtotal is not None
        else Decimal(str(order.total_amount)) - Decimal(str(order.tax_amount or 0))
    )
    old_tax = Decimal(str(order.tax_amount or 0))
    old_total = Decimal(str(order.total_amount))
    old_qty: dict = {}
    old_cost: dict = {}
    old_cogs = Decimal("0")
    for row in old_rows:
        q = stock.q3(row.quantity)
        cost = Decimal(str(row.unit_cost or 0))
        old_qty[row.product_id] = old_qty.get(row.product_id, Decimal("0")) + q
        old_cost[row.product_id] = old_cost.get(row.product_id, Decimal("0")) + q * cost
        old_cogs += q * cost

    # 1) تجهيز البنود الجديدة (مع تحويل الحزمة للقطع) وحساب الإجماليات قبل أي حركة
    from ..pricing import list_price_map
    list_prices = list_price_map(db, getattr(customer, "price_list_id", None) or 0)
    new_lines: list = []
    new_qty: dict = {}
    for it in payload.items:
        if getattr(it, "uom", "piece") == "pack":
            prod = db.get(models.Product, it.product_id)
            if prod is not None:
                it.quantity = float(Decimal(str(it.quantity)) * Decimal(str(prod.pack_qty or 1)))
        product = _require(db, models.Product, it.product_id, "Product")
        if getattr(product, "company_id", None) != company_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Product {it.product_id} not found")
        qty = stock.q3(it.quantity)
        if qty <= 0:
            raise HTTPException(422, "الكمية يجب أن تكون أكبر من صفر")
        base_price = list_prices.get(product.id) or product.sale_price or 0
        price = Decimal(str(it.unit_price)) if it.unit_price is not None else Decimal(str(base_price))
        if price < 0:
            raise HTTPException(422, "السعر لا يمكن أن يكون سالبًا")
        new_lines.append((product, qty, price.quantize(Decimal("0.01"))))
        new_qty[product.id] = new_qty.get(product.id, Decimal("0")) + qty

    gross = sum((q * p for _, q, p in new_lines), Decimal("0")).quantize(Decimal("0.01"))
    discount = Decimal("0")
    if payload.discount_value is not None:
        dv = Decimal(str(payload.discount_value))
        if payload.discount_mode == "percent":
            if dv < 0 or dv > 100:
                raise HTTPException(422, "نسبة الخصم يجب أن تكون بين 0 و 100")
            discount = (gross * dv / Decimal("100")).quantize(Decimal("0.01"))
        else:
            discount = dv.quantize(Decimal("0.01"))
        if discount < 0 or discount > gross:
            raise HTTPException(422, "الخصم لا يمكن أن يتجاوز الإجمالي")
    taxable = (gross - discount).quantize(Decimal("0.01"))
    tax_rate = Decimal(str(payload.tax_rate or 0))
    tax = (taxable * tax_rate / Decimal("100")).quantize(Decimal("0.01"))
    total = (taxable + tax).quantize(Decimal("0.01"))

    # الحد الائتماني: يُفحص قبل تعديل إجمالي الفاتورة (الزيادة فقط تُضاف للمديونية)
    if customer.id != old_customer_id or total > old_total:
        from ..accounts import check_credit_limit
        additional = total if customer.id != old_customer_id else total - old_total
        check_credit_limit(db, customer.id, additional, perms=getattr(request.state, "permissions", None))

    # 2) فروق المخزون: نفس المخزن = فرق لكل صنف · تغيير المخزن = إرجاع القديم كله وصرف الجديد كله
    def _issue(product, wh_id: int, qty: Decimal) -> None:
        need = stock.q3(qty)
        if need <= 0:
            return
        if stock.available(db, product.id, wh_id) < need:
            db.rollback()
            raise HTTPException(status.HTTP_409_CONFLICT, "Insufficient stock: " + stock.shortage_message(db, product, wh_id, need))
        stock.assert_no_pending_qc_lots(db, company_id, product, wh_id, need)
        stock.move_stock(db, product, wh_id, -need, "sale", f"SO-{order.id}", user_id=user.id)
        stock.consume_lots(db, product, wh_id, need, block_expired=True)

    def _restore(product, wh_id: int, qty: Decimal) -> None:
        q = stock.q3(qty)
        if q > 0:
            stock.move_stock(db, product, wh_id, q, "sales_return", f"SO-{order.id}", user_id=user.id)

    # فحص كل النقص قبل أول حركة حتى تفشل المعاملة كاملة بلا آثار جزئية
    if warehouse.id == old_warehouse_id:
        for pid, new_q in new_qty.items():
            extra = new_q - old_qty.get(pid, Decimal("0"))
            if extra > 0:
                product = db.get(models.Product, pid)
                if stock.available(db, pid, warehouse.id) < extra:
                    db.rollback()
                    raise HTTPException(status.HTTP_409_CONFLICT, "Insufficient stock: " + stock.shortage_message(db, product, warehouse.id, extra))
                stock.assert_no_pending_qc_lots(db, company_id, product, warehouse.id, extra)
        for pid in sorted(set(old_qty) | set(new_qty)):
            product = db.get(models.Product, pid)
            delta = new_qty.get(pid, Decimal("0")) - old_qty.get(pid, Decimal("0"))
            if delta < 0:      # كمية أقل → إرجاع الفرق للمخزون
                _restore(product, warehouse.id, -delta)
            elif delta > 0:    # كمية أكبر → صرف الفرق من المخزون
                _issue(product, warehouse.id, delta)
    else:
        for pid, new_q in new_qty.items():
            product = db.get(models.Product, pid)
            if stock.available(db, pid, warehouse.id) < new_q:
                db.rollback()
                raise HTTPException(status.HTTP_409_CONFLICT, "Insufficient stock: " + stock.shortage_message(db, product, warehouse.id, new_q))
            stock.assert_no_pending_qc_lots(db, company_id, product, warehouse.id, new_q)
        for pid, q in old_qty.items():
            if q > 0:
                _restore(db.get(models.Product, pid), old_warehouse_id, q)
        for pid, q in new_qty.items():
            _issue(db.get(models.Product, pid), warehouse.id, q)

    # 3) تكلفة البنود: الكميات المحتفظ بها بتكلفتها المجمّدة، والزيادة بتكلفة الصنف الحالية
    blended_cost: dict = {}
    for pid, new_q in new_qty.items():
        product = db.get(models.Product, pid)
        current = Decimal(str(product.cost_price or 0))
        old_q = old_qty.get(pid, Decimal("0"))
        old_c = old_cost.get(pid, Decimal("0"))
        avg_old = (old_c / old_q) if old_q > 0 else current
        retained = min(old_q, new_q)
        blended_cost[pid] = ((retained * avg_old + (new_q - retained) * current) / new_q).quantize(Decimal("0.01"))

    # 4) تحرير أرقام الفاتورة القديمة ثم استبدال البنود في مكانها (نفس الصفوف = نفس المعرفات)
    _release_sale_serials(db, order, old_qty.keys())
    new_cogs = Decimal("0")
    for idx, (product, qty, price) in enumerate(new_lines):
        cost = blended_cost[product.id]
        new_cogs += qty * cost
        if idx < len(old_rows):
            row = old_rows[idx]
            row.product_id = product.id  # type: ignore
            row.quantity = qty  # type: ignore
            row.unit_price = price  # type: ignore
            row.unit_cost = cost  # type: ignore
            row.delivered_quantity = Decimal("0")  # type: ignore
        else:
            db.add(models.SalesOrderItem(  # type: ignore
                order_id=order.id, product_id=product.id, quantity=qty,
                unit_price=price, unit_cost=cost, delivered_quantity=Decimal("0"),
            ))
    for row in old_rows[len(new_lines):]:
        db.delete(row)

    # 5) تحديث بيانات الفاتورة وإجمالياتها (نفس الرقم)
    order.customer_id = customer.id  # type: ignore
    order.warehouse_id = warehouse.id  # type: ignore
    order.notes = payload.notes  # type: ignore
    order.rep_id = payload.rep_id if payload.rep_id and db.get(models.SalesRep, payload.rep_id) else None  # type: ignore
    if payload.lead_id is not None:
        order.lead_id = payload.lead_id  # type: ignore
    if payload.required_date is not None:
        order.required_date = payload.required_date  # type: ignore
    if payload.safe_id:
        safe = db.get(models.Safe, payload.safe_id)
        if safe is not None and safe.company_id == company_id and safe.is_active:
            order.safe_id = safe.id  # type: ignore
    order.subtotal = taxable  # type: ignore
    order.discount_amount = discount  # type: ignore
    order.tax_rate = tax_rate  # type: ignore
    order.tax_amount = tax  # type: ignore
    order.total_amount = total  # type: ignore
    if order.currency_id and order.exchange_rate:
        order.foreign_total = (total / Decimal(str(order.exchange_rate))).quantize(Decimal("0.01"))  # type: ignore

    db.flush()
    db.expire(order, ["items"])
    # الأرقام التسلسلية للكميات الجديدة (اختيار آلي من المتاح في مخزن الفاتورة)
    _bind_sale_serials(db, order)

    # 6) قيود الفروق: رصيد العميل + الإيراد + الضريبة (مجموعها = فرق الإجمالي)
    from ..accounting import VAT_OUTPUT_CODE, seed_default_coa, link_party_coa
    seed_default_coa(db, company_id)
    link_party_coa(db, customer, company_id, is_customer=True)
    if old_customer is not None and old_customer.id != customer.id:
        link_party_coa(db, old_customer, company_id, is_customer=True)
    revenue_acc = db.query(models.ChartAccount).filter(
        models.ChartAccount.company_id == company_id, models.ChartAccount.code == "4101"
    ).first()
    if not revenue_acc or not customer.chart_account_id or (old_customer is not None and old_customer.id != customer.id and not old_customer.chart_account_id):
        db.rollback()
        raise HTTPException(409, "Sales accounting accounts could not be initialized")
    revenue_delta = taxable - old_subtotal
    tax_delta = tax - old_tax
    ar_delta = total - old_total
    edit_items: list = []
    if old_customer is not None and old_customer.id != customer.id:
        # تغيير العميل: نقل الرصيد كاملًا من حساب العميل القديم إلى الجديد
        edit_items.append({"account_id": old_customer.chart_account_id, "debit": 0, "credit": old_total})
        edit_items.append({"account_id": customer.chart_account_id, "debit": total, "credit": 0})
    elif ar_delta > 0:
        edit_items.append({"account_id": customer.chart_account_id, "debit": ar_delta, "credit": 0})
    elif ar_delta < 0:
        edit_items.append({"account_id": customer.chart_account_id, "debit": 0, "credit": -ar_delta})
    if revenue_delta > 0:
        edit_items.append({"account_id": revenue_acc.id, "debit": 0, "credit": revenue_delta})
    elif revenue_delta < 0:
        edit_items.append({"account_id": revenue_acc.id, "debit": -revenue_delta, "credit": 0})
    if tax_delta != 0:
        vat_acc = db.query(models.ChartAccount).filter(
            models.ChartAccount.company_id == company_id, models.ChartAccount.code == VAT_OUTPUT_CODE
        ).first()
        if vat_acc is None or vat_acc.is_group:
            db.rollback()
            raise HTTPException(409, "حساب ضريبة القيمة المضافة (2130) غير موجود — حدّث شجرة الحسابات")
        if tax_delta > 0:
            edit_items.append({"account_id": vat_acc.id, "debit": 0, "credit": tax_delta})
        else:
            edit_items.append({"account_id": vat_acc.id, "debit": -tax_delta, "credit": 0})
    if edit_items:
        AccountingEngine.create_entry(
            db=db, company_id=company_id, user_id=user.id,
            description=f"Sales Invoice Edit SO-{order.id}", items=edit_items, reference=f"SO-{order.id}",
        )

    # 7) قيد فرق التكلفة: زيادة الكمية تُحمّل COGS، ونقصها يُرجع التكلفة للمخزون
    cogs_delta = (new_cogs - old_cogs).quantize(Decimal("0.01"))
    if cogs_delta != 0:
        inventory_acc = db.query(models.ChartAccount).filter(
            models.ChartAccount.company_id == company_id, models.ChartAccount.code == "1101"
        ).first()
        cogs_acc = db.query(models.ChartAccount).filter(
            models.ChartAccount.company_id == company_id, models.ChartAccount.code == "5100"
        ).first()
        if not inventory_acc or not cogs_acc:
            db.rollback()
            raise HTTPException(409, "COGS accounting accounts could not be initialized")
        if cogs_delta > 0:
            cogs_items = [
                {"account_id": cogs_acc.id, "debit": cogs_delta, "credit": 0},
                {"account_id": inventory_acc.id, "debit": 0, "credit": cogs_delta},
            ]
        else:
            cogs_items = [
                {"account_id": inventory_acc.id, "debit": -cogs_delta, "credit": 0},
                {"account_id": cogs_acc.id, "debit": 0, "credit": -cogs_delta},
            ]
        AccountingEngine.create_entry(
            db=db, company_id=company_id, user_id=user.id,
            description=f"COGS Edit SO-{order.id}", items=cogs_items, reference=f"SO-{order.id}",
        )

    # إبقاء تاريخ الفاتورة كما هو حتى لا تنتقل إلى فترة تقرير/كشف حساب جديدة بسبب التعديل
    order.updated_at = invoice_date  # type: ignore
    audit(
        db, user, "update", "sales_order", order,
        f"تعديل فاتورة بنفس الرقم: {old_total} → {total} · بنود {len(old_rows)} → {len(new_lines)}",
    )
    db.commit()
    db.refresh(order)
    # إرجاع الفاتورة بالمدفوع/المتبقي محسوبين على الإجمالي الجديد (كما في قائمة الفواتير)
    attach_settlement(db, "customer", order)
    return order


def _release_reservations(db: Session, order_id: int) -> None:
    """تحرير حجوزات أمر بيع (عند التأكيد — المخزون خرج فعلًا — أو الإلغاء)."""
    db.query(models.StockReservation).filter(models.StockReservation.sales_order_id == order_id).delete(synchronize_session=False)


@sales.post("/{order_id}/reserve", response_model=schemas.SalesOrderOut)
def reserve_sales_order(order_id: int, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """حجز مخزون مسودة أمر بيع: يُخصم من «متاح للبيع» حتى التأكيد أو التحرير.

    الحجز يحرس الكمية في مخزن الفاتورة: لا حجز أكبر من المتاح فعليًا
    (الرصيد − حجوزات غيره). التأكيد يستهلك الحجز، والإلغاء يحرره."""
    order = _locked_order_or_404(db, models.SalesOrder, order_id, "Sales order")
    _require_draft(order, "reserve")
    items: dict = {}
    for it in order.items:
        items[it.product_id] = items.get(it.product_id, 0) + it.quantity
    # المتاح للحجز = الرصيد − حجوزات الأوامر الأخرى على المخزن نفسه
    reserved_others: dict = {}
    res_rows = (
        db.query(models.StockReservation.product_id, func.coalesce(func.sum(models.StockReservation.quantity), 0))
        .filter(
            models.StockReservation.warehouse_id == order.warehouse_id,
            models.StockReservation.sales_order_id != order.id,
            models.StockReservation.product_id.in_(list(items)),
        )
        .group_by(models.StockReservation.product_id)
        .all()
    )
    for pid, q in res_rows:
        reserved_others[pid] = Decimal(str(q))
    products = {pid: _locked_product(db, pid) for pid in sorted(items)}
    shortages = []
    for pid, qty in items.items():
        available = stock.available(db, pid, order.warehouse_id) - reserved_others.get(pid, Decimal("0"))
        if available < qty:
            shortages.append(stock.shortage_message(db, products[pid], order.warehouse_id, qty))
    if shortages:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Insufficient stock to reserve: " + "; ".join(shortages))
    db.query(models.StockReservation).filter(models.StockReservation.sales_order_id == order.id).delete(synchronize_session=False)
    for pid, qty in items.items():
        db.add(models.StockReservation(  # type: ignore
            company_id=db.info["company_id"],
            product_id=pid, warehouse_id=order.warehouse_id,
            sales_order_id=order.id, quantity=qty, created_by=user.id,
        ))
    audit(db, user, "create", "stock_reservation", order, f"حجز مخزون {len(items)} صنف")
    db.commit()
    db.refresh(order)
    order.reserved = True
    return order


@sales.delete("/{order_id}/reserve", response_model=schemas.SalesOrderOut)
def release_sales_order_reservation(order_id: int, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """تحرير حجز مخزون أمر البيع (يدويًا قبل التأكيد/الإلغاء)."""
    order = _locked_order_or_404(db, models.SalesOrder, order_id, "Sales order")
    n = db.query(models.StockReservation).filter(models.StockReservation.sales_order_id == order.id).delete(synchronize_session=False)
    if n == 0:
        raise HTTPException(409, "لا حجوزات على هذا الأمر")
    audit(db, user, "cancel", "stock_reservation", order, "تحرير الحجز")
    db.commit()
    db.refresh(order)
    order.reserved = False
    return order


# ======================= Document export (PDF / Excel) =======================
def _document(kind: str, order) -> dict:
    """Plain-dict snapshot of an order for the PDF/Excel builders — الشكل الموحّد المطابق للشاشة."""
    if kind == "sales":
        party, number, price_label = order.customer, f"SO-{order.id}", "سعر الوحدة"
        party_label, price_attr = "العميل", "unit_price"
        screen_title, number_label = "المسودة", "رقم المسودة"
    else:
        party, number, price_label = order.supplier, f"PO-{order.id}", "تكلفة الوحدة"
        party_label, price_attr = "المورد", "unit_cost"
        screen_title, number_label = "الفاتورة", "رقم الفاتورة"
    items = []
    for it in order.items:
        # بنود الأرشيف المرتبطة بمرتجع تبقى بكمية صفر لحفظ المرجعية فقط، ولا تظهر بالمستند المطبوع.
        if kind == "sales" and Decimal(str(it.quantity or 0)) <= 0:
            continue
        price = getattr(it, price_attr)
        row = {
            "name": it.product.name,
            "sku": it.product.sku,
            "unit": it.product.unit,
            "quantity": it.quantity,
            "price": price,
            "total": price * it.quantity,
        }
        if kind == "purchase":
            row["received"] = it.received_quantity or 0
        items.append(row)
    # تفكيك الإجمالي كما يُخزَّن: الصافي = الإجمالي − الخصم + الضريبة
    gross = Decimal(str(order.total_amount)) + Decimal(str(order.discount_amount or 0)) - Decimal(str(order.tax_amount or 0))
    discount = Decimal(str(order.discount_amount or 0))
    tax = Decimal(str(order.tax_amount or 0))
    summary_blocks = [("إجمالي الأصناف", gross, False)]
    if discount > 0:
        summary_blocks.append(("الخصم", discount, False))
    if tax > 0:
        summary_blocks.append(("ضريبة القيمة المضافة", tax, False))
    summary_blocks.append(("صافي قيمة الفاتورة", order.total_amount, True))
    # حقول الشاشة بعمودين (الأيمن: الطرف والمخزن · الأيسر: الحالة والسداد)
    meta_right: list = [(party_label, party.name if party else None), ("اسم المخزن", order.warehouse.name if order.warehouse else None)]
    meta_left: list = [("الحالة", exports.STATUS_LABEL.get(order.status, order.status), exports.STATUS_PILL.get(order.status))]
    payment_status = getattr(order, "payment_status", None)
    if payment_status:
        meta_left.append(("السداد", exports.PAYMENT_LABEL.get(payment_status, payment_status), exports.PAYMENT_PILL.get(payment_status)))
    if kind == "sales":
        rep_name = getattr(order, "rep_name", None)
        if rep_name is not None:
            meta_right.append(("مندوب المبيعات", rep_name or "—"))
    payment_line = (
        f"المسدد: {exports.fmt_money(order.paid_amount)} {exports.CURRENCY} · المتبقي: {exports.fmt_money(order.balance_due)} {exports.CURRENCY}"
        if payment_status else None
    )
    if kind == "purchase":
        columns = [("المنتج", 205, "r"), ("الكمية", 58, "c"), ("المُستلم", 58, "c"), ("تكلفة الوحدة", 88, "c"), ("الإجمالي", 106, "c")]
        rows = [
            {
                "name": it["name"],
                "cells": [
                    f"{exports.fmt_int(it['quantity'])} {it['unit'] or ''}".strip(),
                    exports.fmt_int(it["received"]),
                    exports.fmt_money(it["price"]),
                    exports.fmt_money(it["total"]),
                ],
            }
            for it in items
        ]
    else:
        columns = [("المنتج", 235, "r"), ("الكمية", 70, "c"), ("سعر الوحدة", 100, "c"), ("الإجمالي", 110, "c")]
        rows = [
            {
                "name": it["name"],
                "cells": [
                    f"{exports.fmt_int(it['quantity'])} {it['unit'] or ''}".strip(),
                    exports.fmt_money(it["price"]),
                    exports.fmt_money(it["total"]),
                ],
            }
            for it in items
        ]
    return {
        "kind": kind,
        "number": number,
        "screen_title": screen_title,
        "title_number": f"#{order.id}",
        "number_line_rtl": f"{number_label}:",
        "number_line_ltr": f"#{order.id}",
        "date": order.created_at,
        "status": order.status,
        "party_label": party_label,
        "party": {"name": party.name if party else None, "phone": party.phone if party else None, "email": party.email if party else None, "address": party.address if party else None},
        "warehouse": order.warehouse.name if order.warehouse else None,
        "price_label": price_label,
        "meta_right": meta_right,
        "meta_left": meta_left,
        "columns": columns,
        "rows": rows,
        "summary_blocks": summary_blocks,
        "payment_line": payment_line,
        "items": items,
        "total": order.total_amount,
        "notes": order.notes,
    }


def _download(content: bytes, media_type: str, filename: str) -> Response:
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )


def _export(kind: str, fmt: str, order, stem: str, db: Optional[Session] = None, user: Optional[models.User] = None) -> Response:
    if db is not None:
        # السداد على المطبوع (كما في الشاشة): تُحسب الدفعات المرتبطة بالأمر
        attach_settlement(db, "customer" if kind == "sales" else "supplier", order)
    doc = _document(kind, order)
    if fmt == "pdf":
        # نموذج المستند: حل النموذج الفعال لهذا المستخدم لهذا النوع (تفضيل ← افتراضي الشركة)
        doc["template"] = doctemplates.resolve_template(db, db.info.get("company_id") if db is not None else None, user, "purchase_invoice" if kind == "purchase" else "sales_invoice")
        return _download(exports.build_document_pdf(doc), exports.PDF_MIME, f"{stem}-{doc['number']}.pdf")
    return _download(exports.build_document_xlsx(doc), exports.XLSX_MIME, f"{stem}-{doc['number']}.xlsx")


@purchases.get("/{order_id}/pdf")
def purchase_order_pdf(order_id: int, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    return _export("purchase", "pdf", _order_or_404(db, models.PurchaseOrder, order_id, "Purchase order"), "purchase-order", db=db, user=user)


@purchases.get("/{order_id}/xlsx")
def purchase_order_xlsx(order_id: int, db: Session = Depends(get_db)):
    return _export("purchase", "xlsx", _order_or_404(db, models.PurchaseOrder, order_id, "Purchase order"), "purchase-order")


@sales.get("/{order_id}/pdf")
def sales_order_invoice_pdf(order_id: int, copies: int = 1, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    order = _order_or_404(db, models.SalesOrder, order_id, "Sales order")
    attach_settlement(db, "customer", order)  # السداد على المطبوع كما في الشاشة
    doc = _document("sales", order)
    doc["template"] = doctemplates.resolve_template(db, db.info.get("company_id"), user, "sales_invoice")
    # حقول المنظومة على المطبوع (متطلب ETA): UUID + Long ID + QR
    valid_sub = (
        db.query(models.EtaSubmission)
        .filter(
            models.EtaSubmission.company_id == db.info["company_id"],
            models.EtaSubmission.order_id == order.id,
            models.EtaSubmission.document_type == "I",
            models.EtaSubmission.status == "valid",
        )
        .order_by(models.EtaSubmission.id.desc())
        .first()
    )
    if valid_sub is not None:
        doc["eta_uuid"] = valid_sub.eta_uuid
        doc["eta_long_id"] = valid_sub.eta_long_id
    # العملة الأجنبية على المطبوع (إن وجدت)
    if order.currency_id is not None:
        doc["currency_code"] = order.currency_code
        doc["exchange_rate"] = order.exchange_rate
        doc["foreign_total"] = order.foreign_total
    content = exports.build_document_pdf(doc)
    # نسخ متعددة: تكرار صفحات الوثيقة في مهمة طباعة واحدة (طلب 2026-11-22 — 1 إلى 10)
    copies = max(1, min(10, copies))
    if copies > 1:
        import io
        from pypdf import PdfReader, PdfWriter
        reader = PdfReader(io.BytesIO(content))
        writer = PdfWriter()
        for _ in range(copies):
            for page in reader.pages:
                writer.add_page(page)
        buf = io.BytesIO()
        writer.write(buf)
        content = buf.getvalue()
    return _download(content, exports.PDF_MIME, f"invoice-SO-{order.id}.pdf")


@sales.get("/{order_id}/quotation.pdf")
def sales_order_quotation_pdf(order_id: int, copies: int = 1, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    order = _order_or_404(db, models.SalesOrder, order_id, "Sales order")
    doc = _document("sales", order)
    doc["template"] = doctemplates.resolve_template(db, db.info.get("company_id"), user, "sales_quotation")
    doc["kind"] = "quotation"
    doc["screen_title"] = "بيان أسعار"
    doc["title_number"] = f"#{order.id}"
    doc["number_line_rtl"] = "رقم المستند:"
    doc["number_line_ltr"] = f"SO-{order.id}"
    content = exports.build_document_pdf(doc)
    copies = max(1, min(10, copies))
    if copies > 1:
        import io
        from pypdf import PdfReader, PdfWriter
        reader = PdfReader(io.BytesIO(content))
        writer = PdfWriter()
        for _ in range(copies):
            for page in reader.pages:
                writer.add_page(page)
        buf = io.BytesIO()
        writer.write(buf)
        content = buf.getvalue()
    return _download(content, exports.PDF_MIME, f"quotation-SO-{order.id}.pdf")


@sales.get("/{order_id}/receipt")
def sales_order_receipt(order_id: int, db: Session = Depends(get_db)):
    """80 mm thermal-printer receipt for a sale."""
    order = _order_or_404(db, models.SalesOrder, order_id, "Sales order")
    attach_settlement(db, "customer", order)
    doc = _document("sales", order)
    doc["paid"], doc["remaining"] = order.paid_amount, order.balance_due
    doc["cashier"] = order.created_by_name
    return _download(exports.build_receipt_pdf(doc), exports.PDF_MIME, f"receipt-{doc['number']}.pdf")


@sales.get("/{order_id}/xlsx")
def sales_order_invoice_xlsx(order_id: int, db: Session = Depends(get_db)):
    return _export("sales", "xlsx", _order_or_404(db, models.SalesOrder, order_id, "Sales order"), "invoice")


@sales.get("/{order_id}/eta-json")
def sales_order_eta_json(order_id: int, db: Session = Depends(get_db)):
    """تصدير الفاتورة بصيغة منظومة الضرائب المصرية (ETA e-invoice JSON, documentType=I).

    مسودة جاهزة للرفع على بيئة ETA التجريبية — الربط الحي يحتاج تسجيل الشركة
    (client_id/secret + تسجيل الأجهزة)، وهذه البنية تختصر الطريق إليه."""
    import json as _json
    from ..accounting import local_today

    order = _order_or_404(db, models.SalesOrder, order_id, "Sales order")
    if order.status != "confirmed":  # type: ignore
        raise HTTPException(status.HTTP_409_CONFLICT, "الفاتورة الإلكترونية تتطلب أمر بيع مؤكدًا")
    company = db.get(models.Company, db.info["company_id"])
    customer = db.get(models.Customer, order.customer_id)
    product_rows = {
        p.id: p for p in db.query(models.Product).filter(
            models.Product.id.in_([it.product_id for it in order.items])
        ).all()
    } if order.items else {}
    lines = []
    for i, it in enumerate(order.items, 1):
        unit_price = Decimal(str(it.unit_price or 0))
        qty = Decimal(str(it.quantity))
        product = product_rows.get(it.product_id)
        lines.append({
            "description": it.product_name or (product.name if product else f"صنف #{it.product_id}"),
            "itemType": "GS1",
            "unitType": "EA",
            "quantity": float(qty),
            "internalCode": (product.sku if product else None) or str(it.product_id),
            "salesTotal": float((unit_price * qty).quantize(Decimal("0.01"))),
            "total": float((unit_price * qty).quantize(Decimal("0.01"))),
            "valueDifference": 0,
            "unitValue": {"currencySold": "EGP", "amountEGP": float(unit_price)},
        })
    doc = {
        "documentType": "I",
        "documentTypeVersion": "1.0",
        "dateTimeIssued": datetime.now(exports.LOCAL_TZ).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "taxpayerActivityCode": "4690",
        "internalID": f"SO-{order.id}",
        "issuer": {
            "type": "B", "id": "", "name": company.name if company else "",
            "address": {
                "country": "EG", "governate": "", "regionCity": "", "street": "",
                "buildingNumber": "0", "postalCode": "", "floor": "", "room": "", "landmark": "",
            },
        },
        "receiver": {
            "type": "P", "id": "", "name": order.party_name or (customer.name if customer else ""),
            "address": {"country": "EG", "governate": "", "regionCity": "", "street": "", "buildingNumber": "0"},
        },
        "invoiceLines": lines,
        "totalDiscountAmount": 0,
        "totalSalesAmount": float(order.subtotal if order.subtotal is not None else order.total_amount),
        "netAmount": float(order.subtotal if order.subtotal is not None else order.total_amount),
        "taxTotals": [{"taxType": "T1", "amount": float(order.tax_amount or 0)}],
        "totalAmount": float(order.total_amount),
        "extraDiscountAmount": 0,
        "totalItemsDiscountAmount": 0,
    }
    return _download(_json.dumps(doc, ensure_ascii=False, indent=2).encode("utf-8"),
                     "application/json", f"eta-SO-{order.id}.json")
