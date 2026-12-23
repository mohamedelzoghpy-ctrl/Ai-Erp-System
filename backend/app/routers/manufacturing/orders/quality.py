"""الجودة والانحرافات: فحص الدفعات، الحِكَة، الإلغاء وتوافر المواد — مقسّم من orders.py (تدقيق 2026-11-21)."""



from ..shared import visible_orders
from .common import (

    AccountingEngine,

    COST_ACCOUNT,

    COST_LABEL,

    Decimal,

    Depends,

    HTTPException,

    List,

    Session,

    _account_id_by_code,

    _check_warehouse_access,

    _consumptions_out,

    _costs_total,

    _locked_po_or_404,

    _materials_cost,

    _mfg_accounts,

    _po_out,

    _stamped,

    _total_cost,

    audit,

    dec,

    func,

    get_current_user,

    get_db,

    models,

    move_stock,

    os,

    production_orders,

    q3,

    require_manager,

    schemas,

    status,

    stock_available,

)


@production_orders.get("/{order_id}/variances", response_model=schemas.ProductionVariancesOut)
def production_variances(
    order_id: int,
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    """تفكيك انحرافات تكلفة أمر التصنيع (المرحلة 1 — خارطة SAP):

    لكل مكوّن في قائمة الأمر: **انحراف الاستخدام** = (الكمية الفعلية − القياسية) × التكلفة
    القياسية المجمدة، و**انحراف السعر** = الفعلي × (الفعلي − القياسي). المجموع = فعلي − قياسي
    بالضبط (هوية محاسبية). القياسي = لقطة تكلفة المكوّن وقت إنشاء الأمر (std_cost)؛
    والأمر القديم بلا لقطة يتحول للسعر الحالي مع توثيق. الاستهلاك خارج القائمة
    والقيمة المتبقية تُعرض منفصلة. الأجور/الأعباء بلا معيارية في v1 — تُعرض كمصروف.
    """
    po = (
        visible_orders(db, db.query(models.ProductionOrder))
        .filter(
            models.ProductionOrder.id == order_id,
            models.ProductionOrder.company_id == db.info["company_id"],
        )
        .first()
    )
    if po is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "أمر التصنيع غير موجود")
    if po.status == "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, "لا انحرافات قبل الصرف — ابدأ التشغيل أولًا")
    produced = dec(po.qty_produced)

    cons_by_comp: dict = {}
    actual_value_total = Decimal("0")
    for c in po.consumptions:
        cons_by_comp.setdefault(c.component_id, []).append(c)
        actual_value_total += dec(c.qty) * dec(c.unit_cost)

    lines: list = []
    std_total = Decimal("0")
    actual_total = Decimal("0")
    unplanned_value = Decimal("0")
    seen = set()
    for snap in po.item_snapshots:
        seen.add(snap.component_id)
        comp = db.get(models.Product, snap.component_id)
        # القياسي: لقطة الإنشاء؛ القديم بلا لقطة يتحول للسعر الحالي (موثق)
        std_unit = dec(snap.std_cost) if snap.std_cost is not None else dec(comp.cost_price if comp else 0)
        std_qty = (dec(snap.qty_per_output) * (1 + dec(snap.scrap_pct) / 100) * produced).quantize(Decimal("0.001"))
        rows = cons_by_comp.get(snap.component_id, [])
        actual_qty = sum((dec(c.qty) for c in rows), Decimal("0"))
        actual_value = sum((dec(c.qty) * dec(c.unit_cost) for c in rows), Decimal("0"))
        actual_unit = (actual_value / actual_qty).quantize(Decimal("0.0001")) if actual_qty else Decimal("0")
        usage_var = ((actual_qty - std_qty) * std_unit).quantize(Decimal("0.01"))
        price_var = (actual_value - actual_qty * std_unit).quantize(Decimal("0.01"))
        std_value = (std_qty * std_unit).quantize(Decimal("0.01"))
        std_total += std_value
        actual_total += actual_value
        lines.append(schemas.ProductionVarianceLine(
            component_id=snap.component_id,
            sku=comp.sku if comp else None,
            name=comp.name if comp else None,
            std_qty=std_qty, actual_qty=actual_qty,
            std_unit_cost=std_unit, actual_unit_cost=actual_unit,
            usage_variance=usage_var, price_variance=price_var,
            total_variance=(usage_var + price_var),
            planned_in_bom=True,
        ))
    # استهلاك لمكونات خارج قائمة الأمر (بدائل مضافة/تسويات) — بلا قياسي
    for comp_id, rows in cons_by_comp.items():
        if comp_id in seen:
            continue
        value = sum((dec(c.qty) * dec(c.unit_cost) for c in rows), Decimal("0"))
        unplanned_value += value
        actual_total += value
        comp = db.get(models.Product, comp_id)
        lines.append(schemas.ProductionVarianceLine(
            component_id=comp_id,
            sku=comp.sku if comp else None,
            name=comp.name if comp else None,
            std_qty=Decimal("0"), actual_qty=sum((dec(c.qty) for c in rows), Decimal("0")),
            std_unit_cost=Decimal("0"), actual_unit_cost=(value / sum((dec(c.qty) for c in rows), Decimal("0"))).quantize(Decimal("0.0001")) if sum((dec(c.qty) for c in rows), Decimal("0")) else Decimal("0"),
            usage_variance=Decimal("0"), price_variance=value,
            total_variance=value,
            planned_in_bom=False,
        ))
    costs_spend = _costs_total(po)
    actual_total += costs_spend
    total_variance = (actual_total - std_total).quantize(Decimal("0.01"))
    lines.sort(key=lambda l: l.total_variance, reverse=True)
    return schemas.ProductionVariancesOut(
        order_id=po.id, code=po.code, status=po.status,  # type: ignore[union-attr]
        produced_qty=produced, std_unit_cost=po.std_unit_cost,
        lines=lines, unplanned_value=unplanned_value, costs_spend=costs_spend,
        std_total=std_total, actual_total=actual_total, total_variance=total_variance,
    )


@production_orders.post("/{order_id}/batches/{batch_id}/qc", response_model=schemas.ProductionOrderOut)
def qc_production_batch(
    order_id: int,
    batch_id: int,
    payload: schemas.BatchQcIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """فحص الجودة: اعتماد الدفعة أو رفضها (الرفض يخصم من مخزن الناتج ويرحّل التكلفة لهالك)."""
    po = _locked_po_or_404(db, order_id)
    batch = db.get(models.ProductionBatch, batch_id)
    if batch is None or batch.order_id != po.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Batch {batch_id} not found")
    if batch.qc_status != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT, "تم الفحص من قبل — الدفعة ليس pending")
    notes = (payload.notes or "").strip()
    # بوابة القياسات (اختيارية، معطلة افتراضياً كـ QC_GATE): الاعتماد يُمنع إن وُجد قياس فاشل
    if payload.result == "passed" and os.getenv("QC_MEASURE_GATE", "").strip().lower() in ("1", "true", "yes", "on"):
        max_attempt = (
            db.query(func.max(models.BatchQcResult.attempt))
            .filter(models.BatchQcResult.batch_id == batch_id)
            .scalar()
        ) or 1
        failed = (
            db.query(models.BatchQcResult)
            .filter(
                models.BatchQcResult.batch_id == batch_id,
                models.BatchQcResult.attempt == max_attempt,
                models.BatchQcResult.pass_fail.is_(False),
            )
            .all()
        )
        if failed:
            names = "، ".join(sorted({f.parameter_name for f in failed}))
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"بوابة القياسات: اعتماد الدفعة ممنوع — قياسات غير مطابقة: {names}",
            )
    if payload.result == "rejected" and not notes:
        raise HTTPException(422, "سبب الرفض مطلوب عند رفض الدفعة")

    if payload.result == "rejected":
        product = db.query(models.Product).filter(models.Product.id == po.product_id).with_for_update().first()
        if product is None:
            raise HTTPException(422, "المنتج النهائي غير موجود")
        move_stock(db, product, po.output_warehouse_id, -dec(batch.qty), "production_reject", reference=batch.batch_no)
        # اشطب لوط الدفعة نفسه — بدونه يظل رصيد اللوط أعلى من المخزون الفعلي (انجراف)
        batch_lot = (
            db.query(models.StockLot)
            .filter(
                models.StockLot.company_id == db.info["company_id"],
                models.StockLot.product_id == po.product_id,
                models.StockLot.warehouse_id == po.output_warehouse_id,
                models.StockLot.lot_code == batch.batch_no,
            )
            .with_for_update()
            .first()
        )
        if batch_lot is not None:
            batch_lot.qty_remaining = max(Decimal("0"), Decimal(str(batch_lot.qty_remaining or 0)) - dec(batch.qty))  # type: ignore
        company_id = db.info["company_id"]
        _w, inventory_acc, scrap_acc, _v = _mfg_accounts(db, company_id)
        AccountingEngine.create_entry(
            db=db,
            company_id=company_id,
            user_id=user.id,
            description=f"Production Order {po.code}: رفض فحص الدفعة {batch.batch_no}",
            items=_stamped(
                [
                    {"account_id": scrap_acc, "debit": batch.cost, "credit": 0},
                    {"account_id": inventory_acc, "debit": 0, "credit": batch.cost},
                ],
                po,
            ),
            reference=batch.batch_no,
        )
        # أنزِل متوسط تكلفة المنتج المرجّح — الدفعة المرفوضة خرجت من المخزون فلا تظل رافعة المتوسط
        old_qty = dec(product.quantity)  # بعد خصم الدفعة (move_stock حدّث الرصيد)
        old_cost = dec(product.cost_price)
        if old_qty > 0:
            product.cost_price = ((old_qty * old_cost - dec(batch.cost)) / old_qty).quantize(Decimal("0.01"))  # type: ignore
        else:
            product.cost_price = dec("0")  # type: ignore
    batch.qc_status = payload.result  # type: ignore
    batch.notes = notes or None  # type: ignore
    audit(db, user, "update", "production_batch", batch, f"فحص {batch.batch_no}: {payload.result}" + (f" — {notes}" if notes else ""))
    db.commit()
    db.refresh(po)
    return _po_out(po)


@production_orders.post("/{order_id}/scrape", response_model=schemas.ProductionOrderOut)
def scrape_production_order(
    order_id: int,
    payload: schemas.ProductionScrapIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """تسجيل هالك من أمر قيد التشغيل: الكمية الهالكة تُرحّل من WIP لمصروف هالك."""
    po = _locked_po_or_404(db, order_id)
    if po.status != "in_progress":
        raise HTTPException(status.HTTP_409_CONFLICT, "الهالك متاح فقط لأوامر قيد التنفيذ")
    _check_warehouse_access(db, user, po.raw_warehouse_id, po.output_warehouse_id)
    qty = q3(payload.qty)
    remaining_planned = dec(po.qty_planned) - dec(po.qty_produced) - dec(po.qty_scrapped)
    if qty > remaining_planned:
        raise HTTPException(422, f"كمية الهالك أكبر من المتبقي للتشغيل ({q3(remaining_planned)})")

    company_id = db.info["company_id"]
    wip_acc, _inv, scrap_acc, _var = _mfg_accounts(db, company_id)
    planned = dec(po.qty_planned)
    unit_cost = (_total_cost(po) / planned) if planned else Decimal("0")
    scrap_cost = (unit_cost * qty).quantize(Decimal("0.01"))

    if scrap_cost > 0:
        AccountingEngine.create_entry(
            db=db,
            company_id=company_id,
            user_id=user.id,
            description=f"Production Order {po.code}: هالك {q3(qty)}",
            items=_stamped(
                [
                    {"account_id": scrap_acc, "debit": scrap_cost, "credit": 0},
                    {"account_id": wip_acc, "debit": 0, "credit": scrap_cost},
                ],
                po,
            ),
            reference=po.code,
        )

    po.qty_scrapped = dec(po.qty_scrapped) + qty  # type: ignore
    po.scrap_cost = dec(po.scrap_cost) + scrap_cost  # type: ignore
    if payload.notes and payload.notes.strip():
        po.notes = ((po.notes or "") + ("\n" if po.notes else "") + f"هالك {q3(qty)}: {payload.notes.strip()}").strip()  # type: ignore
    audit(db, user, "update", "production_order", po, f"هالك {q3(qty)} من {po.code} — {scrap_cost}")
    db.commit()
    db.refresh(po)
    _consumptions_out(po)
    return _po_out(po)


@production_orders.get("/reports/wip", response_model=List[schemas.WipOrderOut])
def wip_report(db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    """الأوامر قيد التنفيذ: قيمة WIP الحالية والمتبقي للتشغيل."""
    rows = visible_orders(db, db.query(models.ProductionOrder)).filter(
        models.ProductionOrder.company_id == db.info["company_id"],
        models.ProductionOrder.status == "in_progress",
    ).order_by(models.ProductionOrder.id).all()
    out = []
    for po in rows:
        _consumptions_out(po)
        materials = _materials_cost(po)
        costs = _costs_total(po)
        total = materials + costs
        out.append(schemas.WipOrderOut(
            id=po.id, code=po.code,
            product_id=po.product_id,
            product_name=po.product.name if po.product else None,
            qty_planned=float(po.qty_planned), qty_produced=float(po.qty_produced or 0),
            remaining=float(dec(po.qty_planned) - dec(po.qty_produced) - dec(po.qty_scrapped)),
            materials=materials, costs=costs, wip_value=total,
            unit_cost=(total / dec(po.qty_planned)) if po.qty_planned else Decimal("0"),
            scheduled_date=po.scheduled_date,
        ))
    return out


@production_orders.get("/{order_id}/children", response_model=List[schemas.ProductionOrderOut])
def list_child_orders(order_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    rows = visible_orders(db, db.query(models.ProductionOrder)).filter(
        models.ProductionOrder.company_id == db.info["company_id"],
        models.ProductionOrder.parent_order_id == order_id,
    ).order_by(models.ProductionOrder.id).all()
    return [_po_out(po) for po in rows]


@production_orders.post("/{order_id}/cancel", response_model=schemas.ProductionOrderOut)
def cancel_production_order(
    order_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    po = _locked_po_or_404(db, order_id)
    if po.status != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, "الإلغاء متاح فقط لأوامر في حالة مسودة (قبل صرف الخامات)")
    po.status = "cancelled"  # type: ignore
    audit(db, user, "update", "production_order", po, f"إلغاء {po.code}")
    db.commit()
    db.refresh(po)
    return _po_out(po)


@production_orders.post("/{order_id}/cancel-running", response_model=schemas.ProductionOrderOut)
def cancel_running_order(
    order_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """إيقاف أمر قيد التنفيذ بالكامل: إرجاع الخامات المصروفة لمخزنها + عكس قيود الأجور — WIP يُصفَّر.

    متاح فقط إذا لم يُنتج أو يُسجَّل هالك بعد (بعد ذلك الطريق الوحيد هو «إنهاء» بترحيل الفروق).
    """
    po = _locked_po_or_404(db, order_id)
    if po.status != "in_progress":
        raise HTTPException(status.HTTP_409_CONFLICT, "الإيقاف متاح لأوامر قيد التنفيذ فقط (للمسودة استخدم الإلغاء العادي)")
    if dec(po.qty_produced) > 0 or po.batches:
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن الإيقاف بعد تسجيل دفعات إنتاج — استخدم «إنهاء» لترحيل الفروق")
    if dec(po.qty_scrapped) > 0 or dec(po.scrap_cost) > 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن الإيقاف بعد تسجيل هالك — استخدم «إنهاء» لترحيل الفروق")
    _check_warehouse_access(db, user, po.raw_warehouse_id, po.output_warehouse_id)

    company_id = db.info["company_id"]
    wip_acc, inventory_acc, scrap_acc, variance_acc = _mfg_accounts(db, company_id)

    # 1) إرجاع كل الخامات المصروفة (المجمّعة والمرحلية) إلى مخزن الخامات — بقفل المنتجات
    locked = {}
    for pid in sorted({c.component_id for c in po.consumptions}):
        locked[pid] = db.query(models.Product).filter(models.Product.id == pid).with_for_update().first()
    for c in po.consumptions:
        move_stock(db, locked[c.component_id], po.raw_warehouse_id, dec(c.qty), "production_return", reference=po.code)
    materials_total = _materials_cost(po)
    if materials_total > 0:
        AccountingEngine.create_entry(
            db=db, company_id=company_id, user_id=user.id,
            description=f"Production Order {po.code}: إيقاف وإرجاع خامات",
            items=_stamped(
                [
                    {"account_id": inventory_acc, "debit": materials_total, "credit": 0},
                    {"account_id": wip_acc, "debit": 0, "credit": materials_total},
                ],
                po,
            ),
            reference=po.code,
        )

    # 2) عكس كل قيود الأجور/الأعباء/الخارجي وحذف سطورها (لم يُنتج شيء فلا تُحمَّل على WIP)
    for cost in list(po.costs):
        if cost.cost_type == "subcontract":
            supplier = db.get(models.Supplier, po.subcontractor_id) if po.subcontractor_id else None
            credit_acc = supplier.chart_account_id if supplier else None
            if credit_acc is None:
                raise HTTPException(422, "لا يمكن عكس قيد التصنيع الخارجي — المورد بلا حساب محاسبي مرتبط")
        else:
            credit_acc = _account_id_by_code(db, company_id, COST_ACCOUNT[cost.cost_type])
        AccountingEngine.create_entry(
            db=db, company_id=company_id, user_id=user.id,
            description=f"Production Order {po.code}: عكس {COST_LABEL[cost.cost_type]} عند الإيقاف",
            items=_stamped(
                [
                    {"account_id": credit_acc, "debit": dec(cost.amount), "credit": 0},
                    {"account_id": wip_acc, "debit": 0, "credit": dec(cost.amount)},
                ],
                po,
            ),
            reference=po.code,
        )
        db.delete(cost)

    # إعادة اللوطات المستهلكة إلى رصيدها (التتبع يبقى موثقًا بالسجل) — بأقفال مرتبة
    cl_all = db.query(models.ConsumptionLot).filter(models.ConsumptionLot.order_id == po.id).all()
    restore_lots = {
        l.id: l
        for l in db.query(models.StockLot)
        .filter(models.StockLot.id.in_([cl.lot_id for cl in cl_all]))
        .order_by(models.StockLot.id.asc())
        .with_for_update()
        .all()
    } if cl_all else {}
    for cl in cl_all:
        lot = restore_lots.get(cl.lot_id)
        if lot is not None:
            lot.qty_remaining = Decimal(str(lot.qty_remaining)) + Decimal(str(cl.qty))  # type: ignore
    db.query(models.ConsumptionLot).filter(models.ConsumptionLot.order_id == po.id).delete(synchronize_session=False)

    po.status = "cancelled"  # type: ignore
    po.notes = ((po.notes or "") + ("\n" if po.notes else "") + "أُوقف الأمر وأُرجعت خاماته للمخزن").strip()  # type: ignore
    audit(db, user, "update", "production_order", po, f"إيقاف {po.code} وإرجاع خامات بقيمة {materials_total}")
    db.commit()
    db.refresh(po)
    _consumptions_out(po)
    return _po_out(po)


@production_orders.get("/{order_id}/materials-availability", response_model=schemas.MaterialsAvailabilityOut)
def materials_availability(order_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    """فحص قبل بدء التشغيل: المطلوب من كل خامة مقابل المتاح في مخزن الخامات الآن.

    يشمل الخامات المرحلية (تُصرف عند مرحلتها)؛ المكوّنات التي تُنتج بأوامر فرعية مستثناة
    لأنها لا تُصرف من المخزن عند بدء التشغيل.
    """
    po = visible_orders(db, db.query(models.ProductionOrder)).filter_by(id=order_id).first()
    if po is None or po.company_id != db.info["company_id"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Production order {order_id} not found")
    if po.status not in ("draft", "in_progress"):
        raise HTTPException(status.HTTP_409_CONFLICT, "الفحص متاح لأوامر في المسودة أو قيد التنفيذ")

    company_id = db.info["company_id"]
    bom = po.bom
    if bom is None:
        raise HTTPException(422, "أمر التصنيع بدون قائمة مواد")
    items = list(po.item_snapshots) if po.item_snapshots else list(bom.items)
    output_qty = max(dec(bom.output_qty), Decimal("1"))

    lines = []
    missing = 0
    for item in sorted(items, key=lambda it: it.id):
        component = db.get(models.Product, item.component_id)
        if component is None:
            continue
        has_own_bom = db.query(models.Bom).filter(
            models.Bom.company_id == company_id,
            models.Bom.product_id == component.id,
            models.Bom.is_active.is_(True),
        ).first() is not None
        if has_own_bom:
            continue  # يُنتج بأمر فرعي — لا يُصرف من المخزن
        required = q3(dec(item.qty_per_output) * (1 + dec(item.scrap_pct) / 100) * dec(po.qty_planned) / output_qty)
        available_qty = q3(stock_available(db, component.id, po.raw_warehouse_id))
        enough = available_qty >= required
        if not enough:
            missing += 1
        lines.append(schemas.MaterialsAvailabilityItem(
            component_id=component.id, component_name=component.name, component_unit=component.unit,
            required=required, available=available_qty, unit_cost=dec(component.cost_price),
            enough=enough, staged=item.operation_seq is not None,
        ))
    return schemas.MaterialsAvailabilityOut(
        order_id=po.id, code=po.code,
        warehouse_name=po.raw_warehouse.name if po.raw_warehouse else None,
        lines=lines, all_available=missing == 0, missing_count=missing,
    )
