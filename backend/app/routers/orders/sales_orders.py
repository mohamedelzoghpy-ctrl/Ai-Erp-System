"""Sales orders (stock out): create, confirm, deliveries, edit, reservations."""

from decimal import Decimal
from typing import List, Optional

from fastapi import Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ...accounts import attach_settlement
from ...audit import audit
from ...deps import get_current_user, require_manager
from ...pagination import paginate
from ...permissions import user_has_permission
from ... import models, schemas, stock
from ...database import get_db
from ...accounting import AccountingEngine

from ._base import (
    sales, _require, _order_or_404, _locked_order_or_404, _locked_product, _require_draft,
)
from .serials import _bind_sale_serials, _release_sale_serials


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
    from ...pricing import list_price_map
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
    from ...pricing import resolve_currency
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
        from ...deps import user_role
        if user_role(user) not in ("admin", "manager") and not user.is_platform_admin:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "البيع من لوطات منتهية يتطلب مديرًا")
    # الحد الائتماني: الدين الجديد كامل الفاتورة (المديونية تُسجّل هنا)
    from ...accounts import check_credit_limit
    check_credit_limit(db, order.customer_id, Decimal(str(order.total_amount)), perms=getattr(request.state, "permissions", None))
    apply_sale_stock(db, order, allow_expired=allow_expired)
    order.status = "confirmed"  # type: ignore
    # ربط أرقام الأصناف المتتبعة بالبيع (المعطاة تتحقق، والباقي اختيار آلي) ثم تحرير الحجوزات
    _bind_sale_serials(db, order, payload.serials if payload is not None else None)
    # الحجز يُستهلك بالمطابقة — المخزون خرج فعليًا فلا يظل محسوبًا على «متاح للبيع»
    _release_reservations(db, order.id)

    # Accounting: Debit Customer (gross), Credit Sales Revenue (net), Credit VAT output (tax)
    from ...accounting import VAT_OUTPUT_CODE, seed_default_coa, link_party_coa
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
        from ...push import notify_rep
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
    quantity: float = Field(ge=1)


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
    from ...routers.returns import _create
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

    from ...accounting import VAT_OUTPUT_CODE, seed_default_coa, link_party_coa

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
    from ...pricing import list_price_map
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
        if qty < 1:
            raise HTTPException(422, "الكمية يجب ألا تقل عن 1")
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
        from ...accounts import check_credit_limit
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
    from ...accounting import VAT_OUTPUT_CODE, seed_default_coa, link_party_coa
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
