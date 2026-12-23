"""تخطيط احتياجات المواد (MRP) الكلي والزمني — مقسّم من manufacturing.py (تدقيق 2026-11-20)."""

from collections import defaultdict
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

from .shared import (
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

mrp = APIRouter(prefix="/mrp", tags=["manufacturing"], dependencies=[Depends(get_current_user)])

# ==== تخطيط احتياجات المواد (MRP): طلب مؤكد − متاح → تفجير قوائم المواد → مقترحات إنتاج/شراء ====
@mrp.get("", response_model=schemas.MrpReport)
def mrp_plan(
    include_draft_purchases: bool = False,
    include_safety: bool = False,
    demand: str = Query("confirmed", pattern="^(confirmed|draft|all)$",
                        description="أساس الطلب المعلن: confirmed (مؤكدة غير مسلّمة) / draft (مسودات) / all (كل الطلب المفتوح)"),
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    """الطلب = الكميات غير المسلّمة من أوامر البيع المؤكدة (الافتراضي) — أو المسودات أو
    كل الطلب المفتوح ببارامتر demand. النقص الصافي يُفجَّر عبر قوائم المواد (BOM) متعدد
    المستويات حتى عمق 6 مع حماية من الدوران — صنف له BOM ⇒ مقترح إنتاج، غير ذلك ⇒ مقترح شراء للمورد.
    أساس الطلب يعود معلنًا في demand_basis ليكون التقرير موحّد التفسير مع /mrp/aggregate."""
    company_id = db.info["company_id"]
    MAX_LEVEL = 6

    sale, item = models.SalesOrder, models.SalesOrderItem
    states = ["draft", "confirmed"] if demand == "all" else [demand]
    demand_map = defaultdict(float)
    for wh, pid, state, qty, delivered in (
        db.query(sale.warehouse_id, item.product_id, sale.status, item.quantity, item.delivered_quantity)
        .join(sale, sale.id == item.order_id)
        .filter(sale.company_id == company_id, sale.status.in_(states))
    ):
        demand_map[wh, pid] += max(0, float(qty) - (float(delivered or 0) if state == "confirmed" else 0))
    warehouses = {w.id: w for w in db.query(models.Warehouse).filter_by(company_id=company_id)}
    balances = defaultdict(float)
    minimum = {}
    for st in db.query(models.ProductStock).filter_by(company_id=company_id):
        balances[st.warehouse_id, st.product_id] = float(st.quantity)
        if st.min_level is not None:
            minimum[st.warehouse_id, st.product_id] = float(st.min_level)
    transfer, line = models.StockTransfer, models.StockTransferItem
    for wh, pid, qty in (db.query(transfer.from_warehouse_id, line.product_id, line.quantity)
                         .join(transfer, transfer.id == line.transfer_id)
                         .filter(transfer.company_id == company_id, transfer.status == "pending")):
        balances[wh, pid] -= float(qty)
    # Reservations for drafts already counted as demand must not be deducted twice.
    if demand == "confirmed":
        for hold in db.query(models.StockReservation).filter_by(company_id=company_id):
            balances[hold.warehouse_id, hold.product_id] -= float(hold.quantity)
    purchase, part = models.PurchaseOrder, models.PurchaseOrderItem
    incoming, drafts = defaultdict(float), defaultdict(float)
    for wh, pid, state, qty, received in (
        db.query(purchase.warehouse_id, part.product_id, purchase.status, part.quantity, part.received_quantity)
        .join(purchase, purchase.id == part.order_id)
        .filter(purchase.company_id == company_id, purchase.status.in_(["draft", "partial"]))
    ):
        target = drafts if state == "draft" else incoming
        target[wh, pid] += max(0, float(qty) - float(received or 0))

    # 2) الأصناف النشطة: المتاح + حد الطلب + المورد
    sup_names = {s.id: s.name for s in db.query(models.Supplier).filter(models.Supplier.company_id == company_id).all()}
    prods = db.query(models.Product).filter(models.Product.company_id == company_id, models.Product.is_active.is_(True)).all()
    info = {
        p.id: {
            "sku": p.sku,
            "name": p.name,
            "on_hand": float(p.quantity or 0),
            "reorder": float(p.reorder_level or 0),
            "supplier_id": p.supplier_id,
        }
        for p in prods
    }

    # 3) قوائم المواد النشطة (أحدث إصدار لكل منتج) + مكوناتها
    boms = (
        db.query(models.Bom)
        .filter(models.Bom.company_id == company_id, models.Bom.is_active.is_(True))
        .order_by(models.Bom.id.desc())
        .all()
    )
    bom_by_product: dict[int, models.Bom] = {}
    for b in boms:
        bom_by_product.setdefault(b.product_id, b)
    bom_items: dict[int, list[models.BomItem]] = {}
    if bom_by_product:
        for it in (
            db.query(models.BomItem)
            .filter(models.BomItem.company_id == company_id, models.BomItem.bom_id.in_([b.id for b in bom_by_product.values()]))
            .all()
        ):
            bom_items.setdefault(it.bom_id, []).append(it)

    # Plan twice. Protect each site's own direct and component demand before allocating surplus.
    def calculate(surplus):
        remaining = {k: max(0, v) for k, v in balances.items()}
        supply = incoming.copy()
        if include_draft_purchases:
            for key, qty in drafts.items():
                supply[key] += qty
        rows = {}
        requirements = defaultdict(float)

        def process(wh, pid, gross, level, path):
            if level > MAX_LEVEL or pid in path or pid not in info or gross <= 0:
                return
            key = wh, pid
            requirements[key] += gross
            rec = info[pid]
            available = remaining.get(key, 0)
            remaining[key] = max(0, available - gross)
            shortage = max(0, gross - available)
            used = min(shortage, supply[key])
            supply[key] -= used
            shortage -= used
            row_key = wh, pid, level
            if row_key not in rows:
                rows[row_key] = schemas.MrpRow(
                    product_id=pid, sku=rec["sku"], name=rec["name"], level=level,
                    warehouse_id=wh, warehouse_name=warehouses[wh].name, company_stock=rec["on_hand"],
                    on_hand=round(available, 3), gross=0, net=0, suggested_qty=0, action="none",
                    incoming=round(incoming[key], 3), draft_purchases=round(drafts[key], 3))
            row = rows[row_key]
            row.gross = round(row.gross + gross, 3)
            row.local_shortage = round(row.local_shortage + used + shortage, 3)
            row.incoming_used = round(row.incoming_used + used, 3)
            for source in surplus.get(pid, {}):
                if shortage <= 0 or source == wh:
                    continue
                moved = min(shortage, surplus[pid][source])
                if moved > 0:
                    surplus[pid][source] -= moved
                    shortage -= moved
                    row.transfers.append(schemas.MrpTransfer(warehouse_id=source,
                        warehouse_name=warehouses[source].name, quantity=round(moved, 3)))
            net = round(shortage, 3)
            row.net = row.suggested_qty = round(row.net + net, 3)
            bom = bom_by_product.get(pid)
            if row.net:
                row.action = "produce" if bom else "purchase"
                if bom:
                    row.bom_id = bom.id
                else:
                    row.supplier_id = rec["supplier_id"]
                    row.supplier_name = sup_names.get(rec["supplier_id"])
            elif row.transfers:
                row.action = "transfer"
            if net > 0 and bom:
                for it in bom_items.get(bom.id, []):
                    qty = net / float(bom.output_qty or 1) * float(it.qty_per_output)
                    process(wh, it.component_id, qty * (1 + float(it.scrap_pct or 0) / 100), level + 1, path | {pid})

        for (wh, pid), gross in sorted(demand_map.items()):
            if gross > 0 and pid in info:
                floor = minimum.get((wh, pid), info[pid]["reorder"]) if include_safety else 0
                process(wh, pid, gross + floor, 0, frozenset())
        return list(rows.values()), requirements

    _, local = calculate({})
    surplus = defaultdict(dict)
    for key, qty in sorted(balances.items()):
        wh, pid = key
        site = warehouses.get(wh)
        if not site or not site.is_active or site.is_transit or pid not in info:
            continue
        floor = minimum.get(key, info[pid]["reorder"]) if include_safety and not demand_map.get(key) else 0
        free = qty - local[key] - floor
        if free > 0:
            surplus[pid][wh] = free
    rows, _ = calculate(surplus)
    rows.sort(key=lambda r: (r.level, -r.net, r.warehouse_id, r.product_id))
    summary = schemas.MrpSummary(
        direct_shortages=sum(1 for r in rows if r.level == 0 and r.net > 0),
        component_shortages=sum(1 for r in rows if r.level > 0 and r.net > 0),
        produce_count=sum(1 for r in rows if r.action == "produce"),
        purchase_count=sum(1 for r in rows if r.action == "purchase"),
    )
    return schemas.MrpReport(generated_at=datetime.now(timezone.utc), include_safety=include_safety, demand_basis=demand, summary=summary, rows=rows)


@mrp.get("/time-phased", response_model=schemas.MrpTimePhasedReport)
def mrp_time_phased(
    horizon_days: int = Query(60, ge=7, le=365, description="أفق التقرير بالأيام من اليوم"),
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    """MRP زمني (المرحلة 1 — خارطة SAP): صافي الاحتياجات مربوط بتواريخ —

    الطلب من أوامر البيع المؤكدة بتاريخ حاجة العميل (`required_date`، الافتراضي اليوم)،
    وترتيب التوريد/الإنتاج = تاريخ الحاجة **− زمن التسليم** لكل صنف، والأرضية
    `min_order_qty` ترفع الكمية المقترحة، والدلاء أسبوعية (بداية الاثنين) للجدولة.
    القيد مع safety في /mrp القديم غير مشمول — التقريران متكاملان: /mrp للفجوة
    الكلية، /mrp/time-phased للجدولة بالتواريخ.
    """
    company_id = db.info["company_id"]
    MAX_LEVEL = 6
    today = local_today()

    # 1) الطلب المؤرخ: أوامر بيع مؤكدة غير مسلّمة — بتاريخ حاجة العميل
    demand_rows = (
        db.query(
            models.SalesOrderItem.product_id,
            models.SalesOrderItem.quantity,
            models.SalesOrderItem.delivered_quantity,
            models.SalesOrder.required_date,
            models.SalesOrder.created_at,
        )
        .join(models.SalesOrder, models.SalesOrder.id == models.SalesOrderItem.order_id)
        .filter(models.SalesOrder.company_id == company_id, models.SalesOrder.status == "confirmed")
        .all()
    )
    demand: dict[tuple[int, date], float] = {}
    for pid, qty, delivered, req_date, created_at in demand_rows:
        pending = float(qty) - float(delivered)
        if pending <= 0:
            continue
        need_by = req_date or (created_at.date() if created_at else today)
        if need_by < today:
            need_by = today  # متأخر عن الأفق → يُجدول اليوم (الأولوية القصوى)
        key = (pid, need_by)
        demand[key] = demand.get(key, 0.0) + pending

    # 2) بيانات الأصناف: متاح + زمن تسليم + أرضية كمية + مورد
    sup_names = {s.id: s.name for s in db.query(models.Supplier).filter(models.Supplier.company_id == company_id).all()}
    prods = db.query(models.Product).filter(models.Product.company_id == company_id, models.Product.is_active.is_(True)).all()
    info = {
        p.id: {
            "sku": p.sku, "name": p.name, "on_hand": float(p.quantity or 0),
            "supplier_id": p.supplier_id, "lead": int(p.lead_time_days or 0),
            "floor": float(p.min_order_qty or 0),
        }
        for p in prods
    }

    # 3) قوائم المواد النشطة
    boms = (
        db.query(models.Bom)
        .filter(models.Bom.company_id == company_id, models.Bom.is_active.is_(True))
        .order_by(models.Bom.id.desc())
        .all()
    )
    bom_by_product: dict[int, models.Bom] = {}
    for b in boms:
        bom_by_product.setdefault(b.product_id, b)
    bom_items: dict[int, list[models.BomItem]] = {}
    if bom_by_product:
        for it in (
            db.query(models.BomItem)
            .filter(models.BomItem.company_id == company_id, models.BomItem.bom_id.in_([b.id for b in bom_by_product.values()]))
            .all()
        ):
            bom_items.setdefault(it.bom_id, []).append(it)

    def _week_start(d: date) -> date:
        return d - timedelta(days=d.weekday())  # بداية الأسبوع (الاثنين)

    # 4) التفجير المؤرخ: صافي بعد المتاح المشترك، بأرضية الكمية، والإزاحة بزمن التسليم
    on_hand = {pid: v["on_hand"] for pid, v in info.items()}
    rows_by_key: dict[tuple[int, date], schemas.MrpTimeBucketRow] = {}

    def process(pid: int, gross: float, need_by: date, level: int, path: frozenset) -> None:
        if level > MAX_LEVEL or pid in path or pid not in info or gross <= 0:
            return
        path = path | {pid}
        rec = info[pid]
        available = on_hand.get(pid, 0.0)
        on_hand[pid] = max(0.0, available - gross)
        net = max(0.0, gross - available)
        # أرضية الكمية ترفع كمية الطلب المرتبة (suggested) — الصافي يظل المتطلب الحقيقي
        sugg = max(net, rec["floor"]) if net > 0 else 0.0
        bom = bom_by_product.get(pid)
        action = "produce" if (sugg > 0 and bom) else ("purchase" if sugg > 0 else "none")
        lead = rec["lead"]
        order_by = need_by - timedelta(days=lead)
        if order_by < today:
            order_by = today  # متأخر عن الأفق → ابدأ اليوم
        week = _week_start(max(order_by, today))
        key = (pid, week)
        existing = rows_by_key.get(key)
        if existing is not None:
            existing.gross = round(existing.gross + gross, 3)
            existing.net = round(existing.net + net, 3)
            # Expand only the extra batches required above the previous weekly floor.
            previous = existing.suggested_qty
            existing.suggested_qty = round(max(existing.net, rec["floor"]), 3) if existing.net > 0 else 0.0
            sugg = max(0.0, existing.suggested_qty - previous)
            if action == "purchase":
                existing.action = "purchase"
                existing.supplier_id = rec["supplier_id"]
                existing.supplier_name = sup_names.get(rec["supplier_id"])
            if action == "produce":
                existing.action = "produce"
                existing.bom_id = bom.id if bom else None
                existing.supplier_id = None
                existing.supplier_name = None
            existing.need_by = min(existing.need_by, need_by)
            existing.order_by = min(existing.order_by, order_by)
        else:
            rows_by_key[key] = schemas.MrpTimeBucketRow(
                product_id=pid, sku=rec["sku"], name=rec["name"], level=level,
                gross=round(gross, 3), on_hand=round(available, 3), net=round(net, 3),
                action=action, suggested_qty=round(sugg, 3),
                need_by=need_by, order_by=order_by, week_start=week,
                lead_time_days=lead,
                supplier_id=rec["supplier_id"] if action == "purchase" else None,
                supplier_name=sup_names.get(rec["supplier_id"]) if (action == "purchase" and rec["supplier_id"]) else None,
                bom_id=bom.id if bom else None,
            )
        if sugg > 0 and bom:
            batches = sugg / float(bom.output_qty or 1)
            for it in bom_items.get(bom.id, []):
                comp_gross = batches * float(it.qty_per_output) * (1 + float(it.scrap_pct or 0) / 100.0)
                comp_need = max(order_by, today)  # المكوّن يُحتاج عند بدء تشغيل الأب
                process(it.component_id, comp_gross, comp_need, level + 1, path)

    for (pid, need_by), gross in sorted(demand.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        process(pid, gross, need_by, 0, frozenset())

    rows = sorted(
        rows_by_key.values(),
        key=lambda r: (r.week_start, r.level, -r.net),
    )
    # الأفق: أسابيع بعد horizon_days من اليوم تُحذف من التقرير (الطلب الأبعد يظل في /mrp الكلي)
    horizon_end = today + timedelta(days=horizon_days)
    rows = [r for r in rows if r.week_start <= horizon_end]
    summary = schemas.MrpSummary(
        direct_shortages=sum(1 for r in rows if r.level == 0 and r.net > 0),
        component_shortages=sum(1 for r in rows if r.level > 0 and r.net > 0),
        produce_count=sum(1 for r in rows if r.action == "produce"),
        purchase_count=sum(1 for r in rows if r.action == "purchase"),
    )
    return schemas.MrpTimePhasedReport(generated_at=datetime.now(timezone.utc), rows=rows, summary=summary)
