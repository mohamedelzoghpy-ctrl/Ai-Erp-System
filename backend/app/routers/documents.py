"""روابط المستندات التشعبية (Deep Links): من المرجع إلى ما خلفه بضغطة واحدة.

كل مستند (فاتورة بيع · أمر شراء · استلام · دفعة) يترك أثرين دفتريين: قيدًا
محاسبيًا (reference = SO-7 / PO-12 / SO-7-1 للدفعات) وحركات مخزون بنفس
المرجع. هذه الراوتر يجمعهما حسب المرجع ليعرضهما من صفحة المستند مباشرة —
مطابقة تامة أو بادئة (SO-7 يجمع SO-7 وSO-7-1...).
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from .. import models
from ..database import get_db
from ..deps import require_manager

router = APIRouter(prefix="/documents", tags=["Documents"])


@router.get("/by-ref/journal")
def journal_by_ref(
    ref: str = Query(min_length=1, max_length=60),
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    """قيود محاسبية بمرجع مستند (فاتورة/أمر شراء/دفعة) — أحدث أولًا."""
    company_id = db.info["company_id"]
    clean = ref.strip()
    rows = (
        db.query(models.JournalEntry)
        .filter(
            models.JournalEntry.company_id == company_id,
            (models.JournalEntry.reference == clean) | (models.JournalEntry.reference.like(f"{clean}-%")),
        )
        .order_by(models.JournalEntry.id.desc())
        .limit(50)
        .all()
    )
    return {
        "ref": ref.strip(),
        "items": [
            {
                "id": je.id,
                "date": je.date.isoformat() if je.date else None,
                "description": je.description,
                "reference": je.reference,
                "status": je.status,
                "total": float(sum(it.debit or 0 for it in je.items)),
                "items": len(je.items),
            }
            for je in rows
        ],
    }


@router.get("/by-ref/movements")
def movements_by_ref(
    ref: str = Query(min_length=1, max_length=60),
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    """حركات المخزون بمرجع مستند (استلام/بيع/مرتجع) — أحدث أولًا."""
    company_id = db.info["company_id"]
    clean = ref.strip()
    rows = (
        db.query(models.StockMovement)
        .filter(
            models.StockMovement.company_id == company_id,
            (models.StockMovement.reference == clean) | (models.StockMovement.reference.like(f"{clean}-%")),
        )
        .order_by(models.StockMovement.id.desc())
        .limit(200)
        .all()
    )
    products = {p.id: p for p in db.query(models.Product).filter(models.Product.company_id == company_id).all()}
    warehouses = {w.id: w.name for w in db.query(models.Warehouse).filter(models.Warehouse.company_id == company_id).all()}
    return {
        "ref": clean,
        "items": [
            {
                "id": m.id,
                "created_at": m.created_at.isoformat() if m.created_at else None,
                "sku": products[m.product_id].sku if m.product_id in products else f"#{m.product_id}",
                "product": products[m.product_id].name if m.product_id in products else "—",
                "warehouse": warehouses.get(m.warehouse_id) or "—",
                "change": float(m.change or 0),
                "reason": m.reason,
                "reference": m.reference,
            }
            for m in rows
        ],
    }
