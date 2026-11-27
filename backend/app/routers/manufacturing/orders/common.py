"""أوامر التصنيع: الصرف، الإنتاج، الدفعات، الانحرافات، التكلفة — مقسّم من manufacturing.py (تدقيق 2026-11-20)."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
import os

from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .... import models, schemas, stock
from ....accounting import AccountingEngine, link_party_coa, local_today, seed_default_coa
from ....audit import audit
from ....codegen import unique_code
from ....database import get_db
from ....deps import get_current_user, require_manager
from ....pagination import paginate
from ....stock import available as stock_available
from ....stock import dec, move_stock, q3

from ..shared import (
    _account_id_by_code,
    _mfg_accounts,
    _stamped,
    _locked_po_or_404,
    _bom_out,
    db_byproducts,
    _po_out,
    _po_full_out,
    _consumptions_out,
    _bom_window_query,
    _active_bom,
    _snapshot_operations,
    _snapshot_items,
    _validate_bom_operations,
    _materials_cost,
    _costs_total,
    _total_cost,
    _wip_residual,
    _post_variance,
    _finalize_wip,
    _check_warehouse_access,
    WIP_CODE,
    INVENTORY_CODE,
    VARIANCE_CODE,
    SCRAP_CODE,
    COST_ACCOUNT,
    COST_LABEL,
)

production_orders = APIRouter(prefix="/production-orders", tags=["manufacturing"], dependencies=[Depends(get_current_user)])


def _requirements_for(db: Session, po: models.ProductionOrder, only_seq: Optional[int] = None, qty_override: Optional[Decimal] = None):
    """احسب متطلبات الصرف من نسخة البنود المثبتة على الأمر (snapshot) — أو من القائمة نفسها للأوامر القديمة.

    (الكمية لكل وحدة × (1 + الفاقد)) × المخطط / كمية الناتج — عشري دقيق.
    only_seq: صرف مكوّنات مرحلة محددة فقط (الصرف المرحلي)؛ None = الصرف المجمّع التقليدي
    (يتخطى المكوّنات المرتبطة بمراحل — تلك تُصرف من endpoint المرحلة). المكوّن الذي له قائمة
    مواد مفعّلة يُستثنى دائمًا (يُنتج عبر أمر تصنيع فرعي).
    qty_override: كمية بديلة عن qty_planned — لوضع backflush (صرف على حجم الإنتاج الفعلي).
    """
    bom = po.bom
    if bom is None:
        raise HTTPException(422, "أمر التصنيع بدون قائمة مواد")
    # الأوامر التي أُنشئت قبل الـ snapshot تعود لبنود القائمة مباشرة
    items = list(po.item_snapshots) if po.item_snapshots else list(bom.items)
    output_qty = max(dec(bom.output_qty), Decimal("1"))
    qty_base = q3(qty_override) if qty_override is not None else dec(po.qty_planned)
    requirements = []
    total_cost = Decimal("0")
    for item in sorted(items, key=lambda it: it.id):
        if item.component_id == po.product_id:
            raise HTTPException(422, "المنتج النهائي لا يمكن أن يكون مكوّنًا في قائمته")
        if only_seq is None and item.operation_seq is not None:
            continue  # مكوّن مرحلي — يُصرف من صرف مرحلته
        if only_seq is not None and item.operation_seq != only_seq:
            continue
        required = q3(dec(item.qty_per_output) * (1 + dec(item.scrap_pct) / 100) * qty_base / output_qty)
        if required <= 0:
            required = q3("0.001")
        component = db.get(models.Product, item.component_id)
        if component is None or component.company_id != db.info["company_id"]:
            raise HTTPException(422, f"المكوّن {item.component_id} غير موجود")
        unit_cost = dec(component.cost_price)
        has_own_bom = db.query(models.Bom).filter(
            models.Bom.company_id == db.info["company_id"],
            models.Bom.product_id == component.id,
            models.Bom.is_active.is_(True),
        ).first() is not None
        if not has_own_bom:
            total_cost += required * unit_cost
        requirements.append((component, required, unit_cost, has_own_bom))
    return requirements, total_cost


def _allocate_lots(db: Session, company_id: int, warehouse_id: int, product_id: int, qty: Decimal, *, block_expired: bool = True) -> list:
    """تخصيص صرف الخامة من اللوطات FIFO (الأقرب انتهاءً ثم الأقدم أولًا).

    إن لم يكن للخامة أي لوط متبقٍ في المخزن → صرف غير مرتبط بلوط (مخزون قديم قبل تبنّي اللوطات).
    وإن وُجدت لوطات ورصيدها لا يكفي → 409 حتى يُستلم ما يكفي بلوطات.
    block_expired (الافتراضي) يمنع اللوطات المنتهية الصلاحية من الدخول للإنتاج —
    وإن كانت الوحيدة المتاحة يُرفض الصرف برسالة واضحة بدل تفضيلها بالFEFO.
    اللوطات تُقفل (FOR UPDATE) — إصداران متزامنان لا يبالغان بخصم نفس اللوط (تدقيق 2026-11-18:
    كان غائبًا خلافًا لمسار البيع في stock.consume_lots).
    """
    lots = (
        db.query(models.StockLot)
        .filter(
            models.StockLot.company_id == company_id,
            models.StockLot.product_id == product_id,
            models.StockLot.warehouse_id == warehouse_id,
            models.StockLot.qty_remaining > 0,
        )
        .order_by(models.StockLot.expiry_date.asc().nullslast(), models.StockLot.created_at.asc(), models.StockLot.id.asc())
        .with_for_update()
        .all()
    )
    if not lots:
        return []
    remaining = Decimal(str(qty))
    allocations: list = []
    expired_skipped: list = []
    today = local_today()
    for lot in lots:
        if remaining <= 0:
            break
        # حجب اللوطات المنتهية الصلاحية عن صرف الإنتاج (تدقيق 2026-11-19: كان FEFO يفضّلها!)
        if block_expired and lot.expiry_date is not None and lot.expiry_date < today:
            expired_skipped.append(lot)
            continue
        take = min(Decimal(str(lot.qty_remaining)), remaining)
        lot.qty_remaining = Decimal(str(lot.qty_remaining)) - take  # type: ignore
        allocations.append((lot.id, take))
        remaining -= take
    if remaining > 0:
        if expired_skipped:
            codes = "، ".join(str(l.lot_code) for l in expired_skipped if Decimal(str(l.qty_remaining)) > 0)
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"المتاح من المكوّن #{product_id} لوطات منتهية الصلاحية فقط ({codes}) — ممنوع صرفها للإنتاج؛ استلم رصيدًا صالحًا أولًا",
            )
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"رصيد اللوطات لا يكفي للمكوّن #{product_id} — المتاح باللوطات {qty - remaining} والمطلوب {qty}",
        )
    return allocations


def _record_consumption(db: Session, company_id: int, order_id: int, component_id: int, qty: Decimal, unit_cost: Decimal) -> None:
    """سطر استهلاك مع upsert: القيد الفريد (أمر، مكوّن) يمنع صفين — الدفعات اللاحقة
    تُراكم على الصف القائم بمتوسط مرجح للتكلفة بدل IntegrityError 500 (تدقيق 2026-11-19)."""
    row = db.query(models.ProductionConsumption).filter(
        models.ProductionConsumption.order_id == order_id,
        models.ProductionConsumption.component_id == component_id,
    ).first()
    if row is None:
        db.add(models.ProductionConsumption(
            company_id=company_id,
            order_id=order_id,
            component_id=component_id,
            qty=qty,
            unit_cost=unit_cost,
        ))
        return
    old_qty, old_cost = dec(row.qty), dec(row.unit_cost)
    new_qty = old_qty + qty
    blended = ((old_qty * old_cost + qty * unit_cost) / new_qty).quantize(Decimal("0.0001")) if new_qty > 0 else unit_cost
    row.qty = new_qty  # type: ignore[assignment]
    row.unit_cost = blended  # type: ignore[assignment]


def _issue_requirements(db: Session, po: models.ProductionOrder, requirements, wip_acc: int, inventory_acc: int, user: models.User, label: str):
    """صرف المتطلبات من المخزن (أقفال المنتجات بترتيب ثابت لمنع deadlock) + سطور الاستهلاك + قيد WIP."""
    company_id = db.info["company_id"]
    movable = [(component, required, unit_cost) for component, required, unit_cost, has_own_bom in requirements if not has_own_bom]

    def _choose_source(component: models.Product, required: Decimal) -> tuple:
        """الخامة الفعلية للصرف: الأساسية إن كفت، وإلا البديل المعرّف على بند القائمة إن توفر."""
        item = db.query(models.BomItem).filter(
            models.BomItem.bom_id == po.bom_id, models.BomItem.component_id == component.id
        ).first()
        if item is not None and item.substitute_product_id:
            sub = db.get(models.Product, item.substitute_product_id)
            if sub is not None and sub.company_id == company_id:
                primary_avail = stock_available(db, component.id, po.raw_warehouse_id)
                if primary_avail < required:
                    sub_avail = stock_available(db, sub.id, po.raw_warehouse_id)
                    if sub_avail >= required:
                        return sub, dec(sub.cost_price)
        return component, None

    # قرار البديل قبل الأقفال (all-or-nothing على المصدر المختار)
    chosen: list = []
    for component, required, unit_cost in movable:
        actual, actual_cost = _choose_source(component, required)
        chosen.append((component, actual, required, actual_cost if actual_cost is not None else unit_cost))
    substitutions = [
        {"component_id": comp.id, "component_name": comp.name, "substitute_id": act.id, "substitute_name": act.name, "qty": q3(req)}
        for comp, act, req, _uc in chosen if act.id != comp.id
    ]
    if substitutions:
        audit(db, user, "update", "production_order", po,
              "صرف بخامة بديلة: " + "، ".join(f"{s['component_name']} ← {s['substitute_name']} ({s['qty']})" for s in substitutions))

    # بوابة الجودة: لوطات الشراء المعلقة QC تمنع الصرف للإنتاج (نفس سياسة البيع) — تدقيق 2026-11-18
    for component, actual, required, _uc in chosen:
        stock.assert_no_pending_qc_lots(db, company_id, actual, po.raw_warehouse_id, required)

    locked: dict = {}
    for pid in sorted({act.id for _c, act, _r, _u in chosen}):
        row = db.query(models.Product).filter(models.Product.id == pid).with_for_update().first()
        if row is None:
            raise HTTPException(422, f"المكوّن {pid} غير موجود")
        locked[pid] = row
    # صرف كل الخامات مرة واحدة (all-or-nothing): move_stock يرفع 409 عند نقص أي خامة
    for component, actual, required, _unit_cost in chosen:
        reason = "production_issue_substitute" if actual.id != component.id else "production_issue"
        move_stock(db, locked[actual.id], po.raw_warehouse_id, -required, reason, reference=po.code)
    for component, actual, required, unit_cost in chosen:
        _record_consumption(db, company_id, po.id, actual.id, required, unit_cost)
    # تخصيص اللوطات FIFO — يوثّق أي لوط استُهلك لأي مكوّن (التتبع العكسي)
    for component, actual, required, _unit_cost in chosen:
        for lot_id, lot_qty in _allocate_lots(db, company_id, po.raw_warehouse_id, actual.id, required):
            db.add(models.ConsumptionLot(
                company_id=company_id,  # type: ignore
                order_id=po.id,  # type: ignore
                component_id=actual.id,  # type: ignore
                lot_id=lot_id,  # type: ignore
                qty=lot_qty,  # type: ignore
            ))
    total_cost = sum((required * unit_cost for _c, _a, required, unit_cost in chosen), Decimal("0"))
    if total_cost > 0:
        AccountingEngine.create_entry(
            db=db,
            company_id=company_id,
            user_id=user.id,
            description=f"Production Order {po.code}: صرف خامات{label}",
            items=_stamped(
                [
                    {"account_id": wip_acc, "debit": total_cost, "credit": 0},
                    {"account_id": inventory_acc, "debit": 0, "credit": total_cost},
                ],
                po,
            ),
            reference=po.code,
        )
    return total_cost


# ---------------- عهدة التصنيع لدى الغير ----------------
def _consumed_qty_by_component(db: Session, po: models.ProductionOrder) -> dict:
    """الكمية المصروفة فعليًا لكل مكوّن في الأمر — من حركات الصرف (بلوطات أو بدون)."""
    totals: dict = {}
    for m in db.query(models.StockMovement).filter(
        models.StockMovement.reason == "production_issue",
        models.StockMovement.reference == po.code,
        models.StockMovement.change < 0,
    ).all():
        totals[m.product_id] = totals.get(m.product_id, Decimal("0")) + dec(-m.change)
    return totals


def _create_child_orders_for(db: Session, po: models.ProductionOrder, requirements, user: models.User) -> list:
    """أوامر فرعية آلية لمكوّنات لها قائمة مواد مفعّلة (تدقيق 2026-11-19).

    مشترك بين الصرف المجمّع والمرحلي — قبل الإصلاح كان الصرف المرحلي يتجاهل مكوّنات
    المرحلة ذات BOM بصمت فتسقط تكلفة المجموعة من WIP الأب. المخرجات تُحمّل على WIP
    الأب آليًا عند إنتاج الابن (حلقة التكلفة في produce_batch).
    """
    company_id = db.info["company_id"]
    children_created = []
    for component, required, _unit_cost, has_own_bom in requirements:
        if not has_own_bom:
            continue
        child_bom = db.query(models.Bom).filter(
            models.Bom.company_id == company_id,
            models.Bom.product_id == component.id,
            models.Bom.is_active.is_(True),
        ).first()
        child_code = unique_code(db, models.ProductionOrder, company_id, component.name, "MO", max_length=50)
        child = models.ProductionOrder(
            company_id=company_id,  # type: ignore
            code=child_code,  # type: ignore
            product_id=component.id,  # type: ignore
            bom_id=child_bom.id,  # type: ignore
            qty_planned=required,  # type: ignore
            status="draft",  # type: ignore
            raw_warehouse_id=po.raw_warehouse_id,  # type: ignore
            output_warehouse_id=po.raw_warehouse_id,  # type: ignore
            parent_order_id=po.id,  # type: ignore
            notes=f"أمر فرعي تلقائي من {po.code} — تشغيلة مكوّن {component.name}",  # type: ignore
            created_by=user.id,  # type: ignore
        )
        db.add(child)
        db.flush()
        _snapshot_operations(db, company_id, child, child_bom)
        children_created.append(child.code)
        audit(db, user, "create", "production_order", child, f"أمر فرعي تلقائي من {po.code} — {component.name} × {q3(required)}")
    return children_created
