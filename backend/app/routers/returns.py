"""Sales returns (customer sends goods back) and purchase returns (we send goods back to a supplier).

A return is tied to the original order lines and can never exceed what was sold/received
minus what was already returned, moves stock and changes the party's balance by (total - refund_amount).
Purchase returns can be edited (quantities/notes only) or deleted: the stock movement is undone
and the credit note is reversed with a reversing entry (books keep every entry).
A return with a cash refund (money already left the safe via a payment voucher) can no longer
be edited or deleted from the screen.
"""

import hashlib
import json
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import doctemplates, exports, models, schemas, stock
from ..accounting import seed_default_coa, link_party_coa
from ..audit import audit
from ..database import get_db
from ..deps import get_current_user
from ..pagination import paginate
from .orders import _locked_product

sales_returns = APIRouter(prefix="/sales-returns", tags=["returns"], dependencies=[Depends(get_current_user)])
purchase_returns = APIRouter(
    prefix="/purchase-returns", tags=["returns"], dependencies=[Depends(get_current_user)]
)

# kind -> the models and field names that differ between the two directions
CFG = {
    "sales": dict(
        ret=models.SalesReturn, ret_item=models.SalesReturnItem, order=models.SalesOrder, order_item=models.SalesOrderItem,
        party_col="customer_id", order_party="customer_id", done="confirmed", price="unit_price", prefix="SR", reason="sales_return", sign=1,
    ),
    "purchase": dict(
        ret=models.PurchaseReturn, ret_item=models.PurchaseReturnItem, order=models.PurchaseOrder, order_item=models.PurchaseOrderItem,
        party_col="supplier_id", order_party="supplier_id", done="received", price="unit_cost", prefix="PR", reason="purchase_return", sign=-1,
    ),
}


def _post_cogs_reversal(db: Session, company_id: int, user: models.User, ret, cogs_total: Decimal, prefix: str) -> None:
    """A sales return puts goods back in stock: relieve the COGS recorded at sale time
    (Debit Inventory 1101, Credit COGS 5100). Runs inside the caller's try/except, and
    stays silent when either ledger account is missing (same degrade rule as the
    credit-note entries)."""
    if cogs_total <= 0:
        return
    from ..accounting import AccountingEngine
    inventory_acc = db.query(models.ChartAccount).filter(
        models.ChartAccount.company_id == company_id, models.ChartAccount.code == "1101"
    ).first()
    cogs_acc = db.query(models.ChartAccount).filter(
        models.ChartAccount.company_id == company_id, models.ChartAccount.code == "5100"
    ).first()
    if inventory_acc and cogs_acc:
        AccountingEngine.create_entry(
            db=db, company_id=company_id, user_id=user.id,
            description=f"COGS Reversal {prefix}-{ret.id}",
            items=[
                {"account_id": inventory_acc.id, "debit": cogs_total, "credit": 0},
                {"account_id": cogs_acc.id, "debit": 0, "credit": cogs_total},
            ],
            reference=f"{prefix}-{ret.id}",
        )


def _post_refund_cash_entry(db: Session, company_id: int, user: models.User, ret, kind: str, prefix: str) -> None:
    """المرتجع المردود نقداً: النقد يخرج/يدخل الصندوق فعلياً — قيد إلزامي.

    مرتجع البيع: دائن العميل (الإجمالي) ثم مدين العميل × دائن الصندوق (1111) بقيمة المردود
    → صافي أثر العميل (الإجمالي − المردود) كما تحسبه دفترية الأطراف في accounts.py.
    مرتجع الشراء: العكس (مدين الصندوق × دائن المورد). بدون هذا القيد يبقى النقد
    خارج الدفاتر وكشف حساب الطرف يخالف القيود.
    """
    refund = Decimal(str(ret.refund_amount or 0))
    if refund <= 0:
        return
    party_id = ret.customer_id if kind == "sales" else ret.supplier_id
    if party_id is None:
        return  # مرتجع بلا طرف: لا يوجد رصيد طرفي ليُرحّل
    party = db.get(models.Customer if kind == "sales" else models.Supplier, party_id)  # type: ignore
    if party is None or not party.chart_account_id:
        return  # نفس قاعدة التدهور: مرتجع بلا طرف/حساب دفتري لا يُرحّل
    cash_acc = db.query(models.ChartAccount).filter(
        models.ChartAccount.company_id == company_id, models.ChartAccount.code == "1111"
    ).first()
    if cash_acc is None or cash_acc.is_group:
        # seed_default_coa يضمن وجوده — غيابه يعني شجرة محذوفة: نفشل بدل صمت محاسبي
        raise HTTPException(409, "حساب الصندوق (1111) غير موجود — حدّث شجرة الحسابات")
    from ..accounting import AccountingEngine
    if kind == "sales":
        items = [
            {"account_id": party.chart_account_id, "debit": refund, "credit": 0},
            {"account_id": cash_acc.id, "debit": 0, "credit": refund},
        ]
        desc = f"Sales Return Cash Refund {prefix}-{ret.id}"
    else:
        items = [
            {"account_id": cash_acc.id, "debit": refund, "credit": 0},
            {"account_id": party.chart_account_id, "debit": 0, "credit": refund},
        ]
        desc = f"Purchase Return Cash Refund {prefix}-{ret.id}"
    AccountingEngine.create_entry(
        db=db, company_id=company_id, user_id=user.id,
        description=desc, items=items,
        reference=f"{prefix}-{ret.id}",
    )


def _request_fingerprint(payload: schemas.ReturnCreate) -> str:
    canonical = json.dumps(payload.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _create_idempotent(kind: str, payload: schemas.ReturnCreate, db: Session, user: models.User, key: Optional[str]):
    model = CFG[kind]["ret"]
    company_id = db.info["company_id"]
    fingerprint = _request_fingerprint(payload) if key else None
    if key:
        existing = db.query(model).filter(
            model.company_id == company_id,
            model.idempotency_key == key,
        ).first()
        if existing is not None:
            if existing.request_fingerprint != fingerprint:
                raise HTTPException(409, "Idempotency-Key was already used with a different return request")
            return existing, True

    try:
        result = _create(kind, payload, db, user, idempotency_key=key, request_fingerprint=fingerprint)
    except HTTPException:
        # On order-bound returns, another identical request may have committed
        # while this request waited on the order-line lock. Its quantity is now
        # returned, so replay the committed document rather than reporting the
        # ordinary remaining-quantity conflict.
        db.rollback()
        if key:
            existing = db.query(model).filter(
                model.company_id == company_id,
                model.idempotency_key == key,
            ).first()
            if existing is not None:
                if existing.request_fingerprint != fingerprint:
                    raise HTTPException(409, "Idempotency-Key was already used with a different return request")
                return existing, True
        raise
    except IntegrityError:
        # The unique constraint is the final guard for concurrent retries; roll back
        # all stock/accounting effects before returning the first committed document.
        db.rollback()
        if not key:
            raise
        existing = db.query(model).filter(
            model.company_id == company_id,
            model.idempotency_key == key,
        ).first()
        if existing is None:
            raise
        if existing.request_fingerprint != fingerprint:
            raise HTTPException(409, "Idempotency-Key was already used with a different return request")
        return existing, True
    return result, False


def _create(
    kind: str,
    payload: schemas.ReturnCreate,
    db: Session,
    user: models.User,
    *,
    idempotency_key: Optional[str] = None,
    request_fingerprint: Optional[str] = None,
):
    if payload.order_id is None:
        return _create_standalone(
            kind, payload, db, user,
            idempotency_key=idempotency_key,
            request_fingerprint=request_fingerprint,
        )
    c = CFG[kind]
    order = db.get(c["order"], payload.order_id)
    if order is None:
        raise HTTPException(422, f"Order {payload.order_id} does not exist")
    if order.status != c["done"]:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Only a {c['done']} order can have returns (this one is {order.status})")

    # Lock the order lines so two simultaneous returns cannot both take the last returnable units.
    wanted: dict = {}
    for it in payload.items:
        wanted[it.order_item_id] = wanted.get(it.order_item_id, 0) + it.quantity
    lines = {
        l.id: l
        for l in db.query(c["order_item"]).filter(c["order_item"].id.in_(list(wanted))).with_for_update().all()
    }
    total = Decimal("0")
    cogs_total = Decimal("0")  # sales only: cost frozen on the returned order lines
    ret = c["ret"](
        order_id=order.id,
        warehouse_id=order.warehouse_id,
        method=payload.method,
        notes=payload.notes,
        created_by=user.id,
        idempotency_key=idempotency_key,
        request_fingerprint=request_fingerprint,
        **{c["party_col"]: getattr(order, c["order_party"])},
    )
    if kind == "sales":
        # The rep comes from the original invoice unless the client overrides it — only valid sales reps are stored.
        chosen_rep = payload.rep_id if payload.rep_id is not None else getattr(order, "rep_id", None)
        ret.rep_id = chosen_rep if chosen_rep and db.get(models.SalesRep, chosen_rep) else None
    for line_id, qty in wanted.items():
        line = lines.get(line_id)
        if line is None or line.order_id != order.id:
            raise HTTPException(422, f"Line {line_id} does not belong to order {order.id}")
        db.refresh(line)  # fresh returned quantity after taking the lock
        left = line.quantity - line.returned_quantity
        if qty > left:
            raise HTTPException(status.HTTP_409_CONFLICT, f"Line {line_id}: only {left} unit(s) can still be returned")
        price = getattr(line, c["price"])
        ret.items.append(c["ret_item"](order_item_id=line.id, product_id=line.product_id, quantity=qty, unit_price=price))
        total += price * Decimal(str(qty))
        if kind == "sales":
            cogs_total += (line.unit_cost or Decimal("0")) * Decimal(str(qty))
    if payload.refund_amount > total:
        raise HTTPException(422, "refund_amount cannot exceed the return total")
    ret.total_amount = total
    # الضريبة وحصة الخصم من المستند الأصلي بنسبة المرتجع — إصلاح تدقيق 2026-11-14:
    # الإشعار الدائن يعكس ضريبة 2130/1145 وحصة الطرف كما في فاتورة الأصل (لا مرتجع بلا ضريبة صامت)
    if kind == "sales":
        # أساس التوزيع = إجمالي بنود الأصل الخام (قبل الخصم) — order.subtotal صافٍ بعد الخصم
        order_gross = sum((Decimal(str(it.quantity)) * it.unit_price for it in order.items), Decimal("0"))
        order_discount = Decimal(str(order.discount_amount or 0))
        discount_share = (order_discount * total / order_gross) if order_gross > 0 and order_discount else Decimal("0")
        tax_rate = Decimal(str(order.tax_rate or 0))
        net_after = total - discount_share
        tax = (net_after * tax_rate / Decimal("100")).quantize(Decimal("0.01"))
    else:
        order_gross = sum((Decimal(str(it.quantity)) * it.unit_cost for it in order.items), Decimal("0"))
        order_discount = Decimal(str(order.discount_amount or 0))
        discount_share = (order_discount * total / order_gross) if order_gross > 0 and order_discount else Decimal("0")
        order_net = order_gross - order_discount
        tax_rate = (Decimal(str(order.tax_amount or 0)) / order_net * Decimal("100")).quantize(Decimal("0.01")) if order_net > 0 else Decimal("0")
        net_after = total - discount_share
        tax = (Decimal(str(order.tax_amount or 0)) * net_after / order_net).quantize(Decimal("0.01")) if order_net > 0 else Decimal("0")
    ret.discount_share = discount_share
    ret.tax_rate = tax_rate
    ret.tax_amount = tax
    ret.refund_amount = payload.refund_amount
    db.add(ret)
    db.flush()

    # Stock: a sales return puts goods back; a purchase return takes them out (never below zero).
    per_product: dict = {}
    for it in ret.items:
        per_product[it.product_id] = per_product.get(it.product_id, 0) + it.quantity
    for pid in sorted(per_product):
        product = _locked_product(db, pid)
        change = stock.q3(c["sign"] * per_product[pid])  # توحيد إلى Decimal (الكمية قد تأتي float من الـ API)
        if change < 0 and stock.available(db, pid, order.warehouse_id) + change < 0:
            db.rollback()
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Insufficient stock to return: " + stock.shortage_message(db, product, order.warehouse_id, -change),
            )
        stock.move_stock(db, product, order.warehouse_id, change, c["reason"], f"{c['prefix']}-{ret.id}")
        if change < 0:
            stock.consume_lots(db, product, order.warehouse_id, -change)  # FEFO على مرتجع الشراء
    # Auto-post a journal entry reversing the original transaction (credit note).
    company_id = db.info["company_id"]
    seed_default_coa(db, company_id)
    party = db.get(models.Customer if kind == "sales" else models.Supplier, getattr(order, c["order_party"]))
    if party is not None:
        link_party_coa(db, party, company_id, is_customer=(kind == "sales"))
    try:
        net_after = total - discount_share
        gross = net_after + tax
        if kind == "sales":
            revenue_acc = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == "4101").first()
            if party is not None and (not revenue_acc or not party.chart_account_id):
                # مرتجع بطرف معروف وحسابات غير جاهزة بعد الزرع/الربط = عطل يُفشل بصوت عالٍ — لا تخطي صامت
                db.rollback()
                raise HTTPException(409, "تعذّر تجهيز حسابات قيد مرتجع البيع (الإيراد/العميل) — أكمل ربط شجرة الحسابات ثم أعد المحاولة")
            if revenue_acc and party and party.chart_account_id:
                from ..accounting import AccountingEngine
                # عكس فاتورة البيع: مدين الإيراد (الصافي بعد حصة الخصم) + مدين ضريبة المخرجات 2130
                # / دائن العميل بالإجمالي — كما في قيد الأصل بالضبط
                items = [
                    {"account_id": revenue_acc.id, "debit": net_after, "credit": 0},
                    {"account_id": party.chart_account_id, "debit": 0, "credit": gross},
                ]
                if tax > 0:
                    vat_out_acc = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == "2130").first()
                    if vat_out_acc is None or vat_out_acc.is_group:
                        raise HTTPException(409, "حساب ضريبة المخرجات (2130) غير موجود — حدّث شجرة الحسابات")
                    items.insert(1, {"account_id": vat_out_acc.id, "debit": tax, "credit": 0})
                AccountingEngine.create_entry(
                    db=db, company_id=company_id, user_id=user.id,
                    description=f"Sales Return {c['prefix']}-{ret.id}",
                    items=items,
                    reference=f"{c['prefix']}-{ret.id}", date=ret.created_at.date() if hasattr(ret, "created_at") and ret.created_at else None,
                )
            # Goods are back in stock: relieve the COGS recorded on the original sale.
            _post_cogs_reversal(db, company_id, user, ret, cogs_total, c["prefix"])
        else:
            inventory_acc = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == "1101").first()
            if party is not None and (not inventory_acc or not party.chart_account_id):
                # نفس القاعدة: مورد معروف بحسابات غير جاهزة → فشل صاخب لا مرتجع بلا قيد
                db.rollback()
                raise HTTPException(409, "تعذّر تجهيز حسابات قيد مرتجع الشراء (المورد/المخزون) — أكمل ربط شجرة الحسابات ثم أعد المحاولة")
            if inventory_acc and party and party.chart_account_id:
                from ..accounting import AccountingEngine
                # عكس استلام الشراء: مدين المورد بالإجمالي / دائن المخزون (الصافي) + دائن مدخلات 1145
                items = [
                    {"account_id": party.chart_account_id, "debit": gross, "credit": 0},
                    {"account_id": inventory_acc.id, "debit": 0, "credit": net_after},
                ]
                if tax > 0:
                    vat_in_acc = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == "1145").first()
                    if vat_in_acc is None or vat_in_acc.is_group:
                        raise HTTPException(409, "حساب ضريبة المدخلات (1145) غير موجود — حدّث شجرة الحسابات")
                    items.insert(1, {"account_id": vat_in_acc.id, "debit": 0, "credit": tax})
                AccountingEngine.create_entry(
                    db=db, company_id=company_id, user_id=user.id,
                    description=f"Purchase Return {c['prefix']}-{ret.id}",
                    items=items,
                    reference=f"{c['prefix']}-{ret.id}", date=None,
                )
        # المردود النقدي: قيد صندوق إلزامي (بيع: صادر — شراء: وارد)
        _post_refund_cash_entry(db, company_id, user, ret, kind, c["prefix"])
    except Exception:
        # القيد إلزامي: فشل الترحيل (فترة مغلقة/حساب مفقود) يُفشل المرتجع كله —
        # لا مرتجع بلا قيد؛ المعاملة تُرجع ذريًا (لا commit بعد هذه النقطة)
        raise

    audit(db, user, "return", f"{kind}_return", ret, f"{c['prefix']}-{ret.id} · إجمالي {total} · مردود نقداً {ret.refund_amount} · أمر {order.id}")
    db.commit()
    db.refresh(ret)
    # تنبيه تطبيق المندوب: مرتجع على فاتورته (صندوق + Push إن ضُبط FCM)
    if kind == "sales" and ret.rep_id:
        from ..push import notify_rep
        try:
            notify_rep(db, ret.rep_id, kind="return_recorded",
                       title=f"مرتجع {c['prefix']}-{ret.id}",
                       body=f"إجمالي {total} ج.م — مردود نقداً {ret.refund_amount} — العميل {getattr(order, 'party_name', '') or ''}",
                       ref_id=ret.id)
        except Exception:
            pass  # الإشعار لا يعطل المرتجع أبدًا
    return ret


def _create_standalone(
    kind: str,
    payload: schemas.ReturnCreate,
    db: Session,
    user: models.User,
    *,
    idempotency_key: Optional[str] = None,
    request_fingerprint: Optional[str] = None,
):
    """A return not tied to any original order: pick products directly.

    Sales: stock goes up. Purchase: stock goes down (never below zero).
    The party (customer/supplier) is optional; when chosen the balance and the
    credit-note journal entry follow the same rules as order-bound returns.
    """
    c = CFG[kind]
    warehouse = db.get(models.Warehouse, payload.warehouse_id) if payload.warehouse_id else None
    if warehouse is None:
        raise HTTPException(422, "اختر المخزن للمرتجع")
    if kind == "sales":
        party = db.get(models.Customer, payload.customer_id) if payload.customer_id else None
        if payload.customer_id and party is None:
            raise HTTPException(422, f"Customer {payload.customer_id} does not exist")
    else:
        party = db.get(models.Supplier, payload.supplier_id) if payload.supplier_id else None
        if payload.supplier_id and party is None:
            raise HTTPException(422, f"Supplier {payload.supplier_id} does not exist")

    total = Decimal("0")
    cogs_total = Decimal("0")  # sales only: current cost price of the returned products
    ret = c["ret"](
        order_id=None,
        warehouse_id=warehouse.id,
        method=payload.method,
        notes=payload.notes,
        created_by=user.id,
        idempotency_key=idempotency_key,
        request_fingerprint=request_fingerprint,
        **({c["party_col"]: party.id} if party is not None else {c["party_col"]: None}),
    )
    if kind == "sales" and payload.rep_id and db.get(models.SalesRep, payload.rep_id):
        ret.rep_id = payload.rep_id
    for it in payload.items:
        if not it.product_id:
            raise HTTPException(422, "اختر منتجًا لكل سطر مرتجع")
        product = db.get(models.Product, it.product_id)
        if product is None:
            raise HTTPException(422, f"Product {it.product_id} does not exist")
        if it.unit_price is not None and it.unit_price < 0:
            raise HTTPException(422, "السعر لا يمكن أن يكون سالبًا")
        price = it.unit_price if it.unit_price is not None else getattr(product, c["price"])
        qty_dec = stock.q3(it.quantity)
        ret.items.append(c["ret_item"](order_item_id=None, product_id=product.id, quantity=it.quantity, unit_price=price))
        total += price * qty_dec
        if kind == "sales":
            cogs_total += (product.cost_price or Decimal("0")) * qty_dec
    if payload.refund_amount > total:
        raise HTTPException(422, "refund_amount cannot exceed the return total")
    ret.total_amount = total
    # ضريبة القيمة المضافة للمرتجع المستقل (اختيارية بنسبة): تصيب الإشعار الدائن لتوازن 2130
    tax_rate = Decimal(str(payload.tax_rate or 0))
    tax = (total * tax_rate / Decimal("100")).quantize(Decimal("0.01"))
    ret.tax_rate = tax_rate  # type: ignore
    ret.tax_amount = tax  # type: ignore
    ret.refund_amount = payload.refund_amount
    db.add(ret)
    db.flush()

    # Stock: a sales return puts goods back; a purchase return takes them out (never below zero).
    per_product: dict = {}
    for it in ret.items:
        per_product[it.product_id] = per_product.get(it.product_id, 0) + it.quantity
    for pid in sorted(per_product):
        product = _locked_product(db, pid)
        change = stock.q3(c["sign"] * per_product[pid])  # توحيد إلى Decimal (الكمية قد تأتي float من الـ API)
        if change < 0 and stock.available(db, pid, warehouse.id) + change < 0:
            db.rollback()
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Insufficient stock to return: " + stock.shortage_message(db, product, warehouse.id, -change),
            )
        stock.move_stock(db, product, warehouse.id, change, c["reason"], f"{c['prefix']}-{ret.id}")
        if change < 0:
            stock.consume_lots(db, product, warehouse.id, -change)  # FEFO على مرتجع الشراء

    # Credit note journal entry — same rules as order-bound returns.
    company_id = db.info["company_id"]
    seed_default_coa(db, company_id)
    if party is not None:
        link_party_coa(db, party, company_id, is_customer=(kind == "sales"))
    try:
        if kind == "sales":
            revenue_acc = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == "4101").first()
            if party is not None and (not revenue_acc or not party.chart_account_id):
                # مرتجع بطرف معروف وحسابات غير جاهزة بعد الزرع/الربط = عطل يُفشل بصوت عالٍ — لا تخطي صامت
                db.rollback()
                raise HTTPException(409, "تعذّر تجهيز حسابات قيد مرتجع البيع (الإيراد/العميل) — أكمل ربط شجرة الحسابات ثم أعد المحاولة")
            if revenue_acc and party and party.chart_account_id:
                from ..accounting import AccountingEngine
                vat_acc = db.query(models.ChartAccount).filter(
                    models.ChartAccount.company_id == company_id, models.ChartAccount.code == "2130"
                ).first() if tax > 0 else None
                if tax > 0 and (vat_acc is None or vat_acc.is_group):
                    db.rollback()
                    raise HTTPException(409, "حساب ضريبة المخرجات (2130) غير موجود — حدّث شجرة الحسابات")
                # الإشعار الدائن: مدين الإيراد (الصافي) + مدين ضريبة المخرجات (إن وجدت)
                # / دائن العميل بالإجمالي شامل الضريبة — لتوازن 2130 في المرتجع المستقل
                ret_items = [
                    {"account_id": revenue_acc.id, "debit": total, "credit": 0},
                    {"account_id": party.chart_account_id, "debit": 0, "credit": total + tax},
                ]
                if tax > 0:
                    ret_items.insert(1, {"account_id": vat_acc.id, "debit": tax, "credit": 0})
                AccountingEngine.create_entry(
                    db=db, company_id=company_id, user_id=user.id,
                    description=f"Sales Return {c['prefix']}-{ret.id}",
                    items=ret_items,
                    reference=f"{c['prefix']}-{ret.id}", date=ret.created_at.date() if hasattr(ret, "created_at") and ret.created_at else None,
                )
            # Goods are back in stock: relieve the COGS recorded on the original sale.
            _post_cogs_reversal(db, company_id, user, ret, cogs_total, c["prefix"])
        else:
            inventory_acc = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == "1101").first()
            if party is not None and (not inventory_acc or not party.chart_account_id):
                # نفس القاعدة: مورد معروف بحسابات غير جاهزة → فشل صاخب لا مرتجع بلا قيد
                db.rollback()
                raise HTTPException(409, "تعذّر تجهيز حسابات قيد مرتجع الشراء (المورد/المخزون) — أكمل ربط شجرة الحسابات ثم أعد المحاولة")
            if inventory_acc and party and party.chart_account_id:
                from ..accounting import AccountingEngine
                AccountingEngine.create_entry(
                    db=db, company_id=company_id, user_id=user.id,
                    description=f"Purchase Return {c['prefix']}-{ret.id}",
                    items=[
                        {"account_id": party.chart_account_id, "debit": total, "credit": 0},
                        {"account_id": inventory_acc.id, "debit": 0, "credit": total},
                    ],
                    reference=f"{c['prefix']}-{ret.id}", date=None,
                )
        # المردود النقدي: قيد صندوق إلزامي (بيع: صادر — شراء: وارد)
        _post_refund_cash_entry(db, company_id, user, ret, kind, c["prefix"])
    except Exception:
        # القيد إلزامي هنا أيضاً — نفس منطق المرتجع المرتبط بأمر
        raise

    party_txt = f" · {c['party_col'][:-3]} {party.id}" if party is not None else " · بدون طرف"
    audit(db, user, "return", f"{kind}_return", ret, f"{c['prefix']}-{ret.id} · إجمالي {total} · مردود نقداً {ret.refund_amount} · مرتجع مستقل{party_txt}")
    db.commit()
    db.refresh(ret)
    # تنبيه تطبيق المندوب: مرتجع مستقل منسوب له
    if kind == "sales" and ret.rep_id:
        from ..push import notify_rep
        try:
            notify_rep(db, ret.rep_id, kind="return_recorded",
                       title=f"مرتجع {c['prefix']}-{ret.id}",
                       body=f"إجمالي {total} ج.م — مردود نقداً {ret.refund_amount} · مرتجع مستقل",
                       ref_id=ret.id)
        except Exception:
            pass
    return ret


def _register(router: APIRouter, kind: str) -> None:
    c = CFG[kind]
    party_filter = c["party_col"]

    @router.post("", response_model=schemas.ReturnOut, status_code=status.HTTP_201_CREATED)
    def create(
        payload: schemas.ReturnCreate,
        response: Response,
        idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key", max_length=128),
        db: Session = Depends(get_db),
        user: models.User = Depends(get_current_user),
    ):
        key = idempotency_key.strip() if idempotency_key else None
        if key == "":
            raise HTTPException(422, "Idempotency-Key must not be blank")
        result, replayed = _create_idempotent(kind, payload, db, user, key)
        if replayed:
            response.status_code = status.HTTP_200_OK
        return result

    @router.get("", response_model=List[schemas.ReturnOut])
    def list_returns(
        response: Response,
        _: models.User = Depends(get_current_user),
        order_id: Optional[int] = None,
        party_id: Optional[int] = None,
        search: Optional[str] = None,
        skip: int = 0,
        limit: int = 50,
        db: Session = Depends(get_db),
    ):
        q = db.query(c["ret"])
        if order_id is not None:
            q = q.filter(c["ret"].order_id == order_id)
        if party_id is not None:
            q = q.filter(getattr(c["ret"], party_filter) == party_id)
        if search:
            # محرك البحث كصفحة الموردين: اسم الطرف · ملاحظات المرتجع · رقم المرتجع/الأمر (أرقام)
            from sqlalchemy import or_
            like = f"%{search.strip()}%"
            s = search.strip()
            party_model = models.Customer if kind == "sales" else models.Supplier
            rel = getattr(c["ret"], "customer" if kind == "sales" else "supplier")
            conds: list = [party_model.name.ilike(like), c["ret"].notes.ilike(like)]
            if s.isdigit():
                conds.append(c["ret"].id == int(s))
                conds.append(c["ret"].order_id == int(s))
            q = q.join(rel).filter(or_(*conds))
        return paginate(q, response, skip, limit, c["ret"].id.desc())

    @router.get("/{return_id}", response_model=schemas.ReturnOut)
    def get_return(return_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
        # Session.get يتجاوز فلتر العزل التلقائي — تصفية صريحة بالشركة (تدقيق 2026-11-14)
        company_id = db.info.get("company_id")
        r = (
            db.query(c["ret"]).filter(
                c["ret"].id == return_id,
                c["ret"].company_id == company_id,  # type: ignore[attr-defined]
            ).first()
            if company_id is not None
            else db.get(c["ret"], return_id)
        )
        if r is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Return {return_id} not found")
        return r


_register(sales_returns, "sales")
_register(purchase_returns, "purchase")


# ======================= تعديل/حذف مرتجع شراء =======================
# وفق دفاتر المشروع: القيود لا تُحذف — عكس المرتجع يُرحَّل بقيد عكسي بمرجع نفس المرتجع،
# والمخزون يُرجَع للرف (خصم المرتجع يُنقض). المردود النقدي خرج من الخزينة بسند صرف فلا يُعكس من الشاشة.

def _load_sales_return(db: Session, return_id: int) -> models.SalesReturn:
    company_id = db.info.get("company_id")
    q = db.query(models.SalesReturn).filter(models.SalesReturn.id == return_id)
    if company_id is not None:
        q = q.filter(models.SalesReturn.company_id == company_id)  # type: ignore[attr-defined]
    ret = q.with_for_update().first()
    if ret is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Return {return_id} not found")
    return ret


@sales_returns.put("/{return_id}", response_model=schemas.ReturnOut)
def update_sales_return(return_id: int, payload: schemas.SalesReturnUpdate, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """تعديل مرتجع بيع (الكميات والملاحظات فقط): فرق المخزن يُطبَّق بحركة واحدة لكل صنف
    (زيادة المرتجع = إدخال إضافي، نقصه = خروج إضافي بـFEFO بفحص أرصدة)، وقيد المرتجع
    يُعكس ثم يُعاد ترحيله بالقيم الجديدة مع تسوية الـ COGS بالفرق — ذريًا في معاملة واحدة.
    المردود النقدي مُسجَّل يمنع التعديل (طلب 2026-11-22)."""
    ret = _load_sales_return(db, return_id)
    if Decimal(str(ret.refund_amount or 0)) > 0:
        raise HTTPException(409, "للمرجع مردود نقدي مُسجَّل — لا يمكن تعديله من الشاشة؛ أنشئ مرتجعًا جديدًا بدلًا منه")
    old_items = {it.id: it for it in ret.items}
    for ln in payload.items:
        if ln.return_item_id not in old_items:
            raise HTTPException(422, f"Return line {ln.return_item_id} does not exist")
    new_qty = {it.id: Decimal(str(it.quantity)) for it in ret.items}
    for ln in payload.items:
        new_qty[ln.return_item_id] = Decimal(str(ln.quantity))

    # سقف المرتجع لكل بند أمر: المرتجعات الأخرى + الكمية الجديدة ≤ كمية بند الأمر
    from sqlalchemy import func
    order = db.get(models.SalesOrder, ret.order_id) if ret.order_id else None
    costs = {x.id: (x.unit_cost or Decimal("0")) for x in order.items} if order is not None else {}
    for item_id, qty in new_qty.items():
        it = old_items[item_id]
        if it.order_item_id:
            line = db.get(models.SalesOrderItem, it.order_item_id)
            if line is not None:
                others = db.query(func.coalesce(func.sum(models.SalesReturnItem.quantity), 0)).join(
                    models.SalesReturn, models.SalesReturnItem.return_id == models.SalesReturn.id
                ).filter(
                    models.SalesReturnItem.order_item_id == it.order_item_id,
                    models.SalesReturn.id != ret.id,
                ).scalar()
                left = Decimal(str(line.quantity)) - Decimal(str(others or 0))
                if qty > left:
                    product = db.get(models.Product, it.product_id)
                    name = product.name if product else f"#{it.product_id}"
                    raise HTTPException(409, f"الصنف «{name}»: يمكن إرجاع {stock.q3(left)} فقط إضافيًا لهذا البند")

    # فرق المخزن لكل صنف: موجب (زيادة المرتجع) إدخال إضافي · سالب (نقص) خروج إضافي بفحص أرصدة
    old_per: dict = {}
    new_per: dict = {}
    cogs_delta = Decimal("0")
    for it in ret.items:
        old_q = Decimal(str(it.quantity))
        new_q = new_qty[it.id]
        old_per[it.product_id] = old_per.get(it.product_id, Decimal("0")) + old_q
        new_per[it.product_id] = new_per.get(it.product_id, Decimal("0")) + new_q
        cogs_delta += (new_q - old_q) * costs.get(it.order_item_id, Decimal("0"))
    delta = {pid: new_per[pid] - old_per[pid] for pid in old_per}
    for pid in sorted(delta):
        if delta[pid] < 0:
            product = _locked_product(db, pid)
            if stock.available(db, pid, ret.warehouse_id) < -delta[pid]:
                db.rollback()
                raise HTTPException(409, "Insufficient stock: " + stock.shortage_message(db, product, ret.warehouse_id, -delta[pid]))
    # عكس قيد المرتجع القديم (دائن العميل بالإجمالي القديم / مدين الإيراد والضريبة) —
    # القيم من الحقول المخزنة على المرتجع نفسه كما رحّلت عند الإنشاء
    company_id = db.info["company_id"]
    party = db.get(models.Customer, ret.customer_id) if ret.customer_id else None
    if party is not None:
        link_party_coa(db, party, company_id, is_customer=True)
    revenue_acc = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == "4101").first()
    vat_acc = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == "2130").first()
    if party is not None and (not revenue_acc or not party.chart_account_id):
        db.rollback()
        raise HTTPException(409, "تعذّر تجهيز حسابات قيد مرتجع البيع (الإيراد/العميل) — أكمل ربط شجرة الحسابات ثم أعد المحاولة")
    if revenue_acc and party and party.chart_account_id:
        from ..accounting import AccountingEngine
        old_gross = Decimal(str(ret.total_amount or 0))
        old_net = old_gross - Decimal(str(ret.discount_share or 0))
        old_tax = Decimal(str(ret.tax_amount or 0))
        rev_items = [
            {"account_id": party.chart_account_id, "debit": old_gross, "credit": 0},
            {"account_id": revenue_acc.id, "debit": 0, "credit": old_net},
        ]
        if vat_acc is not None and old_tax > 0:
            rev_items.insert(1, {"account_id": vat_acc.id, "debit": 0, "credit": old_tax})
        AccountingEngine.create_entry(
            db=db, company_id=company_id, user_id=user.id,
            description=f"Sales Return Update Reversal SR-{ret.id}", items=rev_items, reference=f"SR-{ret.id}",
            date=ret.created_at.date() if hasattr(ret, "created_at") and ret.created_at else None,
        )
    # فرق المخزن: زيادة المرتجع = إدخال · نقصه = خروج إضافي بـFEFO
    for pid in sorted(delta):
        product = _locked_product(db, pid)
        if delta[pid] != 0:
            stock.move_stock(db, product, ret.warehouse_id, delta[pid], "sales_return_adjust", f"SR-{ret.id}")
            if delta[pid] < 0:
                stock.consume_lots(db, product, ret.warehouse_id, -delta[pid])

    # تحديث البنود والإجماليات + إعادة ترحيل قيد المرتجع بالقيم الجديدة
    for it in ret.items:
        it.quantity = new_qty[it.id]
    new_gross = sum((Decimal(str(it.unit_price)) * new_qty[it.id] for it in ret.items), Decimal("0"))
    order_gross = sum((Decimal(str(x.quantity)) * x.unit_price for x in order.items), Decimal("0")) if order is not None else new_gross
    order_discount = Decimal(str(order.discount_amount or 0)) if order is not None else Decimal("0")
    discount_share = (order_discount * new_gross / order_gross) if order_gross > 0 and order_discount else Decimal("0")
    tax_rate = Decimal(str(order.tax_rate or 0)) if order is not None else Decimal("0")
    net_after = new_gross - discount_share
    tax = (net_after * tax_rate / Decimal("100")).quantize(Decimal("0.01")) if tax_rate > 0 else Decimal("0")
    gross = net_after + tax
    ret.total_amount = new_gross  # type: ignore
    ret.discount_share = discount_share  # type: ignore
    ret.tax_rate = tax_rate  # type: ignore
    ret.tax_amount = tax  # type: ignore
    ret.notes = payload.notes
    if revenue_acc and party and party.chart_account_id:
        from ..accounting import AccountingEngine
        new_items = [
            {"account_id": revenue_acc.id, "debit": net_after, "credit": 0},
            {"account_id": party.chart_account_id, "debit": 0, "credit": gross},
        ]
        if vat_acc is not None and tax > 0:
            new_items.insert(1, {"account_id": vat_acc.id, "debit": 0, "credit": tax})
        AccountingEngine.create_entry(
            db=db, company_id=company_id, user_id=user.id,
            description=f"Sales Return Updated SR-{ret.id}", items=new_items, reference=f"SR-{ret.id}",
            date=ret.created_at.date() if hasattr(ret, "created_at") and ret.created_at else None,
        )
    # تسوية الـ COGS بالفرق: زيادة المرتجع = تخفيف إضافي للتكلفة · نقصه = إعادة استهلاكها
    if cogs_delta > 0:
        _post_cogs_reversal(db, company_id, user, ret, cogs_delta, "SR")
    elif cogs_delta < 0:
        from ..accounting import AccountingEngine as _AE
        inventory_acc = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == "1101").first()
        cogs_acc = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == "5100").first()
        if inventory_acc and cogs_acc:
            _AE.create_entry(
                db=db, company_id=company_id, user_id=user.id,
                description=f"COGS Re-applied SR-{ret.id}", items=[
                    {"account_id": cogs_acc.id, "debit": -cogs_delta, "credit": 0},
                    {"account_id": inventory_acc.id, "debit": 0, "credit": -cogs_delta},
                ], reference=f"SR-{ret.id}",
            )
    audit(db, user, "update", "sales_return", ret, f"SR-{ret.id} · تعديل كميات · إجمالي {new_gross}")
    db.commit()
    db.refresh(ret)
    return ret


@sales_returns.delete("/{return_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_sales_return(return_id: int, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """حذف مرتجع بيع بلا مردود نقدي: يعكس المخزون والإشعار الدائن وCOGS، مع إبقاء القيود في الدفاتر."""
    ret = _load_sales_return(db, return_id)
    if Decimal(str(ret.refund_amount or 0)) > 0:
        raise HTTPException(409, "للمرجع مردود نقدي مُسجَّل — لا يمكن حذفه من الشاشة")

    per_product: dict[int, Decimal] = {}
    for item in ret.items:
        quantity = Decimal(str(item.quantity))
        per_product[item.product_id] = per_product.get(item.product_id, Decimal("0")) + quantity

    products: dict[int, models.Product] = {}
    for product_id, quantity in sorted(per_product.items()):
        product = _locked_product(db, product_id)
        products[product_id] = product
        if stock.available(db, product_id, ret.warehouse_id) < quantity:
            db.rollback()
            raise HTTPException(
                409,
                "لا يمكن حذف المرتجع لأن جزءًا من الكمية المرتجعة لم يعد متاحًا بالمخزون: "
                + stock.shortage_message(db, product, ret.warehouse_id, quantity),
            )

    company_id = db.info["company_id"]
    party = db.get(models.Customer, ret.customer_id) if ret.customer_id else None
    if party is not None:
        seed_default_coa(db, company_id)
        link_party_coa(db, party, company_id, is_customer=True)
    revenue_acc = db.query(models.ChartAccount).filter(
        models.ChartAccount.company_id == company_id, models.ChartAccount.code == "4101"
    ).first()
    vat_acc = db.query(models.ChartAccount).filter(
        models.ChartAccount.company_id == company_id, models.ChartAccount.code == "2130"
    ).first()
    if party is not None:
        if revenue_acc is None or party.chart_account_id is None:
            db.rollback()
            raise HTTPException(409, "تعذّر تجهيز حسابات عكس مرتجع البيع — أكمل ربط شجرة الحسابات ثم أعد المحاولة")

    # عكس قيد الإشعار الدائن: مدين العميل، دائن الإيراد والضريبة كما رُحّلا عند الإنشاء.
    if party is not None and revenue_acc is not None and party.chart_account_id:
        from ..accounting import AccountingEngine
        net = Decimal(str(ret.total_amount or 0)) - Decimal(str(ret.discount_share or 0))
        tax = Decimal(str(ret.tax_amount or 0))
        gross = net + tax
        reversal_items = [
            {"account_id": party.chart_account_id, "debit": gross, "credit": 0},
            {"account_id": revenue_acc.id, "debit": 0, "credit": net},
        ]
        if tax > 0:
            if vat_acc is None or vat_acc.is_group:
                db.rollback()
                raise HTTPException(409, "حساب ضريبة المخرجات (2130) غير موجود — لا يمكن عكس المرتجع")
            reversal_items.insert(1, {"account_id": vat_acc.id, "debit": 0, "credit": tax})
        AccountingEngine.create_entry(
            db=db, company_id=company_id, user_id=user.id,
            description=f"Sales Return Reversal SR-{ret.id}", items=reversal_items,
            reference=f"SR-{ret.id}", date=ret.created_at.date() if ret.created_at else None,
        )

    for product_id, quantity in sorted(per_product.items()):
        stock.move_stock(
            db, products[product_id], ret.warehouse_id, -quantity,
            "sales_return_reversal", f"SR-{ret.id}", user_id=user.id,
        )

    # اعكس القيود الفعلية المرتبطة بهذا المرتجع (الإشعار الدائن وCOGS) حرفيًا؛
    # بذلك تبقى تكلفة الأصناف التاريخية صحيحة حتى لو تغيرت تكلفة الصنف لاحقًا.
    from ..accounting import AccountingEngine
    source_entries = (
        db.query(models.JournalEntry)
        .filter(
            models.JournalEntry.company_id == company_id,
            models.JournalEntry.reference == f"SR-{ret.id}",
            models.JournalEntry.description.in_([
                f"Sales Return SR-{ret.id}",
                f"COGS Reversal SR-{ret.id}",
            ]),
        )
        .order_by(models.JournalEntry.id)
        .all()
    )
    for source in source_entries:
        AccountingEngine.create_entry(
            db=db, company_id=company_id, user_id=user.id,
            description=f"Reversal of {source.description}",
            items=[
                {
                    "account_id": line.account_id,
                    "debit": line.credit,
                    "credit": line.debit,
                    "cost_center_id": line.cost_center_id,
                    "notes": line.notes,
                }
                for line in source.items
            ],
            reference=f"SR-{ret.id}", date=source.date,
        )

    audit(db, user, "delete", "sales_return", ret,
          f"SR-{ret.id} · حذف مرتجع مع خصم المخزون وقيد عكسي · إجمالي {ret.total_amount}")
    db.delete(ret)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _load_purchase_return(db: Session, return_id: int) -> models.PurchaseReturn:
    company_id = db.info.get("company_id")
    q = db.query(models.PurchaseReturn).filter(models.PurchaseReturn.id == return_id)
    if company_id is not None:
        q = q.filter(models.PurchaseReturn.company_id == company_id)  # type: ignore[attr-defined]
    ret = q.with_for_update().first()
    if ret is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Return {return_id} not found")
    return ret


def _purchase_return_cash_guard(ret) -> None:
    if Decimal(str(ret.refund_amount or 0)) > 0:
        raise HTTPException(409, "للمرجع مردود نقدي مُسجَّل بسند صرف — لا يمكن تعديله أو حذفه من الشاشة")


def _post_purchase_return_entry(db: Session, ret, user: models.User, reversal: bool) -> None:
    """إشعار المرتجع أو عكسه — مرآة قيد الإنشاء: مدين المورد بالإجمالي / دائن المخزون (الصافي) + دائن 1145.
    reversal=True يقلب الأطراف (قيد عكسي).
    مورد معروف بحسابات غير جاهزة يُصلَح lazyًا ثم يُفشل بصوت عالٍ — لا تخطي صامت يترك مرتجعًا بلا قيد؛
    أما المرتجع المستقل بلا مورد فبلا قيد أصلًا (سلوك موثق) فلا شيء يُعكس."""
    from ..accounting import AccountingEngine, link_party_coa, seed_default_coa
    company_id = db.info["company_id"]
    party = db.get(models.Supplier, ret.supplier_id) if ret.supplier_id is not None else None
    if party is not None:
        seed_default_coa(db, company_id)
        link_party_coa(db, party, company_id, is_customer=False)
    inventory_acc = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == "1101").first()
    if party is not None and (not party.chart_account_id or inventory_acc is None):
        db.rollback()
        raise HTTPException(409, "تعذّر تجهيز حسابات قيد مرتجع الشراء (المورد/1101) — أكمل ربط شجرة الحسابات ثم أعد المحاولة")
    if party is None or not party.chart_account_id or inventory_acc is None:
        return
    gross = Decimal(str(ret.gross_amount))
    net = Decimal(str(ret.total_amount or 0)) - Decimal(str(ret.discount_share or 0))
    tax = Decimal(str(ret.tax_amount or 0))
    if reversal:
        items = [
            {"account_id": party.chart_account_id, "debit": 0, "credit": gross},
            {"account_id": inventory_acc.id, "debit": net, "credit": 0},
        ]
        if tax > 0:
            vat_in_acc = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == "1145").first()
            if vat_in_acc is None or vat_in_acc.is_group:
                raise HTTPException(409, "حساب ضريبة المدخلات (1145) غير موجود — حدّث شجرة الحسابات")
            items.append({"account_id": vat_in_acc.id, "debit": tax, "credit": 0})
        description = f"Purchase Return Reversal PR-{ret.id}"
    else:
        items = [
            {"account_id": party.chart_account_id, "debit": gross, "credit": 0},
            {"account_id": inventory_acc.id, "debit": 0, "credit": net},
        ]
        if tax > 0:
            vat_in_acc = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == "1145").first()
            if vat_in_acc is None or vat_in_acc.is_group:
                raise HTTPException(409, "حساب ضريبة المدخلات (1145) غير موجود — حدّث شجرة الحسابات")
            items.insert(1, {"account_id": vat_in_acc.id, "debit": 0, "credit": tax})
        description = f"Purchase Return PR-{ret.id}"
    AccountingEngine.create_entry(
        db=db, company_id=company_id, user_id=user.id,
        description=description, items=items, reference=f"PR-{ret.id}",
    )


@purchase_returns.put("/{return_id}", response_model=schemas.ReturnOut)
def update_purchase_return(return_id: int, payload: schemas.PurchaseReturnUpdate, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """تعديل مرتجع شراء بنفس رقمه: إضافة/حذف بنود وتعديل الكميات/التكلفة والملاحظات.
    فرق المخزون واللوطات والقيود يُرحّل ذريًا؛ المردود النقدي المقيّد بسند يمنع التعديل."""
    ret = _load_purchase_return(db, return_id)
    _purchase_return_cash_guard(ret)
    old_items = {it.id: it for it in ret.items}
    submitted_existing: set[int] = set()
    new_lines: list[dict] = []
    order = db.query(models.PurchaseOrder).filter(
        models.PurchaseOrder.id == ret.order_id,
        models.PurchaseOrder.company_id == db.info["company_id"],
    ).first() if ret.order_id is not None else None
    if ret.order_id is not None and order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Purchase order linked to this return was not found")
    total = Decimal("0")

    for ln in payload.items:
        qty = stock.q3(ln.quantity)
        if qty <= 0:
            raise HTTPException(422, "الكمية يجب أن تكون 0.001 على الأقل")
        if ln.return_item_id is not None:
            if ln.return_item_id not in old_items:
                raise HTTPException(422, f"Return line {ln.return_item_id} does not exist")
            if ln.return_item_id in submitted_existing:
                raise HTTPException(422, f"Return line {ln.return_item_id} was provided more than once")
            submitted_existing.add(ln.return_item_id)
            old = old_items[ln.return_item_id]
            if ln.order_item_id is not None and ln.order_item_id != old.order_item_id:
                raise HTTPException(422, "Cannot change the source order line of an existing return item")
            if ln.product_id is not None and ln.product_id != old.product_id:
                raise HTTPException(422, "Cannot change the product of an existing return item")
            price = (Decimal(str(ln.unit_price)) if ln.unit_price is not None else Decimal(str(old.unit_price))).quantize(Decimal("0.01"))
            product_id, order_item_id = old.product_id, old.order_item_id
        elif order is not None:
            if ln.order_item_id is None:
                raise HTTPException(422, "Choose an original purchase order line for each added item")
            source_line = db.query(models.PurchaseOrderItem).filter(
                models.PurchaseOrderItem.id == ln.order_item_id,
                models.PurchaseOrderItem.order_id == order.id,
                models.PurchaseOrderItem.company_id == db.info["company_id"],
            ).with_for_update().first()
            if source_line is None:
                raise HTTPException(422, "Purchase order line does not belong to this invoice")
            product_id, order_item_id = source_line.product_id, source_line.id
            price = (Decimal(str(ln.unit_price)) if ln.unit_price is not None else Decimal(str(source_line.unit_cost))).quantize(Decimal("0.01"))
        else:
            if ln.product_id is None:
                raise HTTPException(422, "Choose a product for each added standalone return item")
            product = db.query(models.Product).filter(
                models.Product.id == ln.product_id,
                models.Product.company_id == db.info["company_id"],
            ).first()
            if product is None:
                raise HTTPException(422, f"Product {ln.product_id} does not exist")
            product_id, order_item_id = product.id, None
            price = (Decimal(str(ln.unit_price)) if ln.unit_price is not None else Decimal(str(product.cost_price or 0))).quantize(Decimal("0.01"))
        new_lines.append({
            "item": old_items.get(ln.return_item_id) if ln.return_item_id is not None else None,
            "order_item_id": order_item_id,
            "product_id": product_id,
            "quantity": qty,
            "unit_price": price,
        })
        total += qty * price

    total = total.quantize(Decimal("0.01"))
    if Decimal(str(ret.refund_amount or 0)) > total:
        raise HTTPException(409, "إجمالي المرتجع الجديد أقل من المبلغ المستلم نقدًا — لا يمكن تعديل البنود")

    # سقف كل بند من فاتورة الشراء: المرتجعات الأخرى + البنود الجديدة/المعدلة لهذا المرتجع.
    from sqlalchemy import func
    if order is not None:
        quantities_by_order_line: dict[int, Decimal] = {}
        for ln in new_lines:
            source_id = ln["order_item_id"]
            if source_id is not None:
                quantities_by_order_line[source_id] = quantities_by_order_line.get(source_id, Decimal("0")) + ln["quantity"]
        locked_order_lines = {
            line.id: line for line in db.query(models.PurchaseOrderItem).filter(
                models.PurchaseOrderItem.id.in_(sorted(quantities_by_order_line)),
                models.PurchaseOrderItem.order_id == order.id,
                models.PurchaseOrderItem.company_id == db.info["company_id"],
            ).order_by(models.PurchaseOrderItem.id).with_for_update().all()
        } if quantities_by_order_line else {}
        for source_id, qty in quantities_by_order_line.items():
            source_line = locked_order_lines.get(source_id)
            if source_line is None:
                raise HTTPException(422, "Purchase order line does not belong to this invoice")
            others = db.query(func.coalesce(func.sum(models.PurchaseReturnItem.quantity), 0)).join(
                models.PurchaseReturn, models.PurchaseReturnItem.return_id == models.PurchaseReturn.id
            ).filter(
                models.PurchaseReturnItem.order_item_id == source_id,
                models.PurchaseReturn.id != ret.id,
                models.PurchaseReturn.company_id == db.info["company_id"],
            ).scalar()
            left = Decimal(str(source_line.quantity)) - Decimal(str(others or 0))
            if qty > left:
                product = db.get(models.Product, source_line.product_id)
                name = product.name if product else f"#{source_line.product_id}"
                raise HTTPException(409, f"الصنف «{name}»: يمكن إرجاع {stock.q3(left)} فقط إضافيًا لهذا البند")

    old_per: dict[int, Decimal] = {}
    new_per: dict[int, Decimal] = {}
    for it in ret.items:
        old_per[it.product_id] = old_per.get(it.product_id, Decimal("0")) + Decimal(str(it.quantity))
    for ln in new_lines:
        new_per[ln["product_id"]] = new_per.get(ln["product_id"], Decimal("0")) + ln["quantity"]
    all_products = set(old_per) | set(new_per)
    delta = {pid: old_per.get(pid, Decimal("0")) - new_per.get(pid, Decimal("0")) for pid in all_products}
    products = {pid: _locked_product(db, pid) for pid in sorted(all_products)}
    for pid, change in delta.items():
        if change < 0 and stock.available(db, pid, ret.warehouse_id) < -change:
            db.rollback()
            raise HTTPException(409, "Insufficient stock to return: " + stock.shortage_message(db, products[pid], ret.warehouse_id, -change))

    if Decimal(str(ret.refund_amount or 0)) > 0 and ret.supplier_id is not None:
        cash_acc = db.query(models.ChartAccount).filter(
            models.ChartAccount.company_id == db.info["company_id"], models.ChartAccount.code == "1111"
        ).first()
        supplier = db.get(models.Supplier, ret.supplier_id)
        if cash_acc is None or cash_acc.is_group or supplier is None or supplier.chart_account_id is None:
            db.rollback()
            raise HTTPException(409, "تعذّر تجهيز قيد عكس المردود النقدي — راجع حساب الصندوق والمورد")

    # افحص اللوطات التي ستُستهلك قبل عكس القيد، حتى يفشل الطلب كله دون أي أثر جزئي.
    lot_deductions: dict[int, list[tuple[models.StockLot, Decimal]]] = {}
    for pid, change in delta.items():
        if change >= 0:
            continue
        remaining = -change
        lots = db.query(models.StockLot).filter(
            models.StockLot.company_id == db.info["company_id"],
            models.StockLot.product_id == pid,
            models.StockLot.warehouse_id == ret.warehouse_id,
            models.StockLot.qty_remaining > 0,
        ).order_by(
            models.StockLot.expiry_date.is_(None).asc(),
            models.StockLot.expiry_date.asc().nulls_last(),
            models.StockLot.id.asc(),
        ).with_for_update().all()
        deductions: list[tuple[models.StockLot, Decimal]] = []
        for lot in lots:
            take = min(Decimal(str(lot.qty_remaining)), remaining)
            if take > 0:
                deductions.append((lot, take))
                remaining -= take
            if remaining <= 0:
                break
        lot_deductions[pid] = deductions

    _post_purchase_return_entry(db, ret, user, reversal=True)
    # اعكس النقد الفعلي في قيد مستقل قبل إعادة القيد الجديد؛ المبلغ نفسه يظل ثابتًا ومحميًا.
    _post_refund_cash_entry(db, db.info["company_id"], user, ret, "purchase", "PR")
    for pid in sorted(all_products):
        change = delta[pid]
        if change == 0:
            continue
        stock.move_stock(db, products[pid], ret.warehouse_id, change, "purchase_return_adjust", f"PR-{ret.id}", user_id=user.id)
        if change < 0:
            for lot, qty in lot_deductions.get(pid, []):
                lot.qty_remaining = Decimal(str(lot.qty_remaining)) - qty  # type: ignore
        else:
            # لا نعيد الكمية إلى لوط قديم عشوائيًا؛ أنشئ/حدّث لوط تسوية مرتبطًا بهذا
            # المرتجع حتى لا ننسب الوحدات المُعادة إلى دفعة شراء غير مؤكدة.
            lot_code = f"PR-{ret.id}-EDIT-{pid}"
            lot = db.query(models.StockLot).filter(
                models.StockLot.company_id == db.info["company_id"],
                models.StockLot.product_id == pid,
                models.StockLot.warehouse_id == ret.warehouse_id,
                models.StockLot.lot_code == lot_code,
            ).with_for_update().first()
            if lot is None:
                lot = models.StockLot(
                    company_id=db.info["company_id"], product_id=pid, warehouse_id=ret.warehouse_id,
                    lot_code=lot_code, source="manual", reference=f"PR-{ret.id}",
                    qty_received=change, qty_remaining=change,
                )
                db.add(lot)
            else:
                lot.qty_received = Decimal(str(lot.qty_received)) + change  # type: ignore
                lot.qty_remaining = Decimal(str(lot.qty_remaining)) + change  # type: ignore

    retained_ids = {ln["item"].id for ln in new_lines if ln["item"] is not None}
    for item_id, old in old_items.items():
        if item_id not in retained_ids:
            db.delete(old)
    for ln in new_lines:
        item = ln["item"]
        if item is None:
            item = models.PurchaseReturnItem(return_id=ret.id, company_id=db.info["company_id"])
            ret.items.append(item)
        item.order_item_id = ln["order_item_id"]
        item.product_id = ln["product_id"]
        item.quantity = ln["quantity"]
        item.unit_price = ln["unit_price"]

    ret.total_amount = total  # type: ignore
    ret.notes = payload.notes  # type: ignore
    if order is not None:
        order_gross = sum((Decimal(str(x.quantity)) * Decimal(str(x.unit_cost)) for x in order.items), Decimal("0"))
        order_discount = Decimal(str(order.discount_amount or 0))
        discount_share = ((order_discount * total / order_gross).quantize(Decimal("0.01"))) if order_gross > 0 and order_discount else Decimal("0")
        order_net = order_gross - order_discount
        net_after = total - discount_share
        tax = (Decimal(str(order.tax_amount or 0)) * net_after / order_net).quantize(Decimal("0.01")) if order_net > 0 else Decimal("0")
        ret.tax_rate = (Decimal(str(order.tax_amount or 0)) / order_net * Decimal("100")).quantize(Decimal("0.01")) if order_net > 0 else Decimal("0")  # type: ignore
    else:
        discount_share = Decimal("0")
        tax_rate = Decimal(str(ret.tax_rate or 0))
        tax = (total * tax_rate / Decimal("100")).quantize(Decimal("0.01"))
    ret.discount_share = discount_share  # type: ignore
    ret.tax_amount = tax  # type: ignore
    _post_purchase_return_entry(db, ret, user, reversal=False)
    _post_refund_cash_entry(db, db.info["company_id"], user, ret, "purchase", "PR")
    audit(db, user, "update", "purchase_return", ret, f"PR-{ret.id} · تعديل البنود والكميات والأسعار · إجمالي {total}")
    db.commit()
    db.refresh(ret)
    return ret


@purchase_returns.delete("/{return_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_purchase_return(return_id: int, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """حذف مرتجع شراء: إرجاع كمياته للمخزن + قيد عكسي لإشعاره ثم حذفه — والمردود النقدي يمنع الحذف."""
    ret = _load_purchase_return(db, return_id)
    _purchase_return_cash_guard(ret)
    per_product: dict = {}
    for it in ret.items:
        per_product[it.product_id] = per_product.get(it.product_id, Decimal("0")) + Decimal(str(it.quantity))
    for pid in sorted(per_product):
        product = _locked_product(db, pid)
        stock.move_stock(db, product, ret.warehouse_id, per_product[pid], "purchase_return_reversal", f"PR-{ret.id}")
    _post_purchase_return_entry(db, ret, user, reversal=True)
    audit(db, user, "delete", "purchase_return", ret, f"PR-{ret.id} · حذف مرتجع مع إرجاع المخزون وقيد عكسي · إجمالي {ret.total_amount}")
    db.delete(ret)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


METHOD_LABELS = {"cash": "نقدي", "bank": "بنكي", "wallet": "محفظة", "cheque": "شيك", "credit": "آجل"}


@purchase_returns.get("/{return_id}/pdf")
def purchase_return_pdf(return_id: int, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """فاتورة مرتجع المشتريات PDF — بنفس هوية مستندات النظام (للطباعة والتنزيل)."""
    company_id = db.info.get("company_id")
    q = db.query(models.PurchaseReturn).filter(models.PurchaseReturn.id == return_id)
    if company_id is not None:
        q = q.filter(models.PurchaseReturn.company_id == company_id)  # type: ignore[attr-defined]
    ret = q.first()
    if ret is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Return {return_id} not found")
    warehouse = db.get(models.Warehouse, ret.warehouse_id)
    total = Decimal(str(ret.total_amount or 0))
    refund = Decimal(str(ret.refund_amount or 0))
    doc = {
        "number": f"PR-{ret.id}",
        "screen_title": "فاتورة مرتجع مشتريات",
        "number_line_rtl": f"رقم المرتجع: PR-{ret.id}" + (" · الأمر" if ret.order_id else ""),
        "number_line_ltr": f"#{ret.order_id}" if ret.order_id else "",
        "date": ret.created_at,
        "meta_right": [
            ("اسم المورد", ret.supplier.name if ret.supplier else None),
            ("اسم المخزن", warehouse.name if warehouse else None),
        ],
        "meta_left": [
            ("نوع المرتجع", "مرتجع على أمر شراء" if ret.order_id else "مرتجع حر — بدون أمر شراء"),
            ("طريقة الرد", METHOD_LABELS.get(ret.method, ret.method)),
        ],
        "columns": [("المنتج", 215, "r"), ("الكمية", 70, "c"), ("تكلفة الوحدة", 105, "c"), ("الإجمالي", 125, "c")],
        "rows": [
            {
                "name": it.product.name if it.product else f"#{it.product_id}",
                "cells": [
                    f"{exports.fmt_int(it.quantity)} {it.product.unit if it.product else ''}".strip(),
                    exports.fmt_money(it.unit_price),
                    exports.fmt_money(Decimal(str(it.unit_price)) * Decimal(str(it.quantity))),
                ],
            }
            for it in ret.items
        ],
        "summary_blocks": [
            ("إجمالي المرتجع", total, False),
            ("المردود نقداً", refund, False),
            ("المُخصم من رصيد المورد", total - refund, True),
        ],
        "notes": ret.notes,
    }
    doc["template"] = doctemplates.resolve_template(db, company_id, user, "purchase_return")
    return Response(
        content=exports.build_purchase_return_pdf(doc),
        media_type=exports.PDF_MIME,
        headers={"Content-Disposition": f'inline; filename="purchase-return-PR-{ret.id}.pdf"', "Cache-Control": "no-store"},
    )


@sales_returns.get("/{return_id}/pdf")
def sales_return_pdf(return_id: int, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """فاتورة مرتجع المبيعات PDF — الشكل الموحّد المطابق للشاشة."""
    company_id = db.info.get("company_id")
    q = db.query(models.SalesReturn).filter(models.SalesReturn.id == return_id)
    if company_id is not None:
        q = q.filter(models.SalesReturn.company_id == company_id)  # type: ignore[attr-defined]
    ret = q.first()
    if ret is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Return {return_id} not found")
    warehouse = db.get(models.Warehouse, ret.warehouse_id)
    total = Decimal(str(ret.total_amount or 0))
    refund = Decimal(str(ret.refund_amount or 0))
    meta_right: list = [("اسم العميل", ret.customer.name if ret.customer else None), ("اسم المخزن", warehouse.name if warehouse else None)]
    if ret.rep is not None:
        meta_right.append(("مندوب المبيعات", ret.rep.name))
    doc = {
        "number": f"SR-{ret.id}",
        "screen_title": "فاتورة مرتجع مبيعات",
        "number_line_rtl": f"رقم المرتجع: SR-{ret.id}" + (" · الأمر" if ret.order_id else ""),
        "number_line_ltr": f"#{ret.order_id}" if ret.order_id else "",
        "date": ret.created_at,
        "meta_right": meta_right,
        "meta_left": [
            ("نوع المرتجع", "مرتجع على أمر بيع" if ret.order_id else "مرتجع حر — بدون أمر بيع"),
            ("طريقة الرد", METHOD_LABELS.get(ret.method, ret.method)),
        ],
        "columns": [("المنتج", 215, "r"), ("الكمية", 70, "c"), ("سعر البيع", 105, "c"), ("الإجمالي", 125, "c")],
        "rows": [
            {
                "name": it.product.name if it.product else f"#{it.product_id}",
                "cells": [
                    f"{exports.fmt_int(it.quantity)} {it.product.unit if it.product else ''}".strip(),
                    exports.fmt_money(it.unit_price),
                    exports.fmt_money(Decimal(str(it.unit_price)) * Decimal(str(it.quantity))),
                ],
            }
            for it in ret.items
        ],
        "summary_blocks": [
            ("إجمالي المرتجع", total, False),
            ("المردود نقداً", refund, False),
            ("المُضاف لرصيد العميل", total - refund, True),
        ],
        "notes": ret.notes,
    }
    doc["template"] = doctemplates.resolve_template(db, company_id, user, "sales_return")
    return Response(
        content=exports.build_document_pdf(doc),
        media_type=exports.PDF_MIME,
        headers={"Content-Disposition": f'inline; filename="sales-return-SR-{ret.id}.pdf"', "Cache-Control": "no-store"},
    )
