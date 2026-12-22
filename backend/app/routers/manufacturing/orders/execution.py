"""تنفيذ الإنتاج: صرف المواد، تقدم التشغيلات، إنتاج الدفعات، الإقفال والمرتجعات — مقسّم من orders.py (تدقيق 2026-11-21)."""



from .common import (

    AccountingEngine,

    COST_ACCOUNT,

    Decimal,

    Depends,

    HTTPException,

    IntegrityError,

    Session,

    _account_id_by_code,

    _check_warehouse_access,

    _consumptions_out,

    _create_child_orders_for,

    _finalize_wip,

    _issue_requirements,

    _locked_po_or_404,

    _mfg_accounts,

    _po_out,

    _record_consumption,

    _requirements_for,

    _stamped,

    _total_cost,

    _wip_residual,

    audit,

    datetime,

    dec,

    get_current_user,

    get_db,

    models,

    move_stock,

    production_orders,

    q3,

    require_manager,

    schemas,

    status,

    timezone,

)


@production_orders.post("/{order_id}/issue", response_model=schemas.ProductionOrderOut)
def issue_production_order(
    order_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """بدء التشغيل: صرف المكوّنات غير المرتبطة بمراحل (المجمّعة) + قيد WIP + تفعيل المراحل التي لا تستهلك خامات."""
    po = _locked_po_or_404(db, order_id)
    if po.status != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, "الصرف متاح فقط لأوامر التصنيع في حالة مسودة")
    _check_warehouse_access(db, user, po.raw_warehouse_id, po.output_warehouse_id)

    company_id = db.info["company_id"]
    bom = po.bom
    if bom is None or not bom.items:
        raise HTTPException(422, "أمر التصنيع بدون قائمة مواد")
    wip_acc, inventory_acc, scrap_acc, variance_acc = _mfg_accounts(db, company_id)

    # مكوّنات بلا مرحلة = الصرف المجمّع التقليدي؛ المرتبطة بمراحل تُصرف من endpoint المرحلة
    requirements, _total = _requirements_for(db, po, only_seq=None)
    snapshot_items = list(po.item_snapshots) if po.item_snapshots else list(bom.items)
    staged_seqs = {it.operation_seq for it in snapshot_items if it.operation_seq is not None}

    total_cost = _issue_requirements(db, po, requirements, wip_acc, inventory_acc, user, label="")

    po.status = "in_progress"  # type: ignore
    for op in po.operations:
        # المرحلة التي لا تستهلك خامات تُصبح جاهزة فورًا؛ التي تستهلك تبقى بانتظار صرفها
        if op.seq not in staged_seqs and op.status == "pending":
            op.status = "in_progress"  # type: ignore

    # التصنيع المرحلي: مكوّن له قائمة مواد مفعّلة -> أنشئ له أمر تصنيع فرعي (مسودة) بنفس الكمية المطلوبة
    children_created = _create_child_orders_for(db, po, requirements, user)

    audit(db, user, "update", "production_order", po, f"بدء تشغيل {po.code} — صرف خامات {q3(total_cost)}" + (f" · أوامر فرعية: {', '.join(children_created)}" if children_created else ""))
    db.commit()
    db.refresh(po)
    _consumptions_out(po)
    return _po_out(po)


@production_orders.post("/{order_id}/operations/{seq}/issue", response_model=schemas.ProductionOrderOut)
def issue_operation_materials(
    order_id: int,
    seq: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """الصرف المرحلي: صرف خامات مكوّنات مرحلة محددة من مسار التشغيل (قيد WIP مستقل)."""
    po = _locked_po_or_404(db, order_id)
    if po.status != "in_progress":
        raise HTTPException(status.HTTP_409_CONFLICT, "الصرف المرحلي متاح لأوامر قيد التنفيذ فقط")
    _check_warehouse_access(db, user, po.raw_warehouse_id)
    op = next((o for o in po.operations if o.seq == seq), None)
    if op is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"المرحلة {seq} غير موجودة في هذا الأمر")
    if op.issued:
        raise HTTPException(status.HTTP_409_CONFLICT, "خامات هذه المرحلة مصروفة بالفعل")

    company_id = db.info["company_id"]
    bom = po.bom
    if bom is None:
        raise HTTPException(422, "أمر التصنيع بدون قائمة مواد")
    wip_acc, inventory_acc, scrap_acc, variance_acc = _mfg_accounts(db, company_id)

    requirements, _total = _requirements_for(db, po, only_seq=seq)
    if not any(not has_own_bom for _c, _r, _u, has_own_bom in requirements) and not any(
        has_own_bom for _c, _r, _u, has_own_bom in requirements
    ):
        raise HTTPException(422, "لا توجد خامات مرتبطة بهذه المرحلة في قائمة المواد")

    total_cost = _issue_requirements(db, po, requirements, wip_acc, inventory_acc, user, label=f" — مرحلة {op.name}")
    # مكوّنات المرحلة ذات BOM: أوامر فرعية آلية — تكلفة المجموعة تُحمّل على WIP الأب
    # عند إنتاج الابن (نفس آلية الصرف المجمّع) بدل تجاهل صامت يفسد التكلفة الفعلية
    children_created = _create_child_orders_for(db, po, requirements, user)
    op.issued = True  # type: ignore
    if op.status == "pending":
        op.status = "in_progress"  # type: ignore
    audit(db, user, "update", "production_order", po,
          f"صرف مرحلة {op.name} من {po.code} — {q3(total_cost)}"
          + (f" · أوامر فرعية: {', '.join(children_created)}" if children_created else ""))
    db.commit()
    db.refresh(po)
    _consumptions_out(po)
    return _po_out(po)


@production_orders.post("/{order_id}/operations/{seq}/progress", response_model=schemas.ProductionOrderOut)
def operation_progress(
    order_id: int,
    seq: int,
    payload: schemas.OperationProgressIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """تسجيل تقدم مرحلة: مكتمل + هالك. المرحلة تكتمل عند done+scrapped >= الكمية المخططة.

    إن كانت المرحلة مرتبطة بمركز تشغيل له تكلفة ساعة ووقت تشغيل للوحدة، تُحمَّل أجور
    التشغيل تلقائيًا على الأمر (دقائق × qty_done × تكلفة الساعة / 60) كعبء غير مباشر.
    """
    po = _locked_po_or_404(db, order_id)
    if po.status != "in_progress":
        raise HTTPException(status.HTTP_409_CONFLICT, "تسجيل التقدم متاح لأوامر قيد التنفيذ فقط")
    _check_warehouse_access(db, user, po.raw_warehouse_id, po.output_warehouse_id)
    op = next((o for o in po.operations if o.seq == seq), None)
    if op is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"المرحلة {seq} غير موجودة في هذا الأمر")
    if op.status == "done":
        raise HTTPException(status.HTTP_409_CONFLICT, "المرحلة مكتملة بالفعل")

    qty_done = q3(payload.qty_done)
    qty_scrapped = q3(payload.qty_scrapped)
    if qty_scrapped < 0:
        raise HTTPException(422, "كمية الهالك لا تكون سالبة")
    planned = dec(po.qty_planned)
    already_done = dec(op.qty_done) + dec(op.qty_scrapped)
    if already_done + qty_done + qty_scrapped > planned:
        raise HTTPException(422, f"الإجمالي يتجاوز الكمية المخططة للمرحلة ({q3(planned)})")

    # هالك المرحلة يُرحّل فورًا من WIP إلى مصروف الهالك على أساس متوسط تكلفة الوحدة
    company_id = db.info["company_id"]
    if qty_scrapped > 0:
        total_cost = _total_cost(po)
        unit_cost = (total_cost / planned) if planned else Decimal("0")
        scrap_cost = (unit_cost * qty_scrapped).quantize(Decimal("0.01"))
        if scrap_cost > 0:
            _inv, _var, scrap_acc, wip_acc = _mfg_accounts(db, company_id)
            AccountingEngine.create_entry(
                db=db,
                company_id=company_id,
                user_id=user.id,
                description=f"Production Order {po.code}: هالك مرحلة {op.name} ({q3(qty_scrapped)})",
                items=_stamped(
                    [
                        {"account_id": scrap_acc, "debit": scrap_cost, "credit": 0},
                        {"account_id": wip_acc, "debit": 0, "credit": scrap_cost},
                    ],
                    po,
                ),
                reference=po.code,
            )
        po.scrap_cost = dec(po.scrap_cost) + scrap_cost  # type: ignore

    # أجور تشغيل تلقائية من مركز العمل: (دقائق التشغيل للوحدة × الكمية) × تكلفة الساعة / 60
    auto_cost = None
    if qty_done > 0 and op.work_center_id is not None:
        wc = db.get(models.WorkCenter, op.work_center_id)
        hourly = dec(wc.hourly_cost) if wc and wc.hourly_cost is not None else Decimal("0")
        minutes = dec(op.run_minutes_per_unit or 0) * qty_done
        if hourly > 0 and minutes > 0:
            auto_cost = (hourly * minutes / 60).quantize(Decimal("0.01"))
            if auto_cost > 0:
                wip_acc = _mfg_accounts(db, company_id)[0]
                overhead_acc = _account_id_by_code(db, company_id, COST_ACCOUNT["overhead"])
                db.add(models.ProductionCost(
                    company_id=company_id,  # type: ignore
                    order_id=po.id,  # type: ignore
                    cost_type="overhead",  # type: ignore
                    amount=auto_cost,  # type: ignore
                    description=f"تشغيل تلقائي — {op.name} ({wc.name}): {q3(minutes)} دقيقة × {hourly}/ساعة",  # type: ignore
                    created_by=user.id,  # type: ignore
                ))
                AccountingEngine.create_entry(
                    db=db,
                    company_id=company_id,
                    user_id=user.id,
                    description=f"Production Order {po.code}: تشغيل {op.name} — {wc.name}",
                    items=_stamped(
                        [
                            {"account_id": wip_acc, "debit": auto_cost, "credit": 0},
                            {"account_id": overhead_acc, "debit": 0, "credit": auto_cost},
                        ],
                        po,
                    ),
                    reference=po.code,
                )

    if (payload.operator_name or "").strip():
        op.operator_name = payload.operator_name.strip()  # type: ignore
    if op.started_at is None:
        op.started_at = datetime.now(timezone.utc)  # type: ignore
    op.qty_done = dec(op.qty_done) + qty_done  # type: ignore
    op.qty_scrapped = dec(op.qty_scrapped) + qty_scrapped  # type: ignore
    if dec(op.qty_done) + dec(op.qty_scrapped) >= planned:
        op.status = "done"  # type: ignore
        # التحقق من طاقة مركز العمل (Capacity Check)
        if op.work_center and op.work_center.capacity_per_hour:
            total_minutes_needed = op.run_minutes_per_unit * dec(op.qty_done)
            if total_minutes_needed > (op.work_center.capacity_per_hour * 60 * 0.9):
                audit(db, user, "warning", "capacity", op.work_center, f"تحذير: تجاوز طاقة مركز العمل {op.work_center.name}")
        op.completed_at = datetime.now(timezone.utc)  # type: ignore
    elif op.status == "pending":
        op.status = "in_progress"  # type: ignore

    # كل المراحل اكتملت؟ لا نغلق الأمر تلقائيًا — الإنتاج النهائي يبقى عبر produce/close
    audit(db, user, "update", "production_order", po,
          f"تقدم مرحلة {op.name} من {po.code} — مكتمل {q3(qty_done)} · هالك {q3(qty_scrapped)}"
          + (f" · أجور تشغيل تلقائية {auto_cost}" if auto_cost else ""))
    db.commit()
    db.refresh(po)
    _consumptions_out(po)
    return _po_out(po)


@production_orders.post("/{order_id}/produce", response_model=schemas.ProductionOrderOut)
def produce_batch(
    order_id: int,
    payload: schemas.ProductionProduceIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """تسجيل إنتاج دفعة: إضافة الكمية لمخزن المنتج التام + تحديث تكلفة المنتج (متوسط مرجح) + قيد."""
    po = _locked_po_or_404(db, order_id)
    company_id = db.info["company_id"]
    product_probe = db.get(models.Product, po.product_id)
    is_backflush = product_probe is not None and bool(product_probe.backflush_enabled)  # type: ignore[union-attr]
    # Backflush: منتج مفعّل → الخامات تُصرف آليًا عند كل تسجيل إنتاج على الإنتاج
    # التراكمي (نمط Backflush القياسي — بلا صرف مسبق). التجميعات العميقة وبنود
    # المراحل مرفوضة صراحةً — تلك تستخدم الصرف المسبق (موثق في خارطة SAP).
    if po.status == "draft":
        if not is_backflush:
            raise HTTPException(status.HTTP_409_CONFLICT, "الإنتاج متاح فقط لأوامر قيد التنفيذ")
        po.status = "in_progress"  # type: ignore[assignment]
        audit(db, user, "update", "production_order", po, "backflush: تأكيد أمر مسودّة بالبدء بالإنتاج")
    if po.status != "in_progress":
        raise HTTPException(status.HTTP_409_CONFLICT, "الإنتاج متاح فقط لأوامر قيد التنفيذ")
    _check_warehouse_access(db, user, po.output_warehouse_id)
    qty = q3(payload.qty)
    remaining = dec(po.qty_planned) - dec(po.qty_produced) - dec(po.qty_scrapped)
    if qty > remaining:
        raise HTTPException(422, f"الكمية المطلوبة أكبر من المتبقي للتشغيل ({q3(remaining)})")

    # تخفيف الخامات (backflush): المطلوب التراكمي للإنتاج حتى الآن − المصروف سابقًا =
    # دلتا تُصرف الآن — كل دفعة لاحقة تُخفّف نصيبها بدل صفر (تدقيق 2026-11-19).
    if is_backflush:
        bom_items_src = list(po.item_snapshots) if po.item_snapshots else list(po.bom.items if po.bom else [])
        if any(it.operation_seq is not None for it in bom_items_src):
            raise HTTPException(422, "backflush لا يدعم الصرف المرحلي (بنود مرتبطة بعمليات) — استخدم الصرف المسبق")
        produced_total = dec(po.qty_produced) + qty
        requirements_total, _cost_t = _requirements_for(db, po, qty_override=q3(produced_total))
        if any(has_own_bom for _c, _r, _u, has_own_bom in requirements_total):
            raise HTTPException(
                422,
                "backflush غير متاح للمنتجات متعددة المستويات (مكونات لها BOM) — استخدم الصرف المسبق",
            )
        already: dict = {}
        for c in po.consumptions:
            already[c.component_id] = already.get(c.component_id, Decimal("0")) + dec(c.qty)
        delta_reqs = []
        for component, required, unit_cost, has_own_bom in requirements_total:
            delta = q3(required) - q3(already.get(component.id, Decimal("0")))
            if delta > 0:
                delta_reqs.append((component, delta, unit_cost, has_own_bom))
        if delta_reqs:
            _check_warehouse_access(db, user, po.raw_warehouse_id)
            wip_bf, inv_bf, _scrap_bf, _var_bf = _mfg_accounts(db, company_id)
            _issue_requirements(db, po, delta_reqs, wip_bf, inv_bf, user, label=" (backflush)")
            audit(db, user, "update", "production_order", po,
                  f"backflush: تخفيف خامات تراكمي — إجمالي المنتج {q3(produced_total)}")

    wip_acc, inventory_acc, scrap_acc, variance_acc = _mfg_accounts(db, company_id)

    # قفل صف المنتج قبل تحريك المخزون (عقد move_stock) — يمنع سباق التكلفة والمخزون
    product = db.query(models.Product).filter(models.Product.id == po.product_id).with_for_update().first()
    if product is None:
        raise HTTPException(422, "المنتج النهائي غير موجود")
    # تكلفة الوحدة المخصصة = إجمالي (الخامات + الأجور والأعباء) / الكمية المخططة —
    # في backflush: أساس التكلفة التراكمي − ما امتصته الدفعات السابقة، مقسومًا على كمية
    # الدفعة الفعلية (تكلفة الدفعة = نصيبها من التخفيف التراكمي — لا علاف زائف عند الإغلاق)
    planned = dec(po.qty_planned)
    if is_backflush:
        db.flush()  # سطور تخفيف backflush يجب أن تُرى قبل حساب الأساس (autoflush=False)
        cons_rows = db.query(models.ProductionConsumption).filter(models.ProductionConsumption.order_id == po.id).all()
        cost_basis = (
            sum((dec(r.qty) * dec(r.unit_cost) for r in cons_rows), Decimal("0"))
            + sum((dec(c.amount or 0) for c in po.costs), Decimal("0"))
        ).quantize(Decimal("0.01"))
        prior_batches_cost = sum(
            (dec(b.cost) for b in db.query(models.ProductionBatch).filter(models.ProductionBatch.order_id == po.id).all()),
            Decimal("0"),
        )
        unit_cost = ((cost_basis - prior_batches_cost) / qty).quantize(Decimal("0.0001")) if qty else Decimal("0")
    else:
        total_cost = _total_cost(po)
        unit_cost = (total_cost / planned) if planned else Decimal("0")
    batch_cost = (unit_cost * qty).quantize(Decimal("0.01"))

    # المنتجات الثانوية: قيمتها (بسعر تكلفتها) تخفّض ما يمتصه المنتج الرئيسي من WIP
    byproduct_rows: list = []
    bp_value = Decimal("0")
    for bp in (payload.byproducts or []):
        bp_product = db.get(models.Product, bp.product_id)
        if bp_product is None or bp_product.company_id != company_id:
            raise HTTPException(422, f"منتج ثانوي غير موجود: {bp.product_id}")
        bp_qty = q3(bp.qty)
        unit_value = dec(bp_product.cost_price).quantize(Decimal("0.01"))
        byproduct_rows.append((bp_product, bp_qty, unit_value))
        bp_value += bp_qty * unit_value
    bp_applied = min(bp_value, batch_cost).quantize(Decimal("0.01"))
    effective_batch_cost = (batch_cost - bp_applied).quantize(Decimal("0.01"))

    # متوسط مرجح لتكلفة المنتج (بالتكلفة الفعلية بعد خصم قيمة الثانوي)
    old_qty = dec(product.quantity)
    old_cost = dec(product.cost_price)
    new_total_qty = old_qty + qty
    if new_total_qty > 0:
        product.cost_price = ((old_qty * old_cost + effective_batch_cost) / new_total_qty).quantize(Decimal("0.01"))  # type: ignore

    move_stock(db, product, po.output_warehouse_id, qty, "production_receive", reference=po.code)

    if effective_batch_cost > 0:
        AccountingEngine.create_entry(
            db=db,
            company_id=company_id,
            user_id=user.id,
            description=f"Production Order {po.code}: إنتاج {q3(qty)}",
            items=_stamped(
                [
                    {"account_id": inventory_acc, "debit": effective_batch_cost, "credit": 0},
                    {"account_id": wip_acc, "debit": 0, "credit": effective_batch_cost},
                ],
                po,
            ),
            reference=po.code,
        )
    # قيمة الثانوي تدخل مخزونها من WIP مباشرة
    if bp_applied > 0:
        AccountingEngine.create_entry(
            db=db,
            company_id=company_id,
            user_id=user.id,
            description=f"Production Order {po.code}: منتجات ثانوية ({q3(qty)})",
            items=_stamped(
                [
                    {"account_id": inventory_acc, "debit": bp_applied, "credit": 0},
                    {"account_id": wip_acc, "debit": 0, "credit": bp_applied},
                ],
                po,
            ),
            reference=po.code,
        )

    po.qty_produced = dec(po.qty_produced) + qty  # type: ignore
    batch_seq = db.query(models.ProductionBatch).filter(models.ProductionBatch.order_id == po.id).count() + 1
    try:
        batch_no = f"{po.code}-B{batch_seq}"
        db.add(models.ProductionBatch(
            company_id=company_id,  # type: ignore
            order_id=po.id,  # type: ignore
            batch_no=batch_no,  # type: ignore
            qty=qty,  # type: ignore
            cost=effective_batch_cost,  # type: ignore
            operator_name=(payload.operator_name or "").strip() or None,  # type: ignore
        ))
        db.flush()
        # لوط المنتج النهائي بنفس رقم الدفعة: تتبع كامل + بوابة فحص الجودة عند البيع
        lot = (
            db.query(models.StockLot)
            .filter(
                models.StockLot.company_id == company_id,
                models.StockLot.product_id == po.product_id,
                models.StockLot.warehouse_id == po.output_warehouse_id,
                models.StockLot.lot_code == batch_no,
            )
            .with_for_update()
            .first()
        )
        if lot is None:
            db.add(models.StockLot(
                company_id=company_id,  # type: ignore
                product_id=po.product_id,  # type: ignore
                warehouse_id=po.output_warehouse_id,  # type: ignore
                lot_code=batch_no,  # type: ignore
                source="production",  # type: ignore
                reference=po.code,  # type: ignore
                qty_received=q3(qty),  # type: ignore
                qty_remaining=q3(qty),  # type: ignore
            ))
        else:
            lot.qty_remaining = Decimal(str(lot.qty_remaining or 0)) + q3(qty)  # type: ignore
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "تسجيل الإنتاج مكرر — أعد المحاولة")
    # المنتجات الثانوية: حركة مخزون + سجل على الأمر/الدفعة — مع القيمة المخصومة فعلاً من WIP
    # (توزيع نسبي لـbp_applied — أساس residual صحيح بدل افتراض القيمة الكاملة)
    bp_factor = (bp_applied / bp_value) if bp_value > 0 else Decimal("0")
    for bp_product, bp_qty, _uv in byproduct_rows:
        move_stock(db, bp_product, po.output_warehouse_id, bp_qty, "byproduct_receive", reference=batch_no)
        row_value = (bp_qty * dec(bp_product.cost_price).quantize(Decimal("0.01"))).quantize(Decimal("0.01"))
        db.add(models.ProductionByProduct(
            company_id=company_id,  # type: ignore
            order_id=po.id,  # type: ignore
            batch_id=None,  # type: ignore
            product_id=bp_product.id,  # type: ignore
            qty=bp_qty,  # type: ignore
            unit_value=dec(bp_product.cost_price).quantize(Decimal("0.01")),  # type: ignore
            value_applied=(row_value * bp_factor).quantize(Decimal("0.01")),  # type: ignore
        ))
    db.flush()  # صفوف الثانوي يجب أن تكون مرئية لحساب residual تحت autoflush=False

    # إغلاق حلقة التكلفة متعددة المستويات (تدقيق 2026-11-18 — خارطة SAP المرحلة 0):
    # هذا الأمر فرعي أُنشئ آليًا لمكوّن له BOM في أمر أب — مخروجاته (المجموعة الفرعية)
    # في مخزن خامات الأب (output = parent raw) لكن WIP الأب لم يتلقَّ قيمتها قط.
    # هنا: Dr WIP الأب / Cr المخزون بتكلفة الدفعة الفعلية + سطر استهلاك على الأب —
    # فتدخل تكلفة المجموعة الفرعية في تكلفة الأب الفعلية بدل سقوطها في العلاف.
    if po.parent_order_id and effective_batch_cost > 0:
        parent = (
            db.query(models.ProductionOrder)
            .filter(
                models.ProductionOrder.id == po.parent_order_id,
                models.ProductionOrder.company_id == company_id,
            )
            .first()
        )
        if parent is not None and parent.status == "in_progress":
            parent_wip_acc = _mfg_accounts(db, company_id)[0]
            AccountingEngine.create_entry(
                db=db,
                company_id=company_id,
                user_id=user.id,
                description=f"استهلاك مجموعة فرعية من أمر {po.code} في {parent.code} — دفعة {batch_no}",
                items=_stamped(
                    [
                        {"account_id": parent_wip_acc, "debit": effective_batch_cost, "credit": 0},
                        {"account_id": inventory_acc, "debit": 0, "credit": effective_batch_cost},
                    ],
                    parent,
                ),
                reference=parent.code,
            )
            child_unit = (effective_batch_cost / qty).quantize(Decimal("0.01")) if qty else Decimal("0")
            _record_consumption(db, company_id, parent.id, po.product_id, qty, child_unit)
            audit(db, user, "update", "production_order", parent,
                  f"استهلاك مجموعة فرعية: {po.product.name if po.product else po.product_id} × {q3(qty)} بتكلفة الدفعة {effective_batch_cost} (من {po.code})")
        elif parent is not None:
            audit(db, user, "update", "production_order", po,
                  f"أمر فرعي {po.code} أنتج دفعة والأب في حالة «{parent.status}» — لا يُحمل على WIP الأب (حالة موثقة)")

    if dec(po.qty_produced) + dec(po.qty_scrapped) >= planned:  # type: ignore
        po.status = "completed"  # type: ignore
        po.completed_at = datetime.now(timezone.utc)  # type: ignore
        # اكتمل الأمر: صفِّر WIP تمامًا — مع إعادة تقييم الناتج على الرف إن وصلت
        # تكلفة أبناء متأخرة، والباقي فروق. بدون هذا كان WIP يعلق فيه رصيد للأبد.
        _finalize_wip(db, po, user, f"Production Order {po.code}: فروق تصنيع (اكتمال تلقائي)")
    audit(db, user, "update", "production_order", po, f"إنتاج {q3(qty)} من {q3(planned)} — تكلفة الدفعة {batch_cost}")
    db.commit()
    db.refresh(po)
    _consumptions_out(po)
    return _po_out(po)


@production_orders.post("/{order_id}/close", response_model=schemas.ProductionOrderOut)
def close_production_order(
    order_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """إنهاء الأمر قبل إكمال الكمية: فروق التصنيع المتبقية تُرحّل لمصاريف متنوعة."""
    po = _locked_po_or_404(db, order_id)
    if po.status != "in_progress":
        raise HTTPException(status.HTTP_409_CONFLICT, "الإنهاء متاح فقط لأوامر قيد التنفيذ")

    # الفروق = رصيد WIP الفعلي المتبقي (خامات + أجور − دفعات مُرحّلة − هالك مُرحّل)
    # الطريقة القديمة (total − unit×produced) كانت تخصم الهالك مرتين وتُدين WIP برصيد سالب.
    # مع أبناء أنتجوا بعد دفعات الأب: نصيب الناتج على الرف يُعاد تقييمه أولًا (متأخرات التكلفة).
    variance = _wip_residual(db, po)
    _finalize_wip(db, po, user, f"Production Order {po.code}: فروق تصنيع")

    po.status = "completed"  # type: ignore
    po.completed_at = datetime.now(timezone.utc)  # type: ignore
    audit(db, user, "update", "production_order", po, f"إنهاء {po.code} — فروق {variance}")
    db.commit()
    db.refresh(po)
    _consumptions_out(po)
    return _po_out(po)


@production_orders.post("/{order_id}/fg-return", response_model=schemas.ProductionOrderOut)
def fg_return(
    order_id: int,
    payload: schemas.ProductionFgReturnIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """مرتجع تامة الصنع (إعادة شغل): كمية منتجة تعود WIP — Dr WIP / Cr المخزون
    بمتوسط تكلفة المنتج الحالي، وخصم لوط الدفعة المرجع منها، وتُعيد الأمر
    لـ«قيد التنفيذ» إن كان مكتملاً (تدقيق 2026-11-18: المرتجعات كانت غائبة)."""
    import os as _os
    po = _locked_po_or_404(db, order_id)
    if po.status not in ("in_progress", "completed"):
        raise HTTPException(status.HTTP_409_CONFLICT, "المرتجع متاح لأوامر قيد التنفيذ أو المكتملة فقط")
    qty = q3(payload.qty)
    produced = dec(po.qty_produced)
    if qty > produced:
        raise HTTPException(422, f"المرتجع أكبر من المنتج ({q3(produced)})")

    company_id = db.info["company_id"]
    product = db.query(models.Product).filter(models.Product.id == po.product_id).with_for_update().first()
    if product is None:
        raise HTTPException(422, "المنتج النهائي غير موجود")
    cost = (dec(product.cost_price) * qty).quantize(Decimal("0.01"))
    if cost <= 0:
        raise HTTPException(422, "تكلفة المنتج صفر — لا مرتجع بلا قيمة، صحّح تكلفة المنتج أولًا")

    # خصم من مخزن الناتج (move_stock يمنع السالب) — السبب يوثق بالحركة
    move_stock(db, product, po.output_warehouse_id, -qty, "production_fg_return", reference=po.code,
               reason_note=(payload.reason or "")[:200] or None)
    # خصم لوط الدفعة: المحدد بالمرجع أو آخر دفعة منتجة ذات رصيد — إعادة الشغل تستلم لوطًا جديدًا
    lot_q = (
        db.query(models.StockLot)
        .filter(
            models.StockLot.company_id == company_id,
            models.StockLot.product_id == po.product_id,
            models.StockLot.warehouse_id == po.output_warehouse_id,
            models.StockLot.source == "production",
        )
    )
    target_lot = (
        lot_q.filter(models.StockLot.lot_code == payload.batch_no).with_for_update().first()
        if payload.batch_no
        else lot_q.filter(models.StockLot.qty_remaining > 0).order_by(models.StockLot.id.desc()).with_for_update().first()
    )
    if target_lot is not None:
        target_lot.qty_remaining = max(Decimal("0"), Decimal(str(target_lot.qty_remaining or 0)) - qty)  # type: ignore

    _wip, inventory_acc, _scrap, _var = _mfg_accounts(db, company_id)
    AccountingEngine.create_entry(
        db=db,
        company_id=company_id,
        user_id=user.id,
        description=f"Production Order {po.code}: مرتجع تامة الصنع {q3(qty)}" + (f" — {payload.reason}" if payload.reason else ""),
        items=_stamped(
            [
                {"account_id": _wip, "debit": cost, "credit": 0},
                {"account_id": inventory_acc, "debit": 0, "credit": cost},
            ],
            po,
        ),
        reference=po.code,
    )
    po.qty_produced = produced - qty  # type: ignore[assignment]
    if po.status == "completed" and dec(po.qty_produced) + dec(po.qty_scrapped) < dec(po.qty_planned):  # type: ignore[operator]
        po.status = "in_progress"  # type: ignore[assignment]  # إعادة الشغل تُعيد الأمر للتنفيذ
    audit(db, user, "fg_return", "production_order", po, f"مرتجع تامة الصنع {q3(qty)} — قيمة {cost}" + (f" · {payload.reason}" if payload.reason else ""))
    db.commit()
    db.refresh(po)
    _consumptions_out(po)
    return _po_out(po)


@production_orders.post("/{order_id}/material-return", response_model=schemas.ProductionOrderOut)
def material_return(
    order_id: int,
    payload: schemas.ProductionMaterialReturnIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """إرجاع مواد جزئي من أمر قيد التنفيذ إلى مخزن الخامات (تدقيق 2026-11-18 —
    كان الإلغاء كله-أو-لا-شيء): Dr المخزون / Cr WIP بتكلفة الاستهلاك الأصلية،
    وخصم الاستهلاك واللوطات المرتبطة — والفروق النهائية يعالجها قيد الإغلاق.
    يعكس قيم الوحدات الأخيرة المصروفة (LIFO عكسي) ليبقى WIP متسقًا مع الدفعات المنتجة."""
    po = _locked_po_or_404(db, order_id)
    if po.status != "in_progress":
        raise HTTPException(status.HTTP_409_CONFLICT, "إرجاع المواد متاح لأوامر قيد التنفيذ فقط")
    company_id = db.info["company_id"]
    component = db.query(models.Product).filter(
        models.Product.id == payload.component_id,
        models.Product.company_id == company_id,
    ).with_for_update().first()
    if component is None:
        raise HTTPException(422, f"المكوّن {payload.component_id} غير موجود")
    qty = q3(payload.qty)
    cons = [c for c in po.consumptions if c.component_id == payload.component_id]
    consumed = sum((dec(c.qty) for c in cons), Decimal("0"))
    if qty > consumed:
        raise HTTPException(409, f"المُستهلك من هذا المكوّن {q3(consumed)} فقط — المرتجع {q3(qty)} أكبر")

    wip_acc, inventory_acc, _scrap, _var = _mfg_accounts(db, company_id)
    returned_value = Decimal("0")
    remaining = qty
    # عكس الأحدث أولًا (LIFO عكسي على سطور الاستهلاك) — الدفعات المنتجة سابقة بثبات
    for c in reversed(cons):
        if remaining <= 0:
            break
        take = min(dec(c.qty), remaining)
        value = (take * dec(c.unit_cost)).quantize(Decimal("0.01"))
        returned_value += value
        move_stock(db, component, po.raw_warehouse_id, take, "production_material_return", reference=po.code,
                   reason_note=(payload.reason or "")[:200] or None)
        # خصم اللوطات المرتبطة بهذا السطر (آخر خصم أولًا — LIFO على ConsumptionLot)
        cl_rows = (
            db.query(models.ConsumptionLot)
            .filter(
                models.ConsumptionLot.order_id == po.id,
                models.ConsumptionLot.component_id == payload.component_id,
            )
            .order_by(models.ConsumptionLot.id.desc())
            .all()
        )
        cl_remaining = take
        for cl in cl_rows:
            if cl_remaining <= 0:
                break
            give = min(dec(cl.qty), cl_remaining)
            # قفل اللوط المستعاد — مسار البيع يقفل اللوطات عند الخصم (منع lost-update)
            lot = db.query(models.StockLot).filter(models.StockLot.id == cl.lot_id).with_for_update().first()
            if lot is not None:
                lot.qty_remaining = Decimal(str(lot.qty_remaining or 0)) + give  # type: ignore
            cl.qty = dec(cl.qty) - give  # type: ignore[assignment]
            cl_remaining -= give
            if dec(cl.qty) <= 0:
                db.delete(cl)
        if dec(c.qty) <= take:
            db.delete(c)
        else:
            c.qty = dec(c.qty) - take  # type: ignore[assignment]
        remaining -= take
    if returned_value <= 0:
        raise HTTPException(422, "لا قيمة مُرجعة — تحقق من استهلاك هذا المكوّن")
    AccountingEngine.create_entry(
        db=db,
        company_id=company_id,
        user_id=user.id,
        description=f"Production Order {po.code}: إرجاع مواد {component.sku} × {q3(qty)}" + (f" — {payload.reason}" if payload.reason else ""),
        items=_stamped(
            [
                {"account_id": inventory_acc, "debit": returned_value, "credit": 0},
                {"account_id": wip_acc, "debit": 0, "credit": returned_value},
            ],
            po,
        ),
        reference=po.code,
    )
    audit(db, user, "material_return", "production_order", po,
          f"إرجاع مواد {component.sku} × {q3(qty)} — قيمة {returned_value}" + (f" · {payload.reason}" if payload.reason else ""))
    db.commit()
    db.refresh(po)
    _consumptions_out(po)
    return _po_out(po)
