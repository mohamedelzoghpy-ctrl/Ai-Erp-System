"""تكلفة أوامر التشغيل: بطاقة التشغيل وتكاليف الإنتاج وإلغاء الأوامر — مقسّم من orders.py (تدقيق 2026-11-21)."""



from ..shared import visible_orders
from .common import (

    AccountingEngine,

    COST_ACCOUNT,

    COST_LABEL,

    Depends,

    HTTPException,

    Response,

    Session,

    _account_id_by_code,

    _consumptions_out,

    _costs_total,

    _locked_po_or_404,

    _materials_cost,

    _mfg_accounts,

    _po_full_out,

    _stamped,

    _total_cost,

    audit,

    dec,

    get_current_user,

    get_db,

    link_party_coa,

    models,

    production_orders,

    q3,

    require_manager,

    schemas,

    status,

)


@production_orders.get("/{order_id}/print-card", response_class=Response)
def print_production_card(order_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    """بطاقة أمر التصنيع للطباعة (HTML بالعربية RTL): بيانات الأمر + الخامات + المراحل + الدفعات."""
    po = visible_orders(db, db.query(models.ProductionOrder)).filter_by(id=order_id).first()
    if po is None or po.company_id != db.info["company_id"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Production order {order_id} not found")
    _consumptions_out(po)
    for op in po.operations:
        op.work_center_name = op.work_center.name if op.work_center else None  # type: ignore[attr-defined]

    def esc(value) -> str:
        return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    status_label = {"draft": "مسودة", "in_progress": "قيد التنفيذ", "completed": "مكتمل", "cancelled": "ملغي"}.get(po.status, po.status)
    rows_items = ""
    for c in po.consumptions:
        rows_items += f"<tr><td>{esc(c.component_name)}</td><td>{esc(c.component_unit or '—')}</td><td>{q3(c.qty)}</td><td>{dec(c.unit_cost)}</td><td>{dec(c.qty) * dec(c.unit_cost):.2f}</td></tr>"
    if not rows_items:
        rows_items = "<tr><td colspan='5' style='text-align:center;color:#888'>لم يتم صرف خامات بعد</td></tr>"
    rows_ops = ""
    for op in po.operations:
        rows_ops += f"<tr><td>{op.seq}</td><td>{esc(op.name)}</td><td>{esc(op.work_center_name or '—')}</td><td>{q3(op.run_minutes_per_unit)}</td><td>{esc({'pending': 'لم تبدأ', 'in_progress': 'قيد التنفيذ', 'done': 'مكتملة'}.get(op.status, op.status))}</td></tr>"
    if not rows_ops:
        rows_ops = "<tr><td colspan='5' style='text-align:center;color:#888'>لا يوجد مسار تشغيل</td></tr>"
    rows_batches = ""
    for b in po.batches:
        qc = {"pending": "قيد الفحص", "passed": "معتمدة", "rejected": "مرفوضة"}.get(b.qc_status, b.qc_status)
        rows_batches += f"<tr><td>{esc(b.batch_no)}</td><td>{q3(b.qty)}</td><td>{dec(b.cost):.2f}</td><td>{esc(qc)}</td></tr>"
    if not rows_batches:
        rows_batches = "<tr><td colspan='4' style='text-align:center;color:#888'>لا توجد دفعات</td></tr>"

    html = f"""<!DOCTYPE html><html lang="ar" dir="rtl"><head><meta charset="utf-8">
<title>بطاقة أمر تصنيع {esc(po.code)}</title>
<style>
body{{font-family:'Segoe UI',Tahoma,sans-serif;margin:24px;color:#111}}
h1{{font-size:20px;margin:0 0 4px}} h2{{font-size:15px;margin:18px 0 6px;border-bottom:2px solid #2563eb;padding-bottom:3px}}
.meta{{display:flex;gap:18px;flex-wrap:wrap;font-size:13px;background:#f1f5f9;padding:10px;border-radius:8px}}
table{{width:100%;border-collapse:collapse;font-size:13px}}
th,td{{border:1px solid #cbd5e1;padding:6px 8px;text-align:right}}
th{{background:#e2e8f0}}
.totals{{margin-top:14px;font-size:14px;display:flex;gap:20px;flex-wrap:wrap;background:#f8fafc;padding:10px;border-radius:8px;border:1px solid #e2e8f0}}
@media print{{body{{margin:8px}}}}
</style></head><body>
<h1>بطاقة أمر تصنيع — {esc(po.code)}</h1>
<div class="meta">
<span><b>المنتج:</b> {esc(po.product.name if po.product else '')}</span>
<span><b>الحالة:</b> {esc(status_label)}</span>
<span><b>المخطط:</b> {q3(po.qty_planned)}</span>
<span><b>المنتج:</b> {q3(po.qty_produced)}</span>
<span><b>الهالك:</b> {q3(po.qty_scrapped)}</span>
<span><b>مخزن الخامات:</b> {esc(po.raw_warehouse.name if po.raw_warehouse else '—')}</span>
<span><b>مخزن الناتج:</b> {esc(po.output_warehouse.name if po.output_warehouse else '—')}</span>
<span><b>المورد الصناعي:</b> {esc(po.subcontractor.name if po.subcontractor else '—')}</span>
<span><b>خط الإنتاج:</b> {esc(po.production_line.name if po.production_line else '—')}</span>
<span><b>تاريخ الجدولة:</b> {esc(po.scheduled_date or '—')}</span>
</div>
<h2>الخامات المصروفة</h2>
<table><thead><tr><th>المكوّن</th><th>الوحدة</th><th>الكمية</th><th>تكلفة الوحدة</th><th>الإجمالي</th></tr></thead><tbody>{rows_items}</tbody></table>
<h2>مسار التشغيل</h2>
<table><thead><tr><th>#</th><th>المرحلة</th><th>مركز التشغيل</th><th>دقائق/وحدة</th><th>الحالة</th></tr></thead><tbody>{rows_ops}</tbody></table>
<h2>دفعات الإنتاج</h2>
<table><thead><tr><th>رقم الدفعة</th><th>الكمية</th><th>التكلفة</th><th>الفحص</th></tr></thead><tbody>{rows_batches}</tbody></table>
<div class="totals">
<span>الخامات: <b>{_materials_cost(po):.2f} ج.م</b></span>
<span>الأجور والأعباء: <b>{_costs_total(po):.2f} ج.م</b></span>
<span>إجمالي التكلفة: <b>{_total_cost(po):.2f} ج.م</b></span>
</div>
{('<p style="font-size:13px"><b>ملاحظات:</b> ' + esc(po.notes).replace(chr(10), '<br>') + '</p>') if po.notes else ''}
<script>window.onload=function(){{window.printed=true;window.print()}}</script>
</body></html>"""
    return Response(content=html, media_type="text/html; charset=utf-8")


@production_orders.post("/{order_id}/costs", response_model=schemas.ProductionOrderOut)
def add_production_cost(
    order_id: int,
    payload: schemas.ProductionCostIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """إضافة أجور تشغيل أو أعباء غير مباشرة على أمر التصنيع: مدين WIP / دائن حساب الاستحقاق."""
    po = _locked_po_or_404(db, order_id)
    if po.status in ("completed", "closed", "cancelled"):
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن إضافة تكاليف لأمر مكتمل أو مغلق")

    company_id = db.info["company_id"]
    wip_acc, _inv, _scrap, _var = _mfg_accounts(db, company_id)  # خرائط الشركة — لا ثوابت
    if payload.cost_type == "subcontract":
        if po.subcontractor_id is None:
            raise HTTPException(422, "تكلفة التصنيع الخارجي تتطلب تحديد مورد التصنيع الخارجي على الأمر")
        supplier = db.get(models.Supplier, po.subcontractor_id)
        link_party_coa(db, supplier, company_id, is_customer=False)
        credit_acc = supplier.chart_account_id
        if credit_acc is None:
            raise HTTPException(422, "لا يوجد حساب محاسبي مرتبط بالمورد")
    else:
        credit_acc = _account_id_by_code(db, company_id, COST_ACCOUNT[payload.cost_type])

    cost = models.ProductionCost(
        company_id=company_id,  # type: ignore
        order_id=po.id,  # type: ignore
        cost_type=payload.cost_type,  # type: ignore
        amount=payload.amount,  # type: ignore
        description=(payload.description or "").strip() or None,  # type: ignore
        created_by=user.id,  # type: ignore
    )
    db.add(cost)
    db.flush()

    AccountingEngine.create_entry(
        db=db,
        company_id=company_id,
        user_id=user.id,
        description=f"Production Order {po.code}: {COST_LABEL[payload.cost_type]}",
        items=_stamped(
            [
                {"account_id": wip_acc, "debit": payload.amount, "credit": 0},
                {"account_id": credit_acc, "debit": 0, "credit": payload.amount},
            ],
            po,
        ),
        reference=po.code,
    )
    audit(db, user, "create", "production_cost", cost, f"{COST_LABEL[payload.cost_type]} {payload.amount} على {po.code}")
    db.commit()
    db.refresh(po)
    return _po_full_out(po)


@production_orders.delete("/{order_id}/costs/{cost_id}", response_model=schemas.ProductionOrderOut)
def delete_production_cost(
    order_id: int,
    cost_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """حذف تكلفة مضافة: عكس قيدها (مدين حساب الاستحقاق / دائن WIP)."""
    po = _locked_po_or_404(db, order_id)
    cost = db.get(models.ProductionCost, cost_id)
    if cost is None or cost.order_id != po.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Cost {cost_id} not found")
    if po.status in ("completed", "closed", "cancelled"):
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن حذف تكاليف لأمر مكتمل أو مغلق")

    company_id = db.info["company_id"]
    wip_acc, _inv, _scrap, _var = _mfg_accounts(db, company_id)  # خرائط الشركة — لا ثوابت
    if cost.cost_type == "subcontract":
        supplier = db.get(models.Supplier, po.subcontractor_id) if po.subcontractor_id else None
        credit_acc = supplier.chart_account_id if supplier else None
        if credit_acc is None:
            raise HTTPException(422, "لا يمكن عكس قيد التصنيع الخارجي — المورد بلا حساب محاسبي مرتبط")
    else:
        credit_acc = _account_id_by_code(db, company_id, COST_ACCOUNT[cost.cost_type])
    AccountingEngine.create_entry(
        db=db,
        company_id=company_id,
        user_id=user.id,
        description=f"Production Order {po.code}: حذف {COST_LABEL[cost.cost_type]}",
        items=_stamped(
            [
                {"account_id": credit_acc, "debit": cost.amount, "credit": 0},
                {"account_id": wip_acc, "debit": 0, "credit": cost.amount},
            ],
            po,
        ),
        reference=po.code,
    )
    audit(db, user, "delete", "production_cost", cost, f"حذف {COST_LABEL[cost.cost_type]} {cost.amount} من {po.code}")
    db.delete(cost)
    db.commit()
    db.refresh(po)
    return _po_full_out(po)


@production_orders.delete("/{order_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_production_order(
    order_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    po = visible_orders(db, db.query(models.ProductionOrder)).filter_by(id=order_id).first()
    if po is None or po.company_id != db.info["company_id"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Production order {order_id} not found")
    if po.status != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, "الحذف متاح فقط لأوامر في حالة مسودة")
    audit(db, user, "delete", "production_order", po, f"{po.code}")
    db.delete(po)
    db.commit()
    return None
