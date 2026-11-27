"""Serial-number bookkeeping for purchase receipts and sales orders."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ... import models

from ._base import _require  # noqa: F401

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
