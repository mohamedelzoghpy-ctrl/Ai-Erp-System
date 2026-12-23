"""التصنيع: قوائم المواد (BOM) بمسار تشغيل مراحل + أوامر التصنيع بصرف مرحلي وإنتاج دفعات وقيود تلقائية.

دورة أمر التصنيع: draft -> (issue: صرف + قيد WIP) -> in_progress -> (produce batches) -> completed
الكميات عشرية (NUMERIC 12,3)، والعمليات الحساسة مأمونة بأقفال صفوف وقيود فريدة (منع التكرار).
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
import os

from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ... import models, schemas, stock
from ...accounting import AccountingEngine, link_party_coa, local_today, seed_default_coa
from ...audit import audit
from ...codegen import unique_code
from ...database import get_db
from ...deps import get_current_user, require_manager
from ...pagination import paginate
from ...stock import available as stock_available
from ...stock import dec, move_stock, q3


WIP_CODE = "1130"       # إنتاج تحت التشغيل
INVENTORY_CODE = "1101"  # المخزون
VARIANCE_CODE = "5600"   # مصاريف متنوعة (فروق تصنيع)
SCRAP_CODE = "5600"      # مصروف الهالك (نفس حساب الفروق)


# ---------------------------------------------------------------- helpers
def _account_id_by_code(db: Session, company_id: int, code: str) -> int:
    seed_default_coa(db, company_id)
    acc = db.query(models.ChartAccount).filter(
        models.ChartAccount.company_id == company_id, models.ChartAccount.code == code
    ).first()
    if acc is None:
        raise HTTPException(422, f"حساب {code} غير موجود في شجرة الحسابات")
    return acc.id


def _mfg_accounts(db: Session, company_id: int) -> tuple[int, int, int, int]:
    """معرفات حسابات التصنيع للشركة (تدقيق 2026-11-18): قابلة للضبط عبر
    companies.mfg_wip_code / mfg_inventory_code / mfg_scrap_code / mfg_variance_code
    — الافتراضي 1130/1101/5600/5600. يعيد (wip, inventory, scrap, variance)."""
    codes = (
        db.query(
            models.Company.mfg_wip_code,
            models.Company.mfg_inventory_code,
            models.Company.mfg_scrap_code,
            models.Company.mfg_variance_code,
        )
        .filter(models.Company.id == company_id)
        .first()
    )
    wip_c, inv_c, scrap_c, var_c = codes if codes else (WIP_CODE, INVENTORY_CODE, SCRAP_CODE, VARIANCE_CODE)
    return (
        _account_id_by_code(db, company_id, wip_c or WIP_CODE),
        _account_id_by_code(db, company_id, inv_c or INVENTORY_CODE),
        _account_id_by_code(db, company_id, scrap_c or SCRAP_CODE),
        _account_id_by_code(db, company_id, var_c or VARIANCE_CODE),
    )


def _stamped(items: list, po: models.ProductionOrder) -> list:
    """ختم مركز تكلفة الأمر على سطور القيد إن ضُبط — تحليل محاسبي لكل أمر/خط (تدقيق 2026-11-18)."""
    if not po.cost_center_id:
        return items
    return [{**it, "cost_center_id": po.cost_center_id} for it in items]


def visible_orders(db: Session, query):
    """Restrict both sides of a production movement for warehouse-scoped users."""
    if db.info.get("company_role") in ("admin", "manager") or db.info.get("is_platform_admin"):
        return query
    allowed = db.info.get("warehouse_ids") or ()
    order = models.ProductionOrder
    return query.filter(order.raw_warehouse_id.in_(allowed), order.output_warehouse_id.in_(allowed))


def _locked_po_or_404(db: Session, order_id: int) -> models.ProductionOrder:
    """أمر التصنيع مع قفل صفه (SELECT FOR UPDATE) — على Postgres يمنع سباق الصرف/الإنتاج المزدوج؛ يُتجاهل على SQLite."""
    po = (
        visible_orders(db, db.query(models.ProductionOrder))
        .filter(
            models.ProductionOrder.id == order_id,
            models.ProductionOrder.company_id == db.info["company_id"],
        )
        .with_for_update()
        .first()
    )
    if po is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Production order {order_id} not found")
    return po


def _bom_out(db: Session, bom: models.Bom) -> models.Bom:
    for item in bom.items:
        item.component_name = item.component.name if item.component else None  # type: ignore[attr-defined]
        item.component_code = item.component.sku if item.component else None  # type: ignore[attr-defined]
        item.component_unit = item.component.unit if item.component else None  # type: ignore[attr-defined]
    for op in bom.operations:
        op.work_center_name = op.work_center.name if op.work_center else None  # type: ignore[attr-defined]
    return bom


def db_byproducts(po: models.ProductionOrder) -> list:
    """صفوف المنتجات الثانوية للأمر بأسماء المنتجات."""
    rows = po.byproducts_rel
    for r in rows:
        r.product_name = r.product.name if r.product else None  # type: ignore[attr-defined]
    return rows


def _po_out(po: models.ProductionOrder) -> models.ProductionOrder:
    po.byproducts = db_byproducts(po)  # type: ignore[attr-defined]
    po.product_name = po.product.name if po.product else None  # type: ignore[attr-defined]
    po.raw_warehouse_name = po.raw_warehouse.name if po.raw_warehouse else None  # type: ignore[attr-defined]
    po.output_warehouse_name = po.output_warehouse.name if po.output_warehouse else None  # type: ignore[attr-defined]
    po.subcontractor_name = po.subcontractor.name if po.subcontractor else None  # type: ignore[attr-defined]
    po.production_line_name = po.production_line.name if po.production_line else None  # type: ignore[attr-defined]
    po.is_late = bool(
        po.scheduled_date
        and po.status in ("draft", "in_progress")
        and po.scheduled_date < date.today()
    )  # type: ignore[attr-defined]
    return po


def _po_full_out(po: models.ProductionOrder) -> models.ProductionOrder:
    _consumptions_out(po)
    for op in po.operations:
        op.work_center_name = op.work_center.name if op.work_center else None  # type: ignore[attr-defined]
    # costs_total تُحسب تلقائيًا من property الموديل عند التسلسل
    return _po_out(po)


def _consumptions_out(po: models.ProductionOrder) -> models.ProductionOrder:
    for c in po.consumptions:
        c.component_name = c.component.name if c.component else None  # type: ignore[attr-defined]
        c.component_unit = c.component.unit if c.component else None  # type: ignore[attr-defined]
    return po


def _bom_window_query(db: Session, company_id: int, product_id: int, on_date):
    """القوائم المفعّلة التي يشمل تاريخ الأمر فترتها (NULL في السريان = دائمة)."""
    q = db.query(models.Bom).filter(
        models.Bom.company_id == company_id,
        models.Bom.product_id == product_id,
        models.Bom.is_active.is_(True),
    )
    if on_date is not None:
        q = q.filter(
            or_(models.Bom.valid_from.is_(None), models.Bom.valid_from <= on_date),
            or_(models.Bom.valid_to.is_(None), models.Bom.valid_to >= on_date),
        )
    return q.order_by(models.Bom.id.desc())


def _active_bom(db: Session, company_id: int, product_id: int) -> models.Bom:
    bom = _bom_window_query(db, company_id, product_id, date.today()).first()
    if bom is None or not bom.items:
        raise HTTPException(422, "لا توجد قائمة مواد (BOM) مفعّلة وسارية لهذا المنتج — أنشئها أولًا")
    return bom


def _snapshot_operations(db: Session, company_id: int, po: models.ProductionOrder, bom: models.Bom) -> int:
    """نسخ مسار التشغيل من قائمة المواد إلى أمر التشغيل (مراحل بالتسلسل). تُستدعى مرة عند الإنشاء."""
    if not bom.operations:
        return 0
    for op in bom.operations:
        db.add(models.ProductionOrderOperation(
            company_id=company_id,  # type: ignore
            order_id=po.id,  # type: ignore
            seq=op.seq,
            name=op.name,
            work_center_id=op.work_center_id,
            run_minutes_per_unit=op.run_minutes_per_unit,
        ))
    return len(bom.operations)


def _snapshot_items(db: Session, company_id: int, po: models.ProductionOrder, bom: models.Bom) -> Decimal:
    """نسخ بنود قائمة المواد إلى أمر التشغيل + حساب التكلفة القياسية للوحدة من أسعار الخامات وقت الإنشاء.

    التعديل على القائمة بعد إنشاء الأمر لا يغيّر متطلبات الأمر (الأوامر القديمة تظل كما خُطط لها).
    """
    std_total = Decimal("0")
    output_qty = max(dec(bom.output_qty), Decimal("1"))
    for item in bom.items:
        component = db.get(models.Product, item.component_id)
        comp_cost = dec(component.cost_price if component else 0)
        # التكلفة القياسية لوحدة المكوّن — أساس تفكيك انحرافات السعر/الاستخدام (تدقيق 2026-11-18)
        item_std_cost = (dec(item.qty_per_output) * (1 + dec(item.scrap_pct) / 100) * comp_cost).quantize(Decimal("0.0001"))
        std_total += item_std_cost
        db.add(models.ProductionOrderItem(
            company_id=company_id,  # type: ignore
            order_id=po.id,  # type: ignore
            component_id=item.component_id,  # type: ignore
            qty_per_output=item.qty_per_output,  # type: ignore
            scrap_pct=item.scrap_pct,  # type: ignore
            std_cost=item_std_cost,  # type: ignore
            operation_seq=item.operation_seq,  # type: ignore
            notes=item.notes,  # type: ignore
        ))
    return (std_total / output_qty).quantize(Decimal("0.0001"))


def _validate_bom_operations(db: Session, company_id: int, operations: List[schemas.BomOperationIn]) -> None:
    seqs = [op.seq for op in operations]
    if len(seqs) != len(set(seqs)):
        raise HTTPException(422, "لا يمكن تكرار نفس رقم المرحلة")
    for op in operations:
        if op.work_center_id is not None:
            wc = db.get(models.WorkCenter, op.work_center_id)
            if wc is None or wc.company_id != company_id:
                raise HTTPException(422, f"مركز التشغيل {op.work_center_id} غير موجود")


def _materials_cost(order: models.ProductionOrder) -> Decimal:
    return sum((dec(c.qty) * c.unit_cost for c in order.consumptions), Decimal("0")).quantize(Decimal("0.01"))


def _costs_total(order: models.ProductionOrder) -> Decimal:
    return sum((dec(c.amount or 0) for c in order.costs), Decimal("0")).quantize(Decimal("0.01"))


def _total_cost(order: models.ProductionOrder) -> Decimal:
    return _materials_cost(order) + _costs_total(order)


def _wip_residual(db: Session, order: models.ProductionOrder) -> Decimal:
    """الرصيد المتبقي في WIP لهذا الأمر = (خامات + أجور) − دفعات − هالك مُرحّل.

    هذا هو المبلغ الوحيد الصحيح لقيد الفروق عند الإغلاق — يضمن أن WIP يُصفَّر تمامًا
    حتى مع هالك مرحلي أو تكاليف أُضيفت بين الدفعات. تُقرأ الدفعات من القاعدة مباشرة
    (وليس من العلاقة المخزّنة) حتى لا يفوتك الدفعة المضافة للتو في نفس الجلسة.
    """
    batches_total = db.query(
        func.coalesce(func.sum(models.ProductionBatch.cost), 0)
    ).filter(models.ProductionBatch.order_id == order.id).scalar()
    # قيمة المنتجات الثانوية خُصمت من WIP بقيد مستقل — تُحسب هنا حتى لا يرحّلها الانحراف مرتين
    # (بالمجموع في بايثون: SQLite يخزن Numeric كنص وحاصل ضرب SQL بين نصين غير موثوق)
    bp_rows = db.query(models.ProductionByProduct).filter(models.ProductionByProduct.order_id == order.id).all()
    # القيمة المخصومة فعلاً من WIP: value_applied إن سُجلت (الجديد) وإلا qty×unit_value (القديم) —
    # تطابق قيد الائتمان min(bp_value, batch_cost) بدل طرح القيمة الكاملة (تدقيق 2026-11-18)
    bp_total = sum(
        (dec(r.value_applied) if r.value_applied is not None else dec(r.qty) * dec(r.unit_value) for r in bp_rows),
        Decimal("0"),
    )
    return (_total_cost(order) - dec(batches_total) - dec(order.scrap_cost) - bp_total).quantize(Decimal("0.01"))


def _post_variance(db: Session, po: models.ProductionOrder, user: models.User, amount: Decimal, description: str) -> None:
    """ترحيل فروق التصنيع: موجب = مدين مصاريف متنوعة/دائن WIP، سالب = عكسه."""
    if amount == 0:
        return
    company_id = db.info["company_id"]
    wip_acc, _inventory_acc, _scrap_acc, variance_acc = _mfg_accounts(db, company_id)
    AccountingEngine.create_entry(
        db=db,
        company_id=company_id,
        user_id=user.id,
        description=description,
        items=_stamped(
            (
                [
                    {"account_id": variance_acc, "debit": amount, "credit": 0},
                    {"account_id": wip_acc, "debit": 0, "credit": amount},
                ] if amount > 0 else
                [
                    {"account_id": wip_acc, "debit": -amount, "credit": 0},
                    {"account_id": variance_acc, "debit": 0, "credit": -amount},
                ]
            ),
            po,
        ),
        reference=po.code,
    )


def _finalize_wip(db: Session, po: models.ProductionOrder, user: models.User, reason: str) -> None:
    """تصفير WIP عند الاكتمال/الإغلاق — مع معالجة تكلفة الأبناء المتأخرة (تدقيق 2026-11-19).

    ثغرة التوقيت: دفعة الأب سُعّرت قبل أن يُنتج ابنها الفرعي فلم تمتصّ تكلفة المجموعة؛
    شِحن الابن لاحقًا ترك رصيدًا في WIP كان يُرمى كاملًا في العلاف بينما تكلفة الناتج
    على الرف ناقصة. المعالجة: إن كان للأمر أوامر فرعية والفرق موجبًا، نصيب الوحدات
    الموجودة على الرف من دفعات هذا الأمر يُعاد تقييمه لمخزون الناتج (Dr مخزون / Cr WIP)
    ويرتفع cost_price للمنتج، والباقي فقط يُرحّل فروقًا. بلا أبناء أو بفرق سالب:
    السلوك القديم كما هو (الفرق كله فروق تصنيع).
    """
    residual = _wip_residual(db, po)
    if residual == 0:
        return
    company_id = db.info["company_id"]
    has_children = db.query(models.ProductionOrder.id).filter(
        models.ProductionOrder.parent_order_id == po.id,
        models.ProductionOrder.company_id == company_id,
    ).first() is not None
    revalued = Decimal("0")
    on_hand = Decimal("0")
    if has_children and residual > 0 and dec(po.qty_produced) > 0:
        on_hand = dec(db.query(func.coalesce(func.sum(models.StockLot.qty_remaining), 0)).filter(
            models.StockLot.company_id == company_id,
            models.StockLot.source == "production",
            models.StockLot.reference == po.code,
        ).scalar())
        if on_hand > 0:
            late_unit = (residual / dec(po.qty_produced)).quantize(Decimal("0.0001"))
            revalued = min((late_unit * on_hand).quantize(Decimal("0.01")), residual)
        if revalued > 0:
            product = db.query(models.Product).filter(models.Product.id == po.product_id).with_for_update().first()
            wip_acc, inventory_acc, _s, _v = _mfg_accounts(db, company_id)
            AccountingEngine.create_entry(
                db=db,
                company_id=company_id,
                user_id=user.id,
                description=f"Production Order {po.code}: إعادة تقييم ناتج (تكلفة أبناء متأخرة)",
                items=_stamped(
                    [
                        {"account_id": inventory_acc, "debit": revalued, "credit": 0},
                        {"account_id": wip_acc, "debit": 0, "credit": revalued},
                    ],
                    po,
                ),
                reference=po.code,
            )
            if product is not None and dec(product.quantity) > 0:
                product.cost_price = ((dec(product.quantity) * dec(product.cost_price) + revalued) / dec(product.quantity)).quantize(Decimal("0.01"))  # type: ignore
            audit(db, user, "update", "production_order", po,
                  f"إعادة تقييم {revalued} على {q3(on_hand)} وحدة على الرف — تكلفة أبناء وصلت بعد تسعير الدفعات")
            residual = (residual - revalued).quantize(Decimal("0.01"))
    if residual != 0:
        _post_variance(db, po, user, residual, reason)


def _check_warehouse_access(db: Session, user: models.User, *warehouse_ids: int) -> None:
    """منع الصرف/الإنتاج من مخازن خارج نطاق صلاحيات المستخدم (المديرون لهم كل المخازن)."""
    allowed = db.info.get("warehouse_ids") or ()
    if not allowed:
        return  # لا قيود مخازن مضبوطة لهذا المستخدم
    for wid in warehouse_ids:
        if wid and wid not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "لا تملك صلاحية على مخزن هذا الأمر")


COST_ACCOUNT = {"labor": "2140", "overhead": "2120"}  # رواتب مستحقة / مصاريف مستحقة
COST_LABEL = {"labor": "أجور تشغيل", "overhead": "أعباء غير مباشرة", "subcontract": "تكلفة تصنيع خارجي"}
