"""التتبع والتقارير: تتبع الدفعات والألواح، عهدة التصنيع الخارجي وأداء مراكز التشغيل — مقسّم من orders.py (تدقيق 2026-11-21)."""



from ....exports import LOCAL_TZ
from ..shared import visible_orders
from .common import (

    Decimal,

    Depends,

    HTTPException,

    List,

    Optional,

    Query,

    Session,

    _consumptions_out,

    date,

    datetime,

    dec,

    func,

    get_current_user,

    get_db,

    models,

    production_orders,

    schemas,

    status,

    timedelta,

    timezone,

)


@production_orders.get("/batches/trace", response_model=schemas.BatchTraceOut)
def trace_batch(batch_no: str, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    """تتبع دفعة للخلف: من أي أمر صُنعت، من أي خامات، ودفعات الأوامر الفرعية المرتبطة بها."""
    batch = (
        db.query(models.ProductionBatch)
        .join(models.ProductionOrder, models.ProductionBatch.order_id == models.ProductionOrder.id)
        .filter(models.ProductionOrder.id.in_(visible_orders(db, db.query(models.ProductionOrder.id))))
        .filter(
            models.ProductionOrder.company_id == db.info["company_id"],
            models.ProductionBatch.batch_no == batch_no.strip(),
        )
        .first()
    )
    if batch is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"لا توجد دفعة بالرقم {batch_no}")
    po = batch.order
    _consumptions_out(po)
    children = visible_orders(db, db.query(models.ProductionOrder)).filter(
        models.ProductionOrder.company_id == db.info["company_id"],
        models.ProductionOrder.parent_order_id == po.id,
    ).order_by(models.ProductionOrder.id).all()
    return schemas.BatchTraceOut(
        batch_no=batch.batch_no, qty=dec(batch.qty), cost=dec(batch.cost), qc_status=batch.qc_status,
        produced_at=batch.produced_at, order_id=po.id, order_code=po.code, order_status=po.status,
        product_name=po.product.name if po.product else None,
        consumptions=[schemas.ProductionConsumptionOut.model_validate(c) for c in po.consumptions],
        children=[schemas.BatchTraceChild(
            code=c.code,
            product_name=c.product.name if c.product else None,
            batches=[b.batch_no for b in c.batches],
        ) for c in children],
    )


@production_orders.get("/lots/{lot_id}/trace-forward", response_model=schemas.ForwardTraceOut)
def trace_forward_lot(lot_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    """تتبع أمامي (سحب استدعاء): لوط خام ← كل أوامر التصنيع التي استهلكته ← دفعاته النهائية ورصيدها الحالي."""
    company_id = db.info["company_id"]
    lot = db.query(models.StockLot).filter(
        models.StockLot.id == lot_id, models.StockLot.company_id == company_id
    ).first()
    if lot is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"اللوط {lot_id} غير موجود")
    product = db.get(models.Product, lot.product_id)
    consumptions = (
        db.query(models.ConsumptionLot)
        .join(models.ProductionOrder, models.ConsumptionLot.order_id == models.ProductionOrder.id)
        .filter(models.ProductionOrder.id.in_(visible_orders(db, db.query(models.ProductionOrder.id))))
        .filter(models.ConsumptionLot.lot_id == lot_id, models.ProductionOrder.company_id == company_id)
        .order_by(models.ConsumptionLot.order_id)
        .all()
    )
    out_orders: List[schemas.ForwardTraceOrder] = []
    for c in consumptions:
        po = c.order
        batches = (
            db.query(models.ProductionBatch)
            .filter(models.ProductionBatch.order_id == po.id)
            .order_by(models.ProductionBatch.id)
            .all()
        )
        out_batches: List[schemas.ForwardTraceBatch] = []
        for b in batches:
            finished_lot = (
                db.query(models.StockLot)
                .filter(
                    models.StockLot.company_id == company_id,
                    models.StockLot.product_id == po.product_id,
                    models.StockLot.lot_code == b.batch_no,
                )
                .with_entities(func.coalesce(func.sum(models.StockLot.qty_remaining), 0))
                .scalar()
            )
            out_batches.append(schemas.ForwardTraceBatch(
                batch_no=b.batch_no, qty=dec(b.qty), qc_status=b.qc_status,
                finished_lot_qty=Decimal(str(finished_lot or 0)),
            ))
        out_orders.append(schemas.ForwardTraceOrder(
            order_id=po.id, order_code=po.code, order_status=po.status,
            product_name=po.product.name if po.product else None,
            consumed_qty=dec(c.qty),
            batches=out_batches,
        ))
    return schemas.ForwardTraceOut(
        lot_id=lot.id,
        lot_code=lot.lot_code,
        product_id=lot.product_id,
        product_name=product.name if product else None,
        orders=out_orders,
    )


@production_orders.get("/reports/subcontract-custody", response_model=List[schemas.SubcontractReportRow])
def subcontract_custody_report(
    outstanding_only: bool = Query(True, description="العهدة القائمة فقط افتراضياً"),
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    """تقرير عهدة التصنيع الخارجي: ما لدى كل مُصنّع الآن عبر الأوامر، مع عمر العهدة."""
    company_id = db.info["company_id"]
    rows = (
        db.query(models.SubcontractCustody, models.ProductionOrder)
        .join(models.ProductionOrder, models.SubcontractCustody.order_id == models.ProductionOrder.id)
        .filter(models.ProductionOrder.id.in_(visible_orders(db, db.query(models.ProductionOrder.id))))
        .filter(models.SubcontractCustody.company_id == company_id)
        .order_by(models.SubcontractCustody.updated_at.desc())
        .all()
    )
    out = []
    now = datetime.now(timezone.utc)
    for c, po in rows:
        outstanding = dec(c.qty_sent) - dec(c.qty_returned)
        if outstanding_only and outstanding <= 0:
            continue
        stamp = c.updated_at or c.created_at
        if stamp is not None and stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)  # SQLite يعيد naive
        days = max(0, (now - stamp).days) if stamp else 0
        out.append(schemas.SubcontractReportRow(
            subcontractor_id=c.subcontractor_id,
            subcontractor_name=c.subcontractor.name if c.subcontractor else None,
            order_id=po.id, order_code=po.code,
            product_id=c.product_id, product_name=c.product.name if c.product else None,
            qty_sent=dec(c.qty_sent), qty_returned=dec(c.qty_returned), outstanding=outstanding,
            days_out=days,
        ))
    return out


@production_orders.get("/reports/work-centers", response_model=schemas.WorkCenterPerfOut)
def work_centers_performance(
    date_from: Optional[date] = Query(None, description="من تاريخ إنشاء الأوامر"),
    date_to: Optional[date] = Query(None, description="إلى تاريخ إنشاء الأوامر"),
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    """أداء مراكز التشغيل: الدقائق الفعلية (المنجز × دقائق الوحدة) مقابل المخططة — بذرة قياس الكفاءة."""
    company_id = db.info["company_id"]
    q = (
        db.query(
            models.ProductionOrderOperation.work_center_id,
            func.count(func.distinct(models.ProductionOrderOperation.order_id)).label("orders_count"),
            func.coalesce(func.sum(models.ProductionOrderOperation.qty_done), 0).label("qty_done"),
            func.coalesce(func.sum(models.ProductionOrderOperation.qty_scrapped), 0).label("qty_scrapped"),
            func.coalesce(func.sum(models.ProductionOrderOperation.qty_done * models.ProductionOrderOperation.run_minutes_per_unit), 0).label("actual_minutes"),
            func.coalesce(func.sum(models.ProductionOrderOperation.run_minutes_per_unit * models.ProductionOrder.qty_planned), 0).label("planned_minutes"),
        )
        .join(models.ProductionOrder, models.ProductionOrder.id == models.ProductionOrderOperation.order_id)
        .filter(
            models.ProductionOrder.company_id == company_id,
            models.ProductionOrderOperation.work_center_id.isnot(None),
        )
    )
    if date_from is not None:
        q = q.filter(models.ProductionOrder.created_at >= date_from)
    if date_to is not None:
        q = q.filter(models.ProductionOrder.created_at < date_to + timedelta(days=1))
    perf_rows = visible_orders(db, q).group_by(models.ProductionOrderOperation.work_center_id).all()
    perf = {r.work_center_id: r for r in perf_rows}
    centers = (
        db.query(models.WorkCenter)
        .filter(models.WorkCenter.company_id == company_id)
        .order_by(models.WorkCenter.name)
        .all()
    )
    out = []
    for wc in centers:
        r = perf.get(wc.id)
        actual = float(r.actual_minutes or 0) if r else 0.0
        planned = float(r.planned_minutes or 0) if r else 0.0
        out.append(
            schemas.WorkCenterPerfRow(
                work_center_id=wc.id,
                name=wc.name,
                orders_count=int(r.orders_count or 0) if r else 0,
                qty_done=float(r.qty_done or 0) if r else 0.0,
                qty_scrapped=float(r.qty_scrapped or 0) if r else 0.0,
                actual_minutes=actual,
                planned_minutes=planned,
                utilization=round(actual / planned * 100, 1) if planned > 0 else 0.0,
            )
        )
    # Group the remaining work by the planned day, not the order creation day.
    op, order = models.ProductionOrderOperation, models.ProductionOrder
    operations = (db.query(op.id, op.name, order.shift_plan, op.work_center_id, op.qty_done, op.qty_scrapped, op.run_minutes_per_unit,
                           order.code, order.scheduled_date, order.qty_planned)
                  .join(order, order.id == op.order_id)
                  .filter(op.company_id == company_id, order.company_id == company_id,
                          order.status.in_(("draft", "in_progress")), op.status != "done",
                          op.work_center_id.isnot(None)))
    if date_from:
        operations = operations.filter((order.scheduled_date >= date_from) | order.shift_plan.isnot(None))
    if date_to:
        operations = operations.filter(order.scheduled_date <= date_to)
    centers_by_id = {c.id: c for c in centers}
    loads = {}

    def add(center, code, day, minutes):
        if (date_from and (not day or day < date_from)) or (date_to and (not day or day > date_to)):
            return
        bucket = loads.setdefault((center.id, day), dict(
            work_center_id=center.id, name=center.name, active=center.is_active,
            day=day, remaining_minutes=0, unknown_durations=0, order_codes=[]))
        if code not in bucket["order_codes"]:
            bucket["order_codes"].append(code)
        if minutes is None:
            bucket["unknown_durations"] += 1
        else:
            bucket["remaining_minutes"] += minutes

    for item in visible_orders(db, operations).order_by(order.scheduled_date, op.work_center_id, order.code):
        center = centers_by_id.get(item.work_center_id)
        remaining = item.qty_planned - item.qty_done - item.qty_scrapped
        if not center or remaining <= 0:
            continue
        slots = [s for s in item.shift_plan or [] if s["center_id"] == center.id and
                 (s.get("operation_id") == item.id or
                  ("operation_id" not in s and s["operation"] == item.name))]
        if not slots:
            minutes = remaining * item.run_minutes_per_unit if item.run_minutes_per_unit else None
            if minutes is None and center.capacity_per_hour and center.capacity_per_hour > 0:
                minutes = remaining * 60 / center.capacity_per_hour
            add(center, item.code, item.scheduled_date, minutes)
            continue
        # Consume completed quantities from the earliest slots. Split nights at local midnight.
        consumed = sum(s["minutes"] for s in slots) * (item.qty_planned - remaining) / item.qty_planned
        for slot in slots:
            cursor = datetime.fromisoformat(slot["start"]).astimezone(timezone.utc)
            end = datetime.fromisoformat(slot["end"]).astimezone(timezone.utc)
            while cursor < end:
                day = cursor.astimezone(LOCAL_TZ).date()
                midnight = datetime.combine(day + timedelta(days=1), datetime.min.time(), LOCAL_TZ)
                stop = min(end, midnight.astimezone(timezone.utc))
                duration = int((stop - cursor).total_seconds() // 60)
                if duration > consumed:
                    add(center, item.code, day, duration - consumed)
                consumed = max(0, consumed - duration)
                cursor = stop
    loads = dict(sorted(loads.items(), key=lambda pair: (pair[0][1] or date.max, pair[0][0])))
    return schemas.WorkCenterPerfOut(date_from=date_from, date_to=date_to, rows=out, loads=list(loads.values()))


@production_orders.get("/{order_id}/lots", response_model=List[schemas.ConsumptionLotRow])
def order_consumption_lots(order_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    """التتبع العكسي: اللوطات التي استهلكها أمر التصنيع (من الدفعة إلى طبيب الاستلام)."""
    po = visible_orders(db, db.query(models.ProductionOrder)).filter_by(id=order_id).first()
    if po is None or po.company_id != db.info["company_id"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "أمر التصنيع غير موجود")
    rows = (
        db.query(models.ConsumptionLot, models.StockLot, models.Product)
        .join(models.StockLot, models.StockLot.id == models.ConsumptionLot.lot_id)
        .join(models.Product, models.Product.id == models.ConsumptionLot.component_id)
        .filter(models.ConsumptionLot.order_id == order_id)
        .order_by(models.Product.name.asc(), models.StockLot.lot_code.asc())
        .all()
    )
    return [
        schemas.ConsumptionLotRow(
            component_id=cl.component_id,
            component_name=p.name,
            lot_id=sl.id,
            lot_code=sl.lot_code,
            qty=float(cl.qty or 0),
            source=sl.source,
            reference=sl.reference,
            expiry_date=sl.expiry_date,
        )
        for cl, sl, p in rows
    ]
