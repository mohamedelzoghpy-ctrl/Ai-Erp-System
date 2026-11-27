"""Purchase orders (stock in): create, receive, update, cancel, delete."""

from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ...accounts import attach_settlement
from ...audit import audit
from ...deps import get_current_user
from ...pagination import paginate
from ...permissions import user_has_permission
from ... import exports, models, schemas, stock
from ...database import get_db
from ...accounting import AccountingEngine

from ._base import (
    purchases, _require, _order_or_404, _locked_order_or_404, _locked_product, _require_draft,
)
from .serials import _register_serials, _bind_sale_serials, _release_sale_serials  # noqa: F401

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
        from ...notifications import notify_managers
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
    from ..reports import _purchase_suggestion_rows  # مصدر الحقيقة نفسه (استيراد متأخر لتفادي الدورية)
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
    from ...pricing import resolve_currency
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

    from ...accounting import VAT_INPUT_CODE, link_party_coa, link_safe_coa, seed_default_coa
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
    from ...accounts import check_supplier_credit_limit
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
    from ...accounting import VAT_INPUT_CODE, seed_default_coa, link_party_coa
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
    from ...accounts import check_supplier_credit_limit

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
        from ...accounting import VAT_INPUT_CODE, seed_default_coa, link_party_coa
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
    from ...pricing import resolve_currency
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
        from ...accounting import VAT_INPUT_CODE, seed_default_coa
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
