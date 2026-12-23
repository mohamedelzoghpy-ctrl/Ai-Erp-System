"""إدارة أوامر التشغيل الأساسية: القوائم، الجدولة، الإنشاء، التفاصيل وملخص التقارير — مقسّم من orders.py (تدقيق 2026-11-21)."""



from ..shared import visible_orders
from .common import (

    Decimal,

    Depends,

    HTTPException,

    List,

    Optional,

    Query,

    Response,

    Session,

    _active_bom,

    _check_warehouse_access,

    _consumptions_out,

    _costs_total,

    _locked_po_or_404,

    _materials_cost,

    _po_full_out,

    _po_out,

    _snapshot_items,

    _snapshot_operations,

    _wip_residual,

    audit,

    date,

    dec,

    func,

    get_current_user,

    get_db,

    models,

    paginate,

    production_orders,

    q3,

    require_manager,

    schemas,

    status,

    timedelta,

    unique_code,

)


# ---------------------------------------------------------------- Production orders
@production_orders.get("", response_model=List[schemas.ProductionOrderOut])
def list_production_orders(
    response: Response,
    product_id: Optional[int] = None,
    status_filter: Optional[str] = Query(None, alias="status", pattern="^(draft|in_progress|completed|cancelled)$"),
    search: Optional[str] = Query(None, max_length=100, description="بحث برقم الأمر أو اسم المنتج"),
    schedulable: bool = False,
    scheduled: Optional[bool] = Query(None, description="حسب وجود تاريخ جدولة — true: مجدولة، false: غير مجدولة"),
    scheduled_from: Optional[date] = Query(None, description="جدولة من تاريخ"),
    scheduled_to: Optional[date] = Query(None, description="جدولة إلى تاريخ"),
    line_id: Optional[int] = Query(None, description="خط إنتاج محدد"),
    sort: Optional[str] = Query(None, pattern="^(priority|recent)$", description="الترتيب: priority (الأعلى أولوية أولًا) أو recent (الافتراضي)"),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    q = visible_orders(db, db.query(models.ProductionOrder)).filter(models.ProductionOrder.company_id == db.info["company_id"])
    if product_id is not None:
        q = q.filter(models.ProductionOrder.product_id == product_id)
    if status_filter:
        q = q.filter(models.ProductionOrder.status == status_filter)
    if schedulable:
        q = q.filter(models.ProductionOrder.status.in_(("draft", "in_progress")))
    if scheduled is True:
        q = q.filter(models.ProductionOrder.scheduled_date.isnot(None))
    elif scheduled is False:
        q = q.filter(models.ProductionOrder.scheduled_date.is_(None))
    if scheduled_from is not None:
        q = q.filter(models.ProductionOrder.scheduled_date >= scheduled_from)
    if scheduled_to is not None:
        q = q.filter(models.ProductionOrder.scheduled_date <= scheduled_to)
    if line_id is not None:
        q = q.filter(models.ProductionOrder.production_line_id == line_id)
    if search and search.strip():
        term = f"%{search.strip()}%"
        q = q.outerjoin(models.Product, models.ProductionOrder.product_id == models.Product.id).filter(
            models.ProductionOrder.code.ilike(term) | models.Product.name.ilike(term)
        )
    if sort == "priority":
        # أولوية الجدولة: 1 أعلى — ثم الأحدث (قوائم التشغيل)
        rows = paginate(q, response, skip, limit, models.ProductionOrder.priority.asc(), models.ProductionOrder.id.desc())
    else:
        rows = paginate(q, response, skip, limit, models.ProductionOrder.id.desc())
    # الدقائق المقدرة لكل أمر (Σ دقائق المراحل × الكمية المخططة) — استعلام واحد بدل N+1.
    ids = [po.id for po in rows]
    minutes_map: dict = {}
    if ids:
        minutes_rows = (
            db.query(
                models.ProductionOrderOperation.order_id,
                func.coalesce(
                    func.sum(models.ProductionOrderOperation.run_minutes_per_unit * models.ProductionOrder.qty_planned), 0
                ).label("total"),
            )
            .join(models.ProductionOrder, models.ProductionOrder.id == models.ProductionOrderOperation.order_id)
            .filter(models.ProductionOrderOperation.order_id.in_(ids))
            .group_by(models.ProductionOrderOperation.order_id)
            .all()
        )
        minutes_map = {oid: float(total or 0) for oid, total in minutes_rows}
    for po in rows:
        po.estimated_minutes = minutes_map.get(po.id, 0.0)  # type: ignore[attr-defined]

    # توفر الخامات للأوامر غير المكتملة — دفعتا استعلام بدل استدعاء لكل أمر (نفس دلالات فحص التوفر الفردي).
    pending = [po for po in rows if po.status in ("draft", "in_progress")]
    pending_ids = [po.id for po in pending]
    items_by_order: dict = {}
    if pending_ids:
        for it in db.query(models.ProductionOrderItem).filter(models.ProductionOrderItem.order_id.in_(pending_ids)).all():
            items_by_order.setdefault(it.order_id, []).append(it)
    stock_rows = []
    if pending:
        wh_ids = {po.raw_warehouse_id for po in pending}
        prod_ids = {it.component_id for oid in pending_ids for it in items_by_order.get(oid, [])}
        if prod_ids:
            stock_rows = (
                db.query(models.ProductStock)
                .filter(models.ProductStock.warehouse_id.in_(wh_ids), models.ProductStock.product_id.in_(prod_ids))
                .all()
            )
    available_map = {(s.warehouse_id, s.product_id): dec(s.quantity) for s in stock_rows}
    for po in pending:
        ok_all = True
        for it in items_by_order.get(po.id, []):
            required = dec(it.qty_per_output) * (1 + dec(it.scrap_pct) / 100) * dec(po.qty_planned)
            have = available_map.get((po.raw_warehouse_id, it.component_id), Decimal("0"))
            if required > have:
                ok_all = False
                break
        po.materials_available = ok_all  # type: ignore[attr-defined]
    return [_po_full_out(po) for po in rows]


@production_orders.put("/{order_id}/schedule", response_model=schemas.ProductionOrderOut)
def schedule_production_order(
    order_id: int,
    payload: schemas.ProductionScheduleIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """جدولة أمر تصنيع: تاريخ التشغيل + خط الإنتاج — أساس لوحة الجدولة الأسبوعية."""
    # Same lock order as the automatic planner, including simultaneous approvals.
    db.query(models.Company.id).filter_by(id=db.info["company_id"]).with_for_update().one()
    po = _locked_po_or_404(db, order_id)
    if po.status in ("completed", "cancelled"):
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن جدولة أمر مكتمل أو ملغى")
    if payload.production_line_id is not None:
        line = db.get(models.ProductionLine, payload.production_line_id)
        if line is None or line.company_id != db.info["company_id"]:
            raise HTTPException(422, "خط الإنتاج غير موجود")
    if po.shift_plan and payload.scheduled_date is not None:
        raise HTTPException(409, "ألغِ الجدولة الآلية أولًا قبل تغيير الموعد")
    if po.shift_plan and po.status != "draft":
        raise HTTPException(409, "لا يمكن إلغاء ورديات أمر بدأ تنفيذه")
    if payload.scheduled_date:
        centers = {op.work_center_id for op in po.operations if op.work_center_id}
        day = payload.scheduled_date.isoformat()
        order = models.ProductionOrder
        reservations = db.query(order.production_line_id, order.shift_plan).filter(
            order.company_id == db.info["company_id"], order.id != po.id,
            order.status.in_(("draft", "in_progress")), order.shift_plan.isnot(None),
            order.scheduled_date <= payload.scheduled_date)
        for line_id, slots in reservations:
            same_line = line_id is not None and line_id == payload.production_line_id
            for slot in slots or []:
                if (same_line or slot["center_id"] in centers) and (
                    slot["start"][:10] <= day and slot["end"][:16] > day + "T00:00"
                ):
                    raise HTTPException(409, "الخط أو الماكينة محجوز في وردية معتمدة بهذا اليوم")
    if po.shift_plan:
        payload.production_line_id = po.shift_plan[0].get("original_line_id")
        po.shift_plan = None
    po.scheduled_date = payload.scheduled_date  # type: ignore
    po.production_line_id = payload.production_line_id  # type: ignore
    audit(
        db, user, "update", "production_schedule", po,
        f"جدولة {po.code}: {payload.scheduled_date.isoformat() if payload.scheduled_date else 'بلا تاريخ'} · خط {payload.production_line_id or '—'}",
    )
    db.commit()
    db.refresh(po)
    _consumptions_out(po)
    return _po_out(po)


@production_orders.post("", response_model=schemas.ProductionOrderOut, status_code=status.HTTP_201_CREATED)
def create_production_order(
    payload: schemas.ProductionOrderCreate,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    company_id = db.info["company_id"]
    product = db.get(models.Product, payload.product_id)
    if product is None or product.company_id != company_id:
        raise HTTPException(422, "المنتج النهائي غير موجود")
    raw_wh = db.get(models.Warehouse, payload.raw_warehouse_id)
    if raw_wh is None or raw_wh.company_id != company_id:
        raise HTTPException(422, "مخزن الخامات غير موجود")
    out_wh = db.get(models.Warehouse, payload.output_warehouse_id)
    if out_wh is None or out_wh.company_id != company_id:
        raise HTTPException(422, "مخزن المنتج التام غير موجود")
    subcontractor = None
    if payload.subcontractor_id is not None:
        subcontractor = db.get(models.Supplier, payload.subcontractor_id)
        if subcontractor is None or subcontractor.company_id != company_id:
            raise HTTPException(422, "مورد التصنيع الخارجي غير موجود")
    if payload.production_line_id is not None:
        line = db.get(models.ProductionLine, payload.production_line_id)
        if line is None or line.company_id != company_id:
            raise HTTPException(422, "خط الإنتاج غير موجود")
    if payload.sales_order_id is not None:
        so = db.get(models.SalesOrder, payload.sales_order_id)
        if so is None or so.company_id != company_id:
            raise HTTPException(422, "أمر البيع المربوط غير موجود")
    cost_center_id = None
    if payload.cost_center_id is not None:
        cc = db.get(models.CostCenter, payload.cost_center_id)
        if cc is None or cc.company_id != company_id:
            raise HTTPException(422, "مركز التكلفة غير موجود في هذه الشركة")
        cost_center_id = cc.id

    bom = _active_bom(db, company_id, payload.product_id)
    if payload.bom_id is not None and payload.bom_id != bom.id:
        raise HTTPException(422, "قائمة المواد المختارة ليست القائمة المفعّلة لهذا المنتج")
    _check_warehouse_access(db, user, payload.raw_warehouse_id, payload.output_warehouse_id)

    code = unique_code(db, models.ProductionOrder, company_id, product.name, "MO", max_length=50)
    po = models.ProductionOrder(
        company_id=company_id,  # type: ignore
        code=code,  # type: ignore
        product_id=payload.product_id,  # type: ignore
        bom_id=bom.id,  # type: ignore
        qty_planned=q3(payload.qty_planned),  # type: ignore
        status="draft",  # type: ignore
        raw_warehouse_id=payload.raw_warehouse_id,  # type: ignore
        output_warehouse_id=payload.output_warehouse_id,  # type: ignore
        subcontractor_id=payload.subcontractor_id,  # type: ignore
        production_line_id=payload.production_line_id,  # type: ignore
        sales_order_id=payload.sales_order_id,  # type: ignore
        cost_center_id=cost_center_id,  # type: ignore
        priority=payload.priority,  # type: ignore
        scheduled_date=payload.scheduled_date,  # type: ignore
        notes=payload.notes,  # type: ignore
        created_by=user.id,  # type: ignore
    )
    db.add(po)
    db.flush()
    _snapshot_operations(db, company_id, po, bom)
    po.std_unit_cost = _snapshot_items(db, company_id, po, bom)  # type: ignore
    db.commit()
    db.refresh(po)
    audit(db, user, "create", "production_order", po, f"{code} · {product.name} · {q3(payload.qty_planned)}")
    return _po_out(po)


@production_orders.get("/{order_id}", response_model=schemas.ProductionOrderOut)
def get_production_order(order_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    po = visible_orders(db, db.query(models.ProductionOrder)).filter_by(id=order_id).first()
    if po is None or po.company_id != db.info["company_id"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Production order {order_id} not found")
    po.batches  # load
    po.children = visible_orders(db, db.query(models.ProductionOrder)).filter(
        models.ProductionOrder.company_id == db.info["company_id"],
        models.ProductionOrder.parent_order_id == po.id,
    ).order_by(models.ProductionOrder.id).all()
    for child in po.children:
        _po_out(child)
    return _po_full_out(po)


@production_orders.get("/reports/summary", response_model=schemas.ManufacturingReportOut)
def manufacturing_report(
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    """تقرير التصنيع: الأوامر المكتملة في الفترة بتكاليفها الفعلية وانحرافاتها + إجمالي الإنتاج لكل منتج."""
    company_id = db.info["company_id"]
    q = visible_orders(db, db.query(models.ProductionOrder)).filter(
        models.ProductionOrder.company_id == company_id,
        models.ProductionOrder.status == "completed",
    )
    if date_from:
        q = q.filter(models.ProductionOrder.completed_at >= date_from)
    if date_to:
        # completed_at يمتد لآخر الليلة عند تصفية بيوم واحد
        q = q.filter(models.ProductionOrder.completed_at < date_to + timedelta(days=1))
    rows = q.order_by(models.ProductionOrder.completed_at).all()

    lines = []
    total_materials = Decimal("0")
    total_costs = Decimal("0")
    total = Decimal("0")
    total_variance = Decimal("0")
    total_variance_std = Decimal("0")
    total_qty = 0
    by_product: dict = {}
    for po in rows:
        materials = _materials_cost(po)
        costs = _costs_total(po)
        total_o = materials + costs
        planned = dec(po.qty_planned)
        unit_cost = (total_o / planned) if planned else Decimal("0")
        # الانحراف المُرحَّل فعليًا = رصيد WIP المتبقي (متسق مع قيود الإغلاق — يشمل الهالك)
        variance = _wip_residual(db, po)
        std_unit = dec(po.std_unit_cost) if po.std_unit_cost is not None else None
        std_total = (std_unit * dec(po.qty_produced)).quantize(Decimal("0.01")) if std_unit is not None else None
        variance_std = (total_o - std_total).quantize(Decimal("0.01")) if std_total is not None else None
        if variance_std is not None:
            total_variance_std += variance_std
        total_materials += materials
        total_costs += costs
        total += total_o
        total_variance += variance
        total_qty = dec(total_qty) + dec(po.qty_produced)
        key = po.product_id
        entry = by_product.setdefault(key, {
            "product_id": po.product_id, "product_name": po.product.name if po.product else None,
            "orders": 0, "qty_produced": Decimal("0"), "total": Decimal("0"),
        })
        entry["orders"] += 1
        entry["qty_produced"] = dec(entry["qty_produced"]) + dec(po.qty_produced)
        entry["total"] += total_o
        lines.append(schemas.ManufacturingReportLine(
            order_id=po.id, code=po.code,
            product_name=po.product.name if po.product else None,
            qty_planned=float(po.qty_planned), qty_produced=float(po.qty_produced or 0),
            materials=materials, costs=costs, total=total_o, unit_cost=unit_cost, variance=variance,
            std_unit_cost=std_unit, std_total=std_total, variance_std=variance_std,
        ))
    by_product_list = [
        schemas.ManufacturingByProduct(**v) for _, v in sorted(by_product.items())
    ]
    return schemas.ManufacturingReportOut(
        date_from=date_from, date_to=date_to,
        lines=lines, total_orders=len(rows), total_qty_produced=float(total_qty),
        total_materials=total_materials, total_costs=total_costs,
        total=total, total_variance=total_variance, total_variance_std=total_variance_std,
        by_product=by_product_list,
    )
