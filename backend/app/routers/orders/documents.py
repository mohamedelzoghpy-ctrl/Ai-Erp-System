"""PDF / Excel / ETA exports for purchase and sales orders."""

from datetime import datetime
from decimal import Decimal
from typing import Optional

from fastapi import Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from ...accounts import attach_settlement
from ...deps import get_current_user
from ... import doctemplates, exports, models
from ...database import get_db

from ._base import purchases, sales, _order_or_404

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
