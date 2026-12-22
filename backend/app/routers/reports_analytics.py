"""التحليلات التنفيذية — الموجة الثلاث: لوحة قرار + مقارنة فترات + منشئ تقارير مخصص
+ تنبيهات آلية + أعمار ديون مقارنة.

كل الأرقام محسوبة في SQL من البيانات الفعلية (مبيعات مؤكدة · قيود مُرحّلة ·
أرصدة حقيقية) — لا أرقام تقديرية. عزل الشركات تلقائي عبر جلسة القاعدة."""
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response as FastResponse
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import exports, models
from ..database import get_db
from ..deps import get_current_user, require_manager
from . import reports as reports_router

router = APIRouter(prefix="/reports", tags=["Analytics"])

TWO = Decimal("0.01")
ZERO = Decimal("0")


def _q(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(TWO)


def _pct(cur: Decimal, prev: Decimal) -> Optional[float]:
    """نسبة التغير % — None عندما لا يقارن بمرجع صفري."""
    if prev == 0:
        return None
    return round(float((cur - prev) / prev * 100), 1)


def _month_bounds(year: int, month: int) -> tuple[datetime, datetime]:
    start = datetime(year, month, 1, tzinfo=timezone.utc)
    y, m = (year + 1, 1) if month == 12 else (year, month + 1)
    end = datetime(y, m, 1, tzinfo=timezone.utc)
    return start, end


def _month_name(month: int) -> str:
    return ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
            "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"][month - 1]


# ================================================================ 1) اللوحة التنفيذية
def _rev_exp(db: Session, start: datetime, end: datetime) -> tuple[Decimal, Decimal]:
    """الإيراد والمصروف من القيود الفعلية في فترة."""
    JI, JE, CA = models.JournalItem, models.JournalEntry, models.ChartAccount
    base = (
        db.query(JI, CA.type)
        .join(JE, JE.id == JI.entry_id)
        .join(CA, CA.id == JI.account_id)
        .filter(CA.is_group.is_(False))
    )
    rev = exp = ZERO
    for item, acc_type in base.filter(JE.date >= start.date(), JE.date <= end.date()).all():
        d, c = _q(item.debit), _q(item.credit)
        if acc_type == "revenue":
            rev += c - d
        elif acc_type == "expense":
            exp += d - c
    return rev, exp


def _sales_total(db: Session, start: datetime, end: datetime) -> Decimal:
    SO = models.SalesOrder
    total = db.query(func.coalesce(func.sum(func.coalesce(SO.subtotal, SO.total_amount)), 0)).filter(
        SO.status == "confirmed", SO.updated_at >= start, SO.updated_at < end
    ).scalar()
    return _q(total)


def _budget_snapshot(db: Session) -> Optional[dict]:
    """مؤشر تحقق الموازنة لهذا الشهر: إجمالي موازنة الشهر مقابل فعليه من القيود المُرحّلة."""
    from .budgets import _budget_report

    today = datetime.now(timezone.utc).date()
    budget = db.query(models.Budget).filter(models.Budget.year == today.year).first()
    if budget is None:
        return None
    rep = _budget_report(db, budget)
    idx = today.month - 1
    month_budget = sum((a["months"][idx]["budget"] for a in rep["accounts"] if a["months"][idx] is not None), ZERO)
    month_actual = sum((a["months"][idx]["actual"] for a in rep["accounts"] if a["months"][idx] is not None), ZERO)
    utilization = None
    if month_budget > 0:
        utilization = round(float(month_actual / month_budget * 100), 1)
    return {"year": today.year, "month_budget": _q(month_budget), "month_actual": _q(month_actual),
            "utilization_pct": utilization}


def _exec_alerts(db: Session) -> dict:
    """عدد التنبيهات الحية من القواعد النشطة — يلخص لبطاقة الحالة الحمراء."""
    counts: dict = {}
    for rule in db.query(models.AlertRule).filter(models.AlertRule.active.is_(True)).all():
        items = _evaluate_alert(db, rule)
        if items:
            counts[rule.kind] = counts.get(rule.kind, 0) + len(items)
    return counts


@router.get("/exec")
def executive_dashboard(
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    """لوحة القرار التنفيذية: سيولة · مبيعات مع اتجاه · أعلى عملاء وأصناف ·
    متأخرات · صافي ربح الشهر مع اتجاهه · إنذارات حية."""
    today = datetime.now(timezone.utc).date()
    now = datetime.now(timezone.utc)
    month_start = today.replace(day=1)
    ms, me = _month_bounds(month_start.year, month_start.month)
    prev_y, prev_m = (month_start.year - 1, 12) if month_start.month == 1 else (month_start.year, month_start.month - 1)
    ps, pe = _month_bounds(prev_y, prev_m)

    cash = db.query(func.coalesce(func.sum(models.Safe.balance), 0)).filter(models.Safe.is_active.is_(True)).scalar()
    banks = db.query(func.coalesce(func.sum(models.Bank.balance), 0)).filter(models.Bank.is_active.is_(True)).scalar()
    cash, banks = _q(cash), _q(banks)

    day_s, day_e = datetime(today.year, today.month, today.day, tzinfo=timezone.utc), now
    pday = today - timedelta(days=1)
    pday_s, pday_e = datetime(pday.year, pday.month, pday.day, tzinfo=timezone.utc), datetime(today.year, today.month, today.day, tzinfo=timezone.utc)
    sales_today, sales_yday = _sales_total(db, day_s, day_e), _sales_total(db, pday_s, pday_e)
    sales_month, sales_prev = _sales_total(db, ms, me), _sales_total(db, ps, pe)

    rev_m, exp_m = _rev_exp(db, ms, me)
    rev_p, exp_p = _rev_exp(db, ps, pe)
    profit_m, profit_p = rev_m - exp_m, rev_p - exp_p

    # أعلى 5 عملاء وأصناف في الشهر الحالي (مبيعات مؤكدة)
    SO, SI, C, P = models.SalesOrder, models.SalesOrderItem, models.Customer, models.Product
    in_month = (SO.status == "confirmed", SO.updated_at >= ms, SO.updated_at < me)
    top_customers = (
        db.query(C.name, func.count(SO.id), func.coalesce(func.sum(func.coalesce(SO.subtotal, SO.total_amount)), 0))
        .join(C, C.id == SO.customer_id).filter(*in_month)
        .group_by(C.name).order_by(func.sum(func.coalesce(SO.subtotal, SO.total_amount)).desc()).limit(5).all()
    )
    top_products = (
        db.query(P.sku, P.name, func.coalesce(func.sum(SI.quantity), 0), func.coalesce(func.sum(SI.quantity * SI.unit_price), 0))
        .select_from(SI).join(SO, SO.id == SI.order_id).join(P, P.id == SI.product_id).filter(*in_month)
        .group_by(P.sku, P.name).order_by(func.sum(SI.quantity * SI.unit_price).desc()).limit(5).all()
    )

    # المتأخرات: أعمار الذمم المدينة — أعمار من 31 يومًا وأكثر
    aging_report = __import__("app.accounts", fromlist=["build_aging"]).build_aging(db, "customer")
    overdue_amount = _q(aging_report.total_d31_60 + aging_report.total_d61_90 + aging_report.total_d90_plus)
    overdue_count = sum(1 for r in aging_report.rows if (r.d31_60 + r.d61_90 + r.d90_plus) > 0)

    # إجمالي قيمة الإنتاج الجاري (WIP)
    company_id = db.info["company_id"]
    wip_val = db.query(func.sum(models.ProductionOrder.qty_planned * models.Product.cost_price)).join(models.Product, models.Product.id == models.ProductionOrder.product_id).filter(
        models.ProductionOrder.company_id == company_id, models.ProductionOrder.status == 'in_progress').scalar() or ZERO

    return {
        "generated_at": now.isoformat(),
        "liquidity": {"cash": cash, "banks": banks, "total": cash + banks},
        "manufacturing": {"wip_value": _q(wip_val)}, # قسم التصنيع المدمج
        "sales": {
            "today": sales_today, "yesterday": sales_yday, "today_delta_pct": _pct(sales_today, sales_yday),
            "month": sales_month, "prev_month": sales_prev, "month_delta_pct": _pct(sales_month, sales_prev),
        },
        "profit": {"month": _q(profit_m), "prev_month": _q(profit_p), "delta_pct": _pct(_q(profit_m), _q(profit_p))},
        "receivables": {"overdue_amount": overdue_amount, "overdue_customers": overdue_count},
        "top_customers": [
            {"name": n, "orders": int(o), "total": _q(t)} for n, o, t in top_customers
        ],
        "budget": _budget_snapshot(db),
        "top_products": [
            {"sku": s, "name": n, "quantity": _q(q), "revenue": _q(r)} for s, n, q, r in top_products
        ],
        "alerts": _exec_alerts(db),
    }


@router.get("/exec/xlsx")
def executive_dashboard_xlsx(
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    d = executive_dashboard(db=db, _=_)
    tables = [(
        "اللوحة التنفيذية",
        ["المؤشر", "القيمة", "المقارنة", "التغير %"],
        [
            [("text", "السيولة النقدية (خزائن)"), ("money", d["liquidity"]["cash"]), ("text", ""), ("text", "")],
            [("text", "أرصدة البنوك"), ("money", d["liquidity"]["banks"]), ("text", ""), ("text", "")],
            [("text", "إجمالي السيولة"), ("money", d["liquidity"]["total"]), ("text", ""), ("text", "")],
            [("text", "مبيعات اليوم"), ("money", d["sales"]["today"]), ("text", f"أمس: {d['sales']['yesterday']}"), ("text", d["sales"]["today_delta_pct"] if d["sales"]["today_delta_pct"] is not None else "—")],
            [("text", "مبيعات الشهر"), ("money", d["sales"]["month"]), ("text", f"الشهر السابق: {d['sales']['prev_month']}"), ("text", d["sales"]["month_delta_pct"] if d["sales"]["month_delta_pct"] is not None else "—")],
            [("text", "صافي ربح الشهر"), ("money", d["profit"]["month"]), ("text", f"الشهر السابق: {d['profit']['prev_month']}"), ("text", d["profit"]["delta_pct"] if d["profit"]["delta_pct"] is not None else "—")],
            [("text", "ديون متأخرة (+30 يوم)"), ("money", d["receivables"]["overdue_amount"]), ("text", f"عملاء: {d['receivables']['overdue_customers']}"), ("text", "")],
        ],
    ), (
        "أعلى 5 عملاء",
        ["العميل", "عدد الأوامر", "الإجمالي"],
        [[("text", c["name"]), ("int", c["orders"]), ("money", c["total"])] for c in d["top_customers"]],
    ), (
        "أعلى 5 أصناف",
        ["الكود", "الصنف", "الكمية", "الإيراد"],
        [[("text", p["sku"]), ("text", p["name"]), ("money", p["quantity"]), ("money", p["revenue"])] for p in d["top_products"]],
    )]
    content = exports.build_tables_xlsx("اللوحة التنفيذية", "قرار-محورة — من البيانات الفعلية", tables)
    return FastResponse(content=content, media_type=exports.XLSX_MIME,
                        headers={"Content-Disposition": 'attachment; filename="executive-dashboard.xlsx"'})


@router.get("/pending-actions")
def pending_actions(
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    """صفحة «بانتظار إجراء» الموحدة: أوامر شراء مسودة بانتظار الاستلام ·
    قيود محاسبية بانتظار الاعتماد · حالة رخصة الشركة — عدّادات كاملة
    + أحدث 5 بنود لكل قسم بروابط الانتقال."""
    from datetime import date as _date

    company_id = db.info["company_id"]

    po_total = int(
        db.query(func.count(models.PurchaseOrder.id))
        .filter(models.PurchaseOrder.company_id == company_id, models.PurchaseOrder.status == "draft")
        .scalar()
        or 0
    )
    pos = (
        db.query(models.PurchaseOrder)
        .filter(models.PurchaseOrder.company_id == company_id, models.PurchaseOrder.status == "draft")
        .order_by(models.PurchaseOrder.id.desc())
        .limit(5)
        .all()
    )
    po_items = [
        {
            "id": po.id,
            "supplier": po.supplier.name if po.supplier is not None else f"#{po.supplier_id}",
            "total": _q(po.total_amount),
            "date": po.created_at.date().isoformat() if po.created_at else None,
        }
        for po in pos
    ]

    je_total = int(
        db.query(func.count(models.JournalEntry.id))
        .filter(models.JournalEntry.company_id == company_id, models.JournalEntry.status == "pending_approval")
        .scalar()
        or 0
    )
    jes = (
        db.query(models.JournalEntry)
        .filter(models.JournalEntry.company_id == company_id, models.JournalEntry.status == "pending_approval")
        .order_by(models.JournalEntry.id.desc())
        .limit(5)
        .all()
    )
    # أسماء المنشئين (لا توجد علاقة creator على JournalEntry — نجمعها يدويًا)
    creator_ids = {je.created_by for je in jes if je.created_by}
    creator_names = {
        u.id: (u.full_name or u.username)
        for u in db.query(models.User).filter(models.User.id.in_(creator_ids)).all()
    } if creator_ids else {}
    je_items = [
        {
            "id": je.id,
            "description": je.description,
            "total": _q(sum(Decimal(str(it.debit or 0)) for it in je.items)),
            "date": je.date.isoformat() if je.date else None,
            "created_by": creator_names.get(je.created_by) if je.created_by else None,
        }
        for je in jes
    ]

    comp = db.get(models.Company, company_id)
    license_info: dict | None = None
    if comp is not None and comp.license_until is not None:
        days = (comp.license_until - _date.today()).days
        license_info = {
            "until": comp.license_until.isoformat(),
            "days_left": days,
            "expired": days < 0,
            "expiring": 0 <= days <= 30,
        }

    # متابعات CRM متأخرة: موعد المتابعة تجاوز والقائد ما زال مفتوحًا
    open_statuses = ("new", "contacted", "qualified")
    now = datetime.now(timezone.utc)
    leads_total = int(
        db.query(func.count(models.CrmLead.id))
        .filter(
            models.CrmLead.company_id == company_id,
            models.CrmLead.status.in_(open_statuses),
            models.CrmLead.next_follow_up_at.isnot(None),
            models.CrmLead.next_follow_up_at < now,
        )
        .scalar()
        or 0
    )
    leads = (
        db.query(models.CrmLead)
        .filter(
            models.CrmLead.company_id == company_id,
            models.CrmLead.status.in_(open_statuses),
            models.CrmLead.next_follow_up_at.isnot(None),
            models.CrmLead.next_follow_up_at < now,
        )
        .order_by(models.CrmLead.next_follow_up_at)
        .limit(5)
        .all()
    )
    rep_names = {
        r.id: r.name
        for r in db.query(models.SalesRep).filter(models.SalesRep.company_id == company_id).all()
    } if leads else {}
    lead_items = [
        {
            "id": l.id,
            "code": l.code,
            "name": l.company_name or l.name,
            "status": l.status,
            "expected": _q(l.expected_value or 0),
            "due": l.next_follow_up_at.strftime("%Y-%m-%d") if l.next_follow_up_at else None,
            "rep": rep_names.get(l.assigned_rep_id),
        }
        for l in leads
    ]

    return {
        "pos": {"count": po_total, "items": po_items, "link": "/purchase-orders"},
        "jes": {"count": je_total, "items": je_items, "link": "/accounting"},
        "leads": {"count": leads_total, "items": lead_items, "link": "/crm"},
        "license": license_info,
        "total": po_total + je_total + leads_total
        + (1 if license_info and (license_info["expired"] or license_info["expiring"]) else 0),
    }


# ================================================================ 2) مقارنة الفترات
@router.get("/comparison")
def period_comparison(
    year: Optional[int] = Query(None, ge=2000, le=2100),
    month: Optional[int] = Query(None, ge=1, le=12),
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    """مقارنة الشهر × السابق × نفس الشهر العام الماضي: مبيعات · مشتريات مستلمة ·
    إيراد/مصروف/صافي ربح · تحصيلات وسدادات نقدية — بنسب التغير."""
    today = datetime.now(timezone.utc).date()
    y, m = year or today.year, month or today.month
    cs, ce = _month_bounds(y, m)
    py, pm = (y - 1, 12) if m == 1 else (y, m - 1)
    ps, pe = _month_bounds(py, pm)
    ys, ye = _month_bounds(y - 1, m)

    PO, PAY = models.PurchaseOrder, models.Payment

    def sales(s, e): return _sales_total(db, s, e)

    def purchases(s, e):
        t = db.query(func.coalesce(func.sum(PO.total_amount), 0)).filter(
            PO.status == "received", PO.updated_at >= s, PO.updated_at < e).scalar()
        return _q(t)

    def pay(s, e, kind):
        t = db.query(func.coalesce(func.sum(PAY.amount), 0)).filter(
            PAY.kind == kind, PAY.created_at >= s, PAY.created_at < e).scalar()
        return _q(t)

    def row(label, cur, prev, yoy):
        return {
            "item": label, "current": _q(cur), "previous": _q(prev), "prev_delta_pct": _pct(_q(cur), _q(prev)),
            "same_month_last_year": _q(yoy), "yoy_delta_pct": _pct(_q(cur), _q(yoy)),
        }

    rows = []
    for label, fn in [
        ("المبيعات", sales), ("المشتريات المستلمة", purchases),
        ("التحصيلات النقدية", lambda s, e: pay(s, e, "receipt")),
        ("السدادات النقدية", lambda s, e: pay(s, e, "payment")),
        ("الإيراد", lambda s, e: _rev_exp(db, s, e)[0]),
        ("المصروف", lambda s, e: _rev_exp(db, s, e)[1]),
        ("صافي الربح", lambda s, e: (lambda re_: _q(re_[0] - re_[1]))(_rev_exp(db, s, e))),
    ]:
        rows.append(row(label, fn(cs, ce), fn(ps, pe), fn(ys, ye)))

    return {"year": y, "month": m, "month_label": f"{_month_name(m)} {y}",
            "rows": rows, "generated_at": datetime.now(timezone.utc).isoformat()}


@router.get("/comparison/xlsx")
def period_comparison_xlsx(
    year: Optional[int] = Query(None, ge=2000, le=2100),
    month: Optional[int] = Query(None, ge=1, le=12),
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    d = period_comparison(year=year, month=month, db=db, _=_)
    tables = [(
        f"مقارنة الفترات — {d['month_label']}",
        ["البند", "الشهر الحالي", "الشهر السابق", "التغير %", "نفس الشهر العام الماضي", "التغير % (سنوي)"],
        [
            [("text", r["item"]), ("money", r["current"]), ("money", r["previous"]),
             ("text", r["prev_delta_pct"] if r["prev_delta_pct"] is not None else "—"),
             ("money", r["same_month_last_year"]),
             ("text", r["yoy_delta_pct"] if r["yoy_delta_pct"] is not None else "—")]
            for r in d["rows"]
        ],
    )]
    content = exports.build_tables_xlsx("مقارنة الفترات", d["month_label"], tables)
    return FastResponse(content=content, media_type=exports.XLSX_MIME,
                        headers={"Content-Disposition": f'attachment; filename="comparison-{d["year"]}-{d["month"]:02d}.xlsx"'})


# ================================================================ 3) منشئ التقارير المخصص
class SavedReportIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    source: str = Field(pattern="^(sales|purchases|stock|journal)$")
    group_by: str
    config: dict = {}


class SavedReportUpdate(BaseModel):
    name: Optional[str] = None
    group_by: Optional[str] = None
    config: Optional[dict] = None


_ALLOWED_GROUPS = {
    "sales": ("day", "month", "customer", "product", "rep", "invoice"),
    "purchases": ("day", "month", "supplier", "invoice"),
    "stock": ("product", "warehouse"),
    "journal": ("account", "month"),
}


def _month_expr(col, db: Session):
    """تعبير سنة-شهر يعمل على SQLite (strftime) وPostgres (to_char)."""
    if db.bind.dialect.name == "sqlite":
        return func.strftime("%Y-%m", col)
    return func.to_char(col, "YYYY-MM")


def _saved_rows(db: Session, source: str, group_by: str, config: dict) -> tuple[list, list]:
    """يساوم مصدر التقرير إلى أعمدة وصفوف — كلها من بيانات فعلية مُرحّلة/مؤكدة."""
    if group_by not in _ALLOWED_GROUPS.get(source, ()):
        raise HTTPException(422, f"التجميع {group_by} غير مسموح لمصدر {source} — المسموح: {', '.join(_ALLOWED_GROUPS[source])}")
    start = config.get("date_from")
    end = config.get("date_to")
    limit = int(config.get("limit") or 200)
    start_dt = datetime.fromisoformat(start) if start else datetime.now(timezone.utc) - timedelta(days=30)
    end_dt = datetime.fromisoformat(end) + timedelta(days=1) if end else datetime.now(timezone.utc)
    limit = max(1, min(limit, 500))

    if source == "sales":
        SO, SI, C, P, R = models.SalesOrder, models.SalesOrderItem, models.Customer, models.Product, models.SalesRep
        cond = (SO.status == "confirmed", SO.updated_at >= start_dt, SO.updated_at < end_dt)
        if group_by == "invoice":
            key = SO.id
            q = (db.query(key, func.count(func.distinct(SO.id)))
                 .add_columns(func.coalesce(func.sum(func.coalesce(SO.total_amount, SO.subtotal, 0)), 0)))
        elif group_by == "product":
            key = P.name
            q = (db.query(key, func.count(func.distinct(SO.id)))
                 .join(SI, SI.order_id == SO.id).join(P, P.id == SI.product_id)
                 .add_columns(func.coalesce(func.sum(SI.quantity), 0), func.coalesce(func.sum(SI.quantity * SI.unit_price), 0)))
        elif group_by == "customer":
            key = C.name
            q = (db.query(key, func.count(func.distinct(SO.id)))
                 .join(C, C.id == SO.customer_id)
                 .add_columns(func.coalesce(func.sum(func.coalesce(SO.subtotal, SO.total_amount)), 0)))
        elif group_by == "rep":
            key = R.name
            q = (db.query(key, func.count(func.distinct(SO.id)))
                 .join(R, R.id == SO.rep_id)
                 .add_columns(func.coalesce(func.sum(func.coalesce(SO.subtotal, SO.total_amount)), 0)))
        else:
            key = {"day": func.date(SO.updated_at), "month": _month_expr(SO.updated_at, db)}[group_by]
            q = (db.query(key, func.count(func.distinct(SO.id)))
                 .add_columns(func.coalesce(func.sum(func.coalesce(SO.subtotal, SO.total_amount)), 0)))
        rows = q.filter(*cond).group_by(key).order_by(func.count(func.distinct(SO.id)).desc()).limit(limit).all()
        headers = {"day": "اليوم", "month": "الشهر", "customer": "العميل", "product": "الصنف", "rep": "المندوب", "invoice": "رقم الفاتورة"}[group_by]
        if group_by == "invoice":
            cols = [headers, "عدد الفواتير", "صافي قيمة الفاتورة"]
        else:
            cols = [headers, "عدد الفواتير"] + (["الكمية", "الإيراد"] if group_by == "product" else ["الإجمالي"])
        data = [[("text", str(r[0])), ("int", int(r[1]))] + (
            [("money", _q(r[2])), ("money", _q(r[3]))] if group_by == "product"
            else [("money", _q(r[2]))]
        ) for r in rows]
        if group_by == "invoice":
            data = [[("text", f"SO-{r[0]}"), ("int", int(r[1])), ("money", _q(r[2]))] for r in rows]
        return cols, data

    if source == "purchases":
        PO, SU = models.PurchaseOrder, models.Supplier
        cond = (PO.status == "received", PO.updated_at >= start_dt, PO.updated_at < end_dt)
        if group_by == "invoice":
            rows = (
                db.query(PO.id, func.count(func.distinct(PO.id)), func.coalesce(func.sum(PO.total_amount), 0))
                .filter(*cond).group_by(PO.id)
                .order_by(func.sum(PO.total_amount).desc()).limit(limit).all()
            )
            return (
                ["رقم الفاتورة", "عدد الفواتير", "صافي قيمة الفاتورة"],
                [[("text", f"PO-{r[0]}"), ("int", int(r[1])), ("money", _q(r[2]))] for r in rows],
            )
        key = {"day": func.date(PO.updated_at),
               "month": _month_expr(PO.updated_at, db),
               "supplier": SU.name}
        q = db.query(key[group_by], func.count(func.distinct(PO.id)), func.coalesce(func.sum(PO.total_amount), 0))
        if group_by == "supplier":
            q = q.join(SU, SU.id == PO.supplier_id)
        rows = q.filter(*cond).group_by(key[group_by]).order_by(func.sum(PO.total_amount).desc()).limit(limit).all()
        headers = {"day": "اليوم", "month": "الشهر", "supplier": "المورد"}[group_by]
        return [headers, "عدد الأوامر", "الإجمالي"], [[("text", str(r[0])), ("int", int(r[1])), ("money", _q(r[2]))] for r in rows]

    if source == "stock":
        # أرصدة المخزون الحقيقية من ProductStock (صنف × مستودع) — لا يوجد عمود تصنيف للمنتجات
        P, PS, W = models.Product, models.ProductStock, models.Warehouse
        if group_by == "warehouse":
            rows = (
                db.query(W.name, func.count(func.distinct(PS.product_id)), func.coalesce(func.sum(PS.quantity * P.cost_price), 0))
                .select_from(PS).join(W, W.id == PS.warehouse_id).join(P, P.id == PS.product_id)
                .group_by(W.name).order_by(func.sum(PS.quantity * P.cost_price).desc()).limit(limit).all()
            )
            return ["المستودع", "عدد الأصناف", "قيمة المخزون"], [[("text", str(r[0])), ("int", int(r[1])), ("money", _q(r[2]))] for r in rows]
        rows = (
            db.query(P.sku, P.name, func.coalesce(func.sum(PS.quantity), 0), func.coalesce(func.sum(PS.quantity * P.cost_price), 0))
            .select_from(PS).join(P, P.id == PS.product_id).group_by(P.id, P.sku, P.name)
            .order_by(func.sum(PS.quantity * P.cost_price).desc()).limit(limit).all()
        )
        return ["الكود", "الصنف", "الكمية", "قيمة المخزون"], [[("text", r[0]), ("text", r[1]), ("money", _q(r[2])), ("money", _q(r[3]))] for r in rows]

    # journal
    JI, JE, CA = models.JournalItem, models.JournalEntry, models.ChartAccount
    cond = (JE.date >= start_dt.date(), JE.date <= end_dt.date(), CA.is_group.is_(False))
    if group_by == "account":
        rows = (
            db.query(CA.code, CA.name, func.coalesce(func.sum(JI.debit), 0), func.coalesce(func.sum(JI.credit), 0))
            .join(JE, JE.id == JI.entry_id).join(CA, CA.id == JI.account_id).filter(*cond)
            .group_by(CA.id, CA.code, CA.name).order_by(CA.code).limit(limit).all()
        )
        return ["الكود", "الحساب", "مدين", "دائن"], [[("text", r[0]), ("text", r[1]), ("money", _q(r[2])), ("money", _q(r[3]))] for r in rows]
    month_expr = _month_expr(JE.date, db)
    rows = (
        db.query(month_expr, func.coalesce(func.sum(JI.debit), 0), func.coalesce(func.sum(JI.credit), 0))
        .join(JE, JE.id == JI.entry_id).join(CA, CA.id == JI.account_id).filter(*cond)
        .group_by(month_expr).order_by(month_expr).limit(limit).all()
    )
    return ["الشهر", "مدين", "دائن"], [[("text", str(r[0])), ("money", _q(r[1])), ("money", _q(r[2]))] for r in rows]


@router.post("/saved/run-preview")
def saved_report_preview(payload: SavedReportIn, db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    """معاينة التقرير قبل حفظه — نفس المحرك النهائي."""
    cols, data = _saved_rows(db, payload.source, payload.group_by, payload.config or {})
    return {"columns": cols, "rows": [[cell[1] for cell in row] for row in data]}


@router.get("/saved")
def list_saved_reports(db: Session = Depends(get_db), user=Depends(get_current_user)):
    rows = db.query(models.SavedReport).order_by(models.SavedReport.id.desc()).all()
    return [
        {"id": r.id, "name": r.name, "source": r.source, "group_by": r.group_by,
         "config": r.config, "created_at": r.created_at.isoformat() if r.created_at else None}
        for r in rows
    ]


@router.post("/saved", status_code=status.HTTP_201_CREATED)
def create_saved_report(payload: SavedReportIn, db: Session = Depends(get_db), user=Depends(require_manager)):
    if db.query(models.SavedReport).filter(models.SavedReport.name == payload.name.strip()).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "تقرير بنفس الاسم موجود بالفعل")
    _saved_rows(db, payload.source, payload.group_by, payload.config or {})  # تحقق من صحة الإعداد قبل الحفظ
    row = models.SavedReport(name=payload.name.strip(), source=payload.source,
                             group_by=payload.group_by, config=payload.config or {}, created_by=user.id)
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": row.id, "name": row.name, "source": row.source, "group_by": row.group_by, "config": row.config}


@router.patch("/saved/{report_id}")
def update_saved_report(report_id: int, payload: SavedReportUpdate, db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    row = db.get(models.SavedReport, report_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "التقرير غير موجود")
    if payload.name is not None:
        dup = db.query(models.SavedReport).filter(models.SavedReport.name == payload.name.strip(), models.SavedReport.id != report_id).first()
        if dup:
            raise HTTPException(status.HTTP_409_CONFLICT, "تقرير بنفس الاسم موجود بالفعل")
        row.name = payload.name.strip()  # type: ignore
    if payload.group_by is not None:
        row.group_by = payload.group_by  # type: ignore
    if payload.config is not None:
        row.config = payload.config  # type: ignore
    _saved_rows(db, row.source, row.group_by, row.config or {})
    db.commit()
    return {"id": row.id, "name": row.name, "source": row.source, "group_by": row.group_by, "config": row.config}


@router.delete("/saved/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_saved_report(report_id: int, db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    row = db.get(models.SavedReport, report_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "التقرير غير موجود")
    db.delete(row)
    db.commit()


@router.post("/saved/{report_id}/run")
def run_saved_report(report_id: int, db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    row = db.get(models.SavedReport, report_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "التقرير غير موجود")
    cols, data = _saved_rows(db, row.source, row.group_by, row.config or {})
    return {"id": row.id, "name": row.name, "columns": cols, "rows": [[c[1] for c in r] for r in data]}


@router.post("/saved/{report_id}/run/xlsx")
def run_saved_report_xlsx(report_id: int, db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    row = db.get(models.SavedReport, report_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "التقرير غير موجود")
    cols, data = _saved_rows(db, row.source, row.group_by, row.config or {})
    content = exports.build_tables_xlsx(row.name, f"تقرير مخصص — {row.source}", [(row.name, cols, data)])
    safe_name = "".join(ch if (ch.isascii() and ch.isalnum()) or ch in "-_" else "_" for ch in row.name)[:40]
    return FastResponse(content=content, media_type=exports.XLSX_MIME,
                        headers={"Content-Disposition": f'attachment; filename="custom-{safe_name}.xlsx"'})


# ================================================================ 4) التنبيهات الآلية
class AlertRuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: str = Field(pattern="^(credit_limit|low_stock|overdue_invoice|stale_lead|followup_due)$")
    config: dict = {}


class AlertRuleUpdate(BaseModel):
    name: Optional[str] = None
    config: Optional[dict] = None
    active: Optional[bool] = None


def _evaluate_alert(db: Session, rule: models.AlertRule) -> list[dict]:
    """تقييم قاعدة واحدة → قائمة بنود الإطلاق [{label, value, detail}]"""
    cfg = rule.config or {}
    if rule.kind == "credit_limit":
        out = []
        for c in db.query(models.Customer).filter(models.Customer.credit_limit.isnot(None)).all():
            owed = _balances_for_customer(db, c)
            if c.credit_limit and owed > _q(c.credit_limit):
                out.append({"label": c.name, "value": float(owed),
                            "detail": f"الحد {c.credit_limit} — متجاوز بـ {owed - _q(c.credit_limit)}"})
        return out
    if rule.kind == "low_stock":
        rows = reports_router._low_stock_rows(db, warehouse_id=cfg.get("warehouse_id") or None)
        return [{"label": r.sku, "value": float(r.quantity), "detail": f"{r.name} — متاح {r.quantity} / حد {r.reorder_level}"} for r in rows[:50]]
    if rule.kind == "overdue_invoice":
        min_amount = _q(cfg.get("min_amount") or 0)
        aging = __import__("app.accounts", fromlist=["build_aging"]).build_aging(db, "customer")
        return [
            {"label": r.name, "value": float(r.d31_60 + r.d61_90 + r.d90_plus), "detail": "دين متأخر أكثر من 30 يومًا"}
            for r in aging.rows if (r.d31_60 + r.d61_90 + r.d90_plus) >= min_amount and (r.d31_60 + r.d61_90 + r.d90_plus) > 0
        ]
    if rule.kind == "stale_lead":
        days = int(cfg.get("days") or 14)
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        open_statuses = ("new", "contacted", "qualified")
        leads = db.query(models.CrmLead).filter(
            models.CrmLead.status.in_(open_statuses), models.CrmLead.updated_at < cutoff
        ).order_by(models.CrmLead.updated_at).limit(50).all()
        return [{"label": l.company_name or l.name, "value": float(l.expected_value or 0),
                 "detail": f"بلا متابعة منذ {days} يوم — الحالة {l.status}"} for l in leads]
    if rule.kind == "followup_due":
        # متابعة CRM متأخرة: موعد المتابعة القادم تجاوز تاريخه والقائد ما زال مفتوحًا
        now = datetime.now(timezone.utc)
        leads = (
            db.query(models.CrmLead)
            .filter(
                models.CrmLead.status.in_(("new", "contacted", "qualified")),
                models.CrmLead.next_follow_up_at.isnot(None),
                models.CrmLead.next_follow_up_at < now,
            )
            .order_by(models.CrmLead.next_follow_up_at)
            .limit(50)
            .all()
        )
        return [
            {"label": l.company_name or l.name, "value": float(l.expected_value or 0),
             "detail": f"متابعة متأخرة — موعدها {l.next_follow_up_at:%Y-%m-%d} (الحالة {l.status})"}
            for l in leads
        ]
    return []


def _balances_for_customer(db: Session, customer: models.Customer) -> Decimal:
    """رصيد العميل المستحق: افتتاحي + مبيعات مؤكدة − تحصيلات."""
    SO, PAY = models.SalesOrder, models.Payment
    sales = db.query(func.coalesce(func.sum(func.coalesce(SO.subtotal, SO.total_amount)), 0)).filter(
        SO.customer_id == customer.id, SO.status == "confirmed").scalar() or 0
    receipts = db.query(func.coalesce(func.sum(PAY.amount), 0)).filter(
        PAY.customer_id == customer.id, PAY.kind == "receipt").scalar() or 0
    return _q(customer.opening_balance) + _q(sales) - _q(receipts)


@router.get("/alerts/rules")
def list_alert_rules(db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    rows = db.query(models.AlertRule).order_by(models.AlertRule.id.desc()).all()
    return [
        {"id": r.id, "name": r.name, "kind": r.kind, "config": r.config, "active": bool(r.active),
         "last_fired_at": r.last_fired_at.isoformat() if r.last_fired_at else None,
         "last_result": r.last_result}
        for r in rows
    ]


@router.post("/alerts/rules", status_code=status.HTTP_201_CREATED)
def create_alert_rule(payload: AlertRuleIn, db: Session = Depends(get_db), user=Depends(require_manager)):
    row = models.AlertRule(name=payload.name.strip(), kind=payload.kind, config=payload.config or {}, created_by=user.id)
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": row.id, "name": row.name, "kind": row.kind, "config": row.config, "active": bool(row.active)}


@router.patch("/alerts/rules/{rule_id}")
def update_alert_rule(rule_id: int, payload: AlertRuleUpdate, db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    row = db.get(models.AlertRule, rule_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "القاعدة غير موجودة")
    if payload.name is not None:
        row.name = payload.name.strip()  # type: ignore
    if payload.config is not None:
        row.config = payload.config  # type: ignore
    if payload.active is not None:
        row.active = payload.active  # type: ignore
    db.commit()
    return {"id": row.id, "name": row.name, "kind": row.kind, "config": row.config, "active": bool(row.active)}


@router.delete("/alerts/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_alert_rule(rule_id: int, db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    row = db.get(models.AlertRule, rule_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "القاعدة غير موجودة")
    db.delete(row)
    db.commit()


@router.post("/alerts/run")
def run_alerts(db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    """تقييم كل القواعد النشطة → بنود الإطلاق + تحديث آخر نتيجة لكل قاعدة + إشعار الإدارة بالإطلاقات الجديدة."""
    from ..scheduler import _notify_alert_firing

    now = datetime.now(timezone.utc)
    results = []
    for rule in db.query(models.AlertRule).filter(models.AlertRule.active.is_(True)).order_by(models.AlertRule.id).all():
        prev_result = rule.last_result
        items = _evaluate_alert(db, rule)
        rule.last_fired_at = now if items else rule.last_fired_at  # type: ignore
        rule.last_result = {"at": now.isoformat(), "count": len(items), "items": items[:20]}  # type: ignore
        if items:
            _notify_alert_firing(db, rule, items, prev_result)
        results.append({"rule_id": rule.id, "rule_name": rule.name, "kind": rule.kind, "count": len(items), "items": items})
    db.commit()
    triggered = sum(r["count"] for r in results)
    return {"run_at": now.isoformat(), "rules_evaluated": len(results), "total_triggered": triggered, "results": results}


@router.post("/alerts/run/xlsx")
def run_alerts_xlsx(db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    d = run_alerts(db=db, _=_)
    tables = [(
        f"تنبيهات — {r['rule_name']}",
        ["الشريك", "القيمة", "التفصيل"],
        [[("text", i["label"]), ("money", i["value"]), ("text", i["detail"])] for i in r["items"]]
        or [[("text", "لا إطلاقات"), ("text", ""), ("text", "")]],
    ) for r in d["results"]]
    if not tables:
        tables = [("لا قواعد نشطة", ["—"], [[("text", "أضف قاعدة تنبيه أولًا"), ("text", ""), ("text", "")]])]
    content = exports.build_tables_xlsx("التنبيهات الآلية", f"تشغيل {d['run_at'][:16]} — إجمالي الإطلاقات {d['total_triggered']}", tables)
    return FastResponse(content=content, media_type=exports.XLSX_MIME,
                        headers={"Content-Disposition": 'attachment; filename="alerts-run.xlsx"'})


# ================================================================ 5) أعمار ديون مقارنة
def _aging_comparative(db: Session, kind: str):
    today = datetime.now(timezone.utc).date()
    prev_end = today.replace(day=1) - timedelta(days=1)  # آخر يوم في الشهر الماضي
    cur = __import__("app.accounts", fromlist=["build_aging"]).build_aging(db, kind)
    prev = __import__("app.accounts", fromlist=["build_aging"]).build_aging(db, kind, as_of=prev_end)
    prev_by_id = {r.party_id: r for r in prev.rows}
    rows = []
    for r in cur.rows:
        p = prev_by_id.get(r.party_id)
        prev_total = _q(p.total) if p else ZERO
        rows.append({"party_id": r.party_id, "name": r.name, "current_total": _q(r.total),
                     "prev_total": prev_total, "delta_pct": _pct(_q(r.total), prev_total)})
    rows.sort(key=lambda x: -x["current_total"])
    return {
        "kind": kind, "as_of": str(today), "prev_as_of": str(prev_end),
        "rows": rows,
        "total_current": _q(cur.total_total), "total_prev": _q(prev.total_total),
        "total_delta_pct": _pct(_q(cur.total_total), _q(prev.total_total)),
    }


@router.get("/aging-comparative/customer")
def aging_comparative_customer(db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    """أعمار ديون العملاء — الشهر الحالي مقابل لقطة نهاية الشهر الماضي."""
    return _aging_comparative(db, "customer")


@router.get("/aging-comparative/supplier")
def aging_comparative_supplier(db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    """أعمار مستحقات الموردين — الشهر الحالي مقابل لقطة نهاية الشهر الماضي."""
    return _aging_comparative(db, "supplier")
