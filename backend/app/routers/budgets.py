"""الموازنات: موازنة سنوية (بنود لكل حساب × شهر) مقابل الفعلي من القيود المُرحّلة.

الفعلي: الإيراد = دائن − مدين، والمصروف = مدين − دائن — من قيود status=posted فقط.
عزل الشركات تلقائي عبر جلسة القاعدة، وكل المسارات خلف بوابة صلاحيات مغلقة."""
from datetime import datetime, timezone
from decimal import Decimal
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import Response as FastResponse
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import exports, models
from ..audit import audit
from ..database import get_db
from ..deps import get_current_user, require_manager

router = APIRouter(prefix="/budgets", tags=["Budgets"])

TWO = Decimal("0.01")
ZERO = Decimal("0")
PL_TYPES = ("revenue", "expense")


def _q(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(TWO)


def _month_expr(col, db: Session):
    if db.bind.dialect.name == "sqlite":
        return func.strftime("%m", col)
    return func.to_char(col, "MM")


# ================================================================ مخططات الإدخال
class BudgetLineIn(BaseModel):
    account_id: int
    month: int = Field(ge=1, le=12)
    amount: Decimal = Field(ge=0)


class BudgetCreate(BaseModel):
    year: int = Field(ge=2000, le=2100)
    name: Optional[str] = None
    from_actuals: bool = False  # توليد البنود آليًا من فعلي العام السابق
    lines: List[BudgetLineIn] = []


class BudgetUpdate(BaseModel):
    name: Optional[str] = None
    lines: Optional[List[BudgetLineIn]] = None


class BudgetSettingsIn(BaseModel):
    """وضع تنفيذ الموازنة: off (تقرير فقط) | warn (تحذير والترحيل يتم) | hard (منع التجاوز)."""
    mode: Literal["off", "warn", "hard"]


def _validate_lines(db: Session, company_id: int, lines: List[BudgetLineIn]) -> None:
    """كل البنود: حساب من شجرة الشركة، إيراد/مصروف غير مجمّع، ومكرر (حساب، شهر) → 422."""
    seen: set = set()
    for line in lines:
        key = (line.account_id, line.month)
        if key in seen:
            raise HTTPException(422, f"بند مكرر للحساب {line.account_id} في الشهر {line.month}")
        seen.add(key)
        acc = db.get(models.ChartAccount, line.account_id)
        if acc is None or acc.company_id != company_id:
            raise HTTPException(422, f"الحساب {line.account_id} غير موجود")
        if acc.type not in PL_TYPES or acc.is_group:  # type: ignore
            raise HTTPException(422, f"الحساب {acc.name} ليس حساب إيراد أو مصروف (فرعيًا)")


def _seed_from_actuals(db: Session, company_id: int, year: int) -> List[BudgetLineIn]:
    """يولّد بنود موازنة العام من فعلي العام السابق (نفس الأرقام — نقطة انطلاق للتعديل)."""
    JI, JE, CA = models.JournalItem, models.JournalEntry, models.ChartAccount
    m_expr = _month_expr(JE.date, db)
    rows = (
        db.query(JI.account_id, m_expr.label("m"), func.coalesce(func.sum(JI.debit), 0), func.coalesce(func.sum(JI.credit), 0))
        .join(JE, JE.id == JI.entry_id).join(CA, CA.id == JI.account_id)
        .filter(JE.company_id == company_id, JE.status == "posted", JE.date >= datetime(year - 1, 1, 1).date(),
                JE.date <= datetime(year - 1, 12, 31).date(), CA.type.in_(PL_TYPES), CA.is_group.is_(False))
        .group_by(JI.account_id, "m").all()
    )
    lines = []
    for account_id, m, debit, credit in rows:
        month = int(m)
        d, c = _q(debit), _q(credit)
        acc_type = db.query(models.ChartAccount.type).filter(models.ChartAccount.id == account_id).scalar()
        actual = c - d if acc_type == "revenue" else d - c
        if actual > 0:
            lines.append(BudgetLineIn(account_id=account_id, month=month, amount=actual))
    return lines


def _budget_or_404(db: Session, budget_id: int) -> models.Budget:
    row = db.get(models.Budget, budget_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الموازنة غير موجودة")
    return row


# ================================================================ CRUD
@router.get("")
def list_budgets(db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    budgets = db.query(models.Budget).order_by(models.Budget.year.desc()).all()
    out = []
    for b in budgets:
        total_budget = _q(db.query(func.coalesce(func.sum(models.BudgetLine.amount), 0)).filter(models.BudgetLine.budget_id == b.id).scalar())
        lines_count = db.query(func.count(models.BudgetLine.id)).filter(models.BudgetLine.budget_id == b.id).scalar()
        out.append({"id": b.id, "year": b.year, "name": b.name, "lines_count": int(lines_count or 0),
                    "total_budget": total_budget, "created_at": b.created_at.isoformat() if b.created_at else None})
    return out


@router.post("", status_code=status.HTTP_201_CREATED)
def create_budget(payload: BudgetCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    company_id = db.info["company_id"]
    if db.query(models.Budget).filter(models.Budget.year == payload.year).first():
        raise HTTPException(status.HTTP_409_CONFLICT, f"موازنة سنة {payload.year} موجودة بالفعل")
    if payload.from_actuals:
        seeded = _seed_from_actuals(db, company_id, payload.year)
        seeded_keys = {(l.account_id, l.month) for l in seeded}
        payload.lines = seeded + [l for l in payload.lines if (l.account_id, l.month) not in seeded_keys]
    _validate_lines(db, company_id, payload.lines)
    budget = models.Budget(year=payload.year, name=(payload.name or f"موازنة {payload.year}").strip(), created_by=user.id)
    db.add(budget)
    db.flush()
    for line in payload.lines:
        db.add(models.BudgetLine(budget_id=budget.id, account_id=line.account_id, month=line.month, amount=_q(line.amount)))
    db.commit()
    db.refresh(budget)
    return {"id": budget.id, "year": budget.year, "name": budget.name, "lines_count": len(payload.lines)}


@router.put("/settings", response_model=BudgetSettingsIn)
def set_budget_enforcement(payload: BudgetSettingsIn, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    """ضبط تنفيذ الموازنة للشركة: off = تقرير فقط (الافتراضي) · warn = تحذير · hard = منع التجاوز.

    مسار حرفي (قبل /{budget_id}) — يشترط التسجيل قبله في ترتيب الراوتر."""
    company_id = db.info["company_id"]
    company = db.get(models.Company, company_id)
    if company is None:
        raise HTTPException(404, "الشركة غير موجودة")
    company.budget_enforcement = payload.mode
    audit(db, user, "update", "budget_settings", None, f"تنفيذ الموازنة: {payload.mode}")
    db.commit()
    return BudgetSettingsIn(mode=payload.mode)


@router.get("/settings", response_model=BudgetSettingsIn)
def get_budget_enforcement(db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    """الوضع الحالي لتنفيذ الموازنة."""
    row = db.query(models.Company.budget_enforcement).filter(models.Company.id == db.info["company_id"]).scalar()
    return BudgetSettingsIn(mode=row or "off")


@router.get("/{budget_id}")
def get_budget(budget_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    b = _budget_or_404(db, budget_id)
    rows = (
        db.query(models.BudgetLine, models.ChartAccount.code, models.ChartAccount.name, models.ChartAccount.type)
        .join(models.ChartAccount, models.ChartAccount.id == models.BudgetLine.account_id)
        .filter(models.BudgetLine.budget_id == b.id).order_by(models.ChartAccount.code, models.BudgetLine.month).all()
    )
    return {
        "id": b.id, "year": b.year, "name": b.name,
        "lines": [
            {"account_id": line.account_id, "account_code": code, "account_name": name,
             "account_type": acc_type, "month": line.month, "amount": _q(line.amount)}
            for line, code, name, acc_type in rows
        ],
    }


@router.put("/{budget_id}")
def update_budget(budget_id: int, payload: BudgetUpdate, db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    b = _budget_or_404(db, budget_id)
    company_id = db.info["company_id"]
    if payload.name is not None:
        b.name = payload.name.strip()  # type: ignore
    if payload.lines is not None:
        _validate_lines(db, company_id, payload.lines)
        db.query(models.BudgetLine).filter(models.BudgetLine.budget_id == b.id).delete()
        for line in payload.lines:
            db.add(models.BudgetLine(budget_id=b.id, account_id=line.account_id, month=line.month, amount=_q(line.amount)))
    db.commit()
    return {"id": b.id, "year": b.year, "name": b.name}


@router.delete("/{budget_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_budget(budget_id: int, db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    b = _budget_or_404(db, budget_id)
    db.delete(b)
    db.commit()


# ================================================================ تقرير الموازنة مقابل الفعلي
def _budget_report(db: Session, b: models.Budget) -> dict:
    company_id = db.info["company_id"]
    JI, JE = models.JournalItem, models.JournalEntry
    m_expr = _month_expr(JE.date, db)
    actuals_rows = (
        db.query(JI.account_id, m_expr.label("m"), func.coalesce(func.sum(JI.debit), 0), func.coalesce(func.sum(JI.credit), 0))
        .join(JE, JE.id == JI.entry_id)
        .filter(JE.company_id == company_id, JE.status == "posted",
                JE.date >= datetime(b.year, 1, 1).date(), JE.date <= datetime(b.year, 12, 31).date(),
                JI.account_id.in_(db.query(models.BudgetLine.account_id).filter(models.BudgetLine.budget_id == b.id)))
        .group_by(JI.account_id, "m").all()
    )
    actuals: dict = {}
    for account_id, m, debit, credit in actuals_rows:
        d, c = _q(debit), _q(credit)
        actuals[(account_id, int(m))] = c - d  # الدلالة النهائية حسب نوع الحساب تحت

    lines = (
        db.query(models.BudgetLine, models.ChartAccount.code, models.ChartAccount.name, models.ChartAccount.type)
        .join(models.ChartAccount, models.ChartAccount.id == models.BudgetLine.account_id)
        .filter(models.BudgetLine.budget_id == b.id).order_by(models.ChartAccount.code, models.BudgetLine.month).all()
    )
    by_account: dict = {}
    for line, code, name, acc_type in lines:
        row = by_account.setdefault(line.account_id, {
            "account_id": line.account_id, "code": code, "name": name, "type": acc_type,
            "months": [None] * 12, "total_budget": ZERO, "total_actual": ZERO, "total_variance": ZERO,
        })
        budget_m = _q(line.amount)
        actual_m = actuals.get((line.account_id, line.month), ZERO)
        if acc_type == "expense":  # type: ignore
            # فعلي المصروف = مدين − دائن (القيمة أعلاه محسوبة بإشارة الإيراد — تُعكس)
            actual_m = -actual_m
        row["months"][line.month - 1] = {"month": line.month, "budget": budget_m, "actual": actual_m,
                                         "variance": (budget_m - actual_m) if acc_type == "expense" else (actual_m - budget_m)}
        row["total_budget"] += budget_m
        row["total_actual"] += actual_m
        row["total_variance"] += row["months"][line.month - 1]["variance"]

    accounts = list(by_account.values())
    total_budget = sum((a["total_budget"] for a in accounts), ZERO)
    total_actual = sum((a["total_actual"] for a in accounts), ZERO)
    return {
        "id": b.id, "year": b.year, "name": b.name,
        "accounts": accounts,
        "total_budget": _q(total_budget), "total_actual": _q(total_actual),
        "total_variance": _q(sum((a["total_variance"] for a in accounts), ZERO)),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/{budget_id}/report")
def budget_report(budget_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    """الموازنة مقابل الفعلي لكل حساب × شهر — انحراف موجب = أداء أفضل (توفير/تجاوز هدف)."""
    return _budget_report(db, _budget_or_404(db, budget_id))


@router.get("/{budget_id}/report/xlsx")
def budget_report_xlsx(budget_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    rep = _budget_report(db, _budget_or_404(db, budget_id))
    headers = ["الكود", "الحساب", "النوع"] + [f"شهر {m}" for m in range(1, 13)] + ["إجمالي الموازنة", "إجمالي الفعلي", "الانحراف"]
    rows = []
    for a in rep["accounts"]:
        cells = []
        for m in a["months"]:
            if m is None:
                cells.append(("text", "—"))
            else:
                cells.append(("text", f"{m['budget']} / {m['actual']}"))
        rows.append([("text", a["code"]), ("text", a["name"]), ("text", "إيراد" if a["type"] == "revenue" else "مصروف")] + cells
                    + [("money", a["total_budget"]), ("money", a["total_actual"]), ("money", a["total_variance"])])
    rows.append([("text", ""), ("text", "الإجمالي"), ("text", "")] + [("text", "")] * 12
                + [("money", rep["total_budget"]), ("money", rep["total_actual"]), ("money", rep["total_variance"])])
    content = exports.build_tables_xlsx(f"موازنة {rep['year']}", rep["name"] or "الموازنة مقابل الفعلي",
                                        [(f"موازنة {rep['year']} مقابل الفعلي", headers, rows)])
    return FastResponse(content=content, media_type=exports.XLSX_MIME,
                        headers={"Content-Disposition": f'attachment; filename="budget-{rep["year"]}.xlsx"'})
