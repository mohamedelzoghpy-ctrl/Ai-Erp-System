"""تخطيط احتياجات المواد (MRP) لأوامر التشغيل: المقترحات والتجميع والتنفيذ — مقسّم من orders.py (تدقيق 2026-11-21)."""



from .common import (

    Decimal,

    Depends,

    HTTPException,

    List,

    Optional,

    Query,

    Session,

    _active_bom,

    _bom_window_query,

    _snapshot_items,

    _snapshot_operations,

    audit,

    date,

    dec,

    func,

    get_current_user,

    get_db,

    models,

    production_orders,

    q3,

    require_manager,

    schemas,

    stock_available,

    unique_code,

)


@production_orders.get("/mrp/suggestions", response_model=schemas.MrpSuggestionOut)
def mrp_suggestions(
    product_id: int,
    qty: float = Query(ge=1),
    warehouse_id: Optional[int] = Query(None, description="قارن الرصيد بمخزن محدد (مخزن صرف الخامات) بدل كل الشركة"),
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    """اقتراحات تخطيط الاحتياجات: فجّر قائمة المواد عبر كل المستويات وقارن بالمخزون.

    بدون warehouse_id: المخزون الكلي للشركة. معه: رصيد المخزن المحدد فقط — أدق
    للصرف الفعلي (الصرف يحدث من مخزن الخامات، لا من مخزون الشركة الكلي).
    لكل مكوّن: العجز واقتراح الكمية — إنتاج داخلي (له قائمة مواد) أو شراء.
    """
    company_id = db.info["company_id"]
    product = db.get(models.Product, product_id)
    if product is None or product.company_id != company_id:
        raise HTTPException(422, "المنتج غير موجود")
    if warehouse_id is not None:
        wh = db.get(models.Warehouse, warehouse_id)
        if wh is None or wh.company_id != company_id:
            raise HTTPException(422, "المخزن غير موجود")

    totals: dict = {}  # component_id -> Decimal إجمالي المطلوب عبر كل المستويات
    has_bom_cache: dict = {}

    def component_has_bom(pid: int) -> bool:
        if pid not in has_bom_cache:
            has_bom_cache[pid] = _bom_window_query(db, company_id, pid, date.today()).first() is not None
        return has_bom_cache[pid]

    def explode(pid: int, quantity: Decimal, chain: tuple) -> None:
        if len(chain) >= 10:
            raise HTTPException(422, f"تعذر التفكيك — سلسلة قوائم مواد دائرية تشمل المنتج {pid}")
        if pid in chain:
            raise HTTPException(422, "قوائم المواد دائرية (منتج مكوّن في سلسلة نفسه)")
        bom = _bom_window_query(db, company_id, pid, date.today()).first()
        if bom is None:
            return
        output_qty = max(dec(bom.output_qty), Decimal("1"))
        for item in bom.items:
            required = dec(item.qty_per_output) * (1 + dec(item.scrap_pct) / 100) * quantity / output_qty
            totals[item.component_id] = totals.get(item.component_id, Decimal("0")) + required
            if component_has_bom(item.component_id):
                explode(item.component_id, required, chain + (pid,))

    explode(product_id, dec(str(qty)), ())

    lines = []
    for comp_id in sorted(totals):
        comp = db.get(models.Product, comp_id)
        if comp is None:
            continue
        in_stock = stock_available(db, comp_id, warehouse_id) if warehouse_id is not None else dec(comp.quantity)
        shortfall = max(Decimal("0"), (totals[comp_id] - in_stock).quantize(Decimal("0.001")))
        lines.append(schemas.MrpComponentSuggestion(
            product_id=comp_id, product_name=comp.name, unit=comp.unit,
            required_total=totals[comp_id].quantize(Decimal("0.001")),
            in_stock=in_stock, shortfall=shortfall,
            has_bom=component_has_bom(comp_id), suggested_qty=shortfall,
        ))
    return schemas.MrpSuggestionOut(product_id=product_id, product_name=product.name, qty=dec(str(qty)), lines=lines)


@production_orders.get("/mrp/aggregate", response_model=schemas.MrpAggregateOut)
def mrp_aggregate(
    sales_order_id: Optional[int] = Query(None, description="حصر الطلب على أمر بيع واحد (MTO)"),
    status: str = Query("draft", pattern="^(draft|confirmed|all)$",
                        description="أساس الطلب المعلن: draft (المسودات — المؤكدة خُصم مخزونها) / confirmed (مؤكدة غير مسلّمة) / all"),
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    """تخطيط الاحتياجات الإجمالي: لكل منتج له قائمة مواد مفعّلة — كمية الطلب المفتوح
    (حسب أساس status المعلن، الافتراضي المسودات) مقابل الرصيد الكلي، مع اقتراح كمية
    إنتاج عند العجز. الأساس يعود معلنًا في demand_basis — موحّد التفسير مع /mrp.
    مع sales_order_id: النواقص اللازمة لتنفيذ أمر بيع بعينه."""
    company_id = db.info["company_id"]
    if sales_order_id is not None:
        so = db.get(models.SalesOrder, sales_order_id)
        if so is None or so.company_id != company_id:
            raise HTTPException(404, "أمر البيع غير موجود")
    # الطلب المفتوح حسب الأساس: المسودات كاملةً (المؤكدة خُصم مخزونها بالفعل) و/أو المؤكدة غير المسلّمة
    demand_map: dict = {}
    if status in ("draft", "all"):
        demand_rows = (
            db.query(models.SalesOrderItem.product_id, func.sum(models.SalesOrderItem.quantity))
            .join(models.SalesOrder, models.SalesOrderItem.order_id == models.SalesOrder.id)
            .filter(models.SalesOrder.company_id == company_id, models.SalesOrder.status == "draft")
            .group_by(models.SalesOrderItem.product_id)
            .all()
        )
        for pid, qty in demand_rows:
            demand_map[pid] = demand_map.get(pid, Decimal("0")) + dec(qty)
    if status in ("confirmed", "all"):
        confirmed_rows = (
            db.query(
                models.SalesOrderItem.product_id,
                func.sum(models.SalesOrderItem.quantity),
                func.sum(models.SalesOrderItem.delivered_quantity),
            )
            .join(models.SalesOrder, models.SalesOrderItem.order_id == models.SalesOrder.id)
            .filter(models.SalesOrder.company_id == company_id, models.SalesOrder.status == "confirmed")
            .group_by(models.SalesOrderItem.product_id)
            .all()
        )
        for pid, qty, delivered in confirmed_rows:
            pending = dec(qty) - dec(delivered)
            if pending > 0:
                demand_map[pid] = demand_map.get(pid, Decimal("0")) + pending
    # (لأمر بيع واحد: بنوده مباشرة بدل أساس الشركة الكلي)
    if sales_order_id is not None:
        so_rows = (
            db.query(models.SalesOrderItem.product_id, func.sum(models.SalesOrderItem.quantity))
            .filter(models.SalesOrderItem.order_id == sales_order_id)
            .group_by(models.SalesOrderItem.product_id)
            .all()
        )
        demand_map = {pid: dec(qty) for pid, qty in so_rows}
    lines = []
    for bom in db.query(models.Bom).filter(models.Bom.company_id == company_id, models.Bom.is_active.is_(True)).all():
        product = bom.product
        if product is None or demand_map.get(product.id, Decimal("0")) <= 0:
            continue
        in_stock = dec(product.quantity)
        open_demand = demand_map[product.id]
        shortfall = max(Decimal("0"), (open_demand - in_stock).quantize(Decimal("0.001")))
        if shortfall <= 0:
            continue
        lines.append(schemas.MrpAggregateRow(
            product_id=product.id, product_name=product.name, unit=product.unit,
            in_stock=in_stock, open_demand=open_demand, shortfall=shortfall, has_bom=True,
        ))
    lines.sort(key=lambda r: r.shortfall, reverse=True)
    return schemas.MrpAggregateOut(demand_basis=status, lines=lines)


@production_orders.post("/mrp/execute", response_model=schemas.MrpExecuteOut)
def mrp_execute(
    payload: schemas.MrpExecuteIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """MRP التنفيذي: تحويل اقتراحات التخطيط إلى أوامر فعلية —
    produce → أمر تصنيع مسودة (بقائمة المواد السارية)؛ buy → أمر شراء مسودة للمورد.
    العناصر المتعذرة تُعاد في skipped بسببها ولا يفشل الباقي."""
    company_id = db.info["company_id"]
    raw_wh = db.get(models.Warehouse, payload.raw_warehouse_id)
    if raw_wh is None or raw_wh.company_id != company_id:
        raise HTTPException(422, "مخزن الخامات غير موجود")
    out_wh = db.get(models.Warehouse, payload.output_warehouse_id)
    if out_wh is None or out_wh.company_id != company_id:
        raise HTTPException(422, "مخزن الناتج غير موجود")
    purchase_wh_id = payload.purchase_warehouse_id or payload.raw_warehouse_id
    if payload.purchase_warehouse_id is not None:
        pwh = db.get(models.Warehouse, payload.purchase_warehouse_id)
        if pwh is None or pwh.company_id != company_id:
            raise HTTPException(422, "مخزن استلام الشراء غير موجود")

    created: List[schemas.MrpExecuteResult] = []
    skipped: List[schemas.MrpExecuteResult] = []

    for item in payload.items:
        product = db.get(models.Product, item.product_id)
        if product is None or product.company_id != company_id:
            skipped.append(schemas.MrpExecuteResult(product_id=item.product_id, action=item.action, ok=False, reason="المنتج غير موجود"))
            continue
        if item.action == "produce":
            try:
                bom = _active_bom(db, company_id, item.product_id)
            except HTTPException:
                skipped.append(schemas.MrpExecuteResult(product_id=item.product_id, action=item.action, ok=False, reason="لا قائمة مواد سارية"))
                continue
            code = unique_code(db, models.ProductionOrder, company_id, product.name, "MO", max_length=50)
            mo = models.ProductionOrder(
                company_id=company_id, code=code, product_id=item.product_id, bom_id=bom.id,
                qty_planned=q3(item.qty), status="draft",
                raw_warehouse_id=payload.raw_warehouse_id, output_warehouse_id=payload.output_warehouse_id,
                scheduled_date=item.scheduled_date, created_by=user.id,
            )
            db.add(mo)
            db.flush()
            _snapshot_operations(db, company_id, mo, bom)
            mo.std_unit_cost = _snapshot_items(db, company_id, mo, bom)
            audit(db, user, "create", "production_order", mo, f"MRP execute · {code} · {q3(item.qty)}")
            created.append(schemas.MrpExecuteResult(product_id=item.product_id, action=item.action, ok=True, order_id=mo.id, order_code=code))
        else:  # buy
            if item.supplier_id is None:
                skipped.append(schemas.MrpExecuteResult(product_id=item.product_id, action=item.action, ok=False, reason="المورد مطلوب لأمر الشراء"))
                continue
            supplier = db.get(models.Supplier, item.supplier_id)
            if supplier is None or supplier.company_id != company_id:
                skipped.append(schemas.MrpExecuteResult(product_id=item.product_id, action=item.action, ok=False, reason="المورد غير موجود"))
                continue
            qty = q3(item.qty)
            cost = item.purchase_price if item.purchase_price is not None else dec(product.cost_price)
            porder = models.PurchaseOrder(
                supplier_id=supplier.id, warehouse_id=purchase_wh_id,
                notes="مسودة من MRP التنفيذي", status="draft",
            )
            porder.items.append(models.PurchaseOrderItem(product_id=item.product_id, quantity=qty, unit_cost=cost))
            porder.total_amount = (cost * qty).quantize(Decimal("0.01"))
            db.add(porder)
            db.flush()
            audit(db, user, "create", "purchase_order", porder, f"MRP execute · {product.name} · {qty}")
            created.append(schemas.MrpExecuteResult(product_id=item.product_id, action=item.action, ok=True, order_id=porder.id, order_code=f"PO-{porder.id}"))
    db.commit()
    return schemas.MrpExecuteOut(created=created, skipped=skipped)
