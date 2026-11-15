"""اختبارات الموازنات: إنشاء موازنة سنوية + توليد من فعلي العام السابق +
تقرير الموازنة مقابل الفعلي من القيود المُرحّلة + التحقق من الصحة + Excel."""
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app


def _client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    c = TestClient(app)
    assert c.post("/auth/setup", json={"username": "boss", "password": "long-password2"}).status_code == 201
    token = c.post("/auth/login", data={"username": "boss", "password": "long-password2"}).json()["access_token"]
    c.headers["Authorization"] = f"Bearer {token}"
    return c, engine, factory


def ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


def _accounts(c) -> dict:
    """خريطة الحسابات القياسية (إيراد 4101 · مصروف 5100) بعد زرع الشجرة في الإعداد."""
    rows = ok(c.get("/chart-of-accounts"))
    return {a["code"]: a for a in rows}


def _post_entry(c, factory, account_id: int, *, amount: str, kind: str, date: str, memo: str):
    """قيد مُرحّل متوازن: إيراد (مدين صندوق 1111 / دائن الحساب) أو مصروف (مدين الحساب / دائن 1111)."""
    from app.accounting import AccountingEngine
    from app import models
    db = factory()
    company_id = db.query(models.Company.id).first()[0]  # type: ignore[attr-defined]
    cash = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == "1111").first()
    assert cash is not None
    if kind == "revenue":
        items = [{"account_id": cash.id, "debit": amount, "credit": "0"},
                 {"account_id": account_id, "debit": "0", "credit": amount}]
    else:
        items = [{"account_id": account_id, "debit": amount, "credit": "0"},
                 {"account_id": cash.id, "debit": "0", "credit": amount}]
    AccountingEngine.create_entry(
        db=db, company_id=company_id, user_id=1,
        description=memo, date=date, items=items,
    )
    db.commit()
    db.close()


def test_budget_crud_validation_and_duplicates():
    c, engine, factory = _client()
    try:
        accs = _accounts(c)
        rev, exp = accs["4101"], accs["5100"]

        # إنشاء موازنة 2027 ببنود يدوية
        b = ok(c.post("/budgets", json={
            "year": 2027,
            "lines": [
                {"account_id": rev["id"], "month": 1, "amount": "1000"},
                {"account_id": rev["id"], "month": 2, "amount": "1200"},
                {"account_id": exp["id"], "month": 1, "amount": "400"},
            ],
        }), 201)
        assert b["year"] == 2027 and b["lines_count"] == 3

        # سنة مكررة → 409
        assert c.post("/budgets", json={"year": 2027, "lines": []}).status_code == 409

        # تفاصيل الموازنة
        detail = ok(c.get(f"/budgets/{b['id']}"))
        assert len(detail["lines"]) == 3
        assert {l["account_code"] for l in detail["lines"]} == {"4101", "5100"}

        # بند مكرر (حساب × شهر) → 422
        r = c.post("/budgets", json={"year": 2028, "lines": [
            {"account_id": rev["id"], "month": 1, "amount": "5"},
            {"account_id": rev["id"], "month": 1, "amount": "6"},
        ]})
        assert r.status_code == 422

        # حساب أصول غير مسموح → 422 (الموازنة للإيراد والمصروف فقط)
        r = c.post("/budgets", json={"year": 2028, "lines": [{"account_id": accs["1111"]["id"], "month": 1, "amount": "5"}]})
        assert r.status_code == 422

        # تعديل: استبدال البنود
        ok(c.put(f"/budgets/{b['id']}", json={"lines": [{"account_id": rev["id"], "month": 3, "amount": "900"}]}))
        assert len(ok(c.get(f"/budgets/{b['id']}"))["lines"]) == 1

        # القائمة والتصدير والحذف
        lst = ok(c.get("/budgets"))
        assert len(lst) == 1 and lst[0]["total_budget"] == Decimal("900")
        x = c.get(f"/budgets/{b['id']}/report/xlsx")
        assert x.status_code == 200 and x.content[:2] == b"PK"
        assert c.delete(f"/budgets/{b['id']}").status_code == 204
        assert ok(c.get("/budgets")) == []
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_budget_report_actuals_and_from_actuals_seed():
    c, engine, factory = _client()
    try:
        accs = _accounts(c)
        rev, exp = accs["4101"], accs["5100"]

        # فعلي 2026: إيراد 600 (يناير) + 300 (فبراير) · مصروف 200 (يناير) — قيود مُرحّلة
        _post_entry(c, factory, rev["id"], amount="600", kind="revenue", date="2026-01-15", memo="إيراد يناير")
        _post_entry(c, factory, rev["id"], amount="300", kind="revenue", date="2026-02-10", memo="إيراد فبراير")
        _post_entry(c, factory, exp["id"], amount="200", kind="expense", date="2026-01-20", memo="مصروف يناير")

        # موازنة 2027 مولدة آليًا من فعلي 2026
        b = ok(c.post("/budgets", json={"year": 2027, "from_actuals": True}), 201)
        assert b["lines_count"] == 3  # إيراد يناير/فبراير + مصروف يناير
        detail = ok(c.get(f"/budgets/{b['id']}"))
        seeded = {(l["account_id"], l["month"]): Decimal(str(l["amount"])) for l in detail["lines"]}
        assert seeded[(rev["id"], 1)] == Decimal("600")
        assert seeded[(rev["id"], 2)] == Decimal("300")
        assert seeded[(exp["id"], 1)] == Decimal("200")

        # فعلي 2027: إيراد يناير 500 · مصروف يناير 250
        _post_entry(c, factory, rev["id"], amount="500", kind="revenue", date="2027-01-15", memo="إيراد 2027")
        _post_entry(c, factory, exp["id"], amount="250", kind="expense", date="2027-01-20", memo="مصروف 2027")

        rep = ok(c.get(f"/budgets/{b['id']}/report"))
        by_account = {a["account_id"]: a for a in rep["accounts"]}
        rev_row = by_account[rev["id"]]
        exp_row = by_account[exp["id"]]
        # الإيراد: موازنة 600 · فعلي 500 → انحراف −100 (تحت الهدف)
        jan_rev = rev_row["months"][0]
        assert Decimal(str(jan_rev["budget"])) == Decimal("600")
        assert Decimal(str(jan_rev["actual"])) == Decimal("500")
        assert Decimal(str(jan_rev["variance"])) == Decimal("-100")
        # المصروف: موازنة 200 · فعلي 250 → انحراف −50 (تجاوز موازنة)
        jan_exp = exp_row["months"][0]
        assert Decimal(str(jan_exp["actual"])) == Decimal("250")
        assert Decimal(str(jan_exp["variance"])) == Decimal("-50")
        # فبراير بلا فعلي → انحراف −300 (تحت الهدف كاملًا)
        assert Decimal(str(rev_row["months"][1]["variance"])) == Decimal("-300")
        # إجماليات
        assert Decimal(str(rep["total_budget"])) == Decimal("1100")
        assert Decimal(str(rep["total_actual"])) == Decimal("750")  # إيراد 500 (فبراير صفر) + مصروف 250

        # تصدير ثنائي
        x = c.get(f"/budgets/{b['id']}/report/xlsx")
        assert x.status_code == 200 and len(x.content) > 500 and x.content[:2] == b"PK"

        # قيود معلّقة الاعتماد لا تُعد فعليًا
        from app.accounting import AccountingEngine
        from app import models as _models
        db = factory()
        company_id = db.query(_models.Company.id).first()[0]  # type: ignore[attr-defined]
        cash_id = db.query(_models.ChartAccount.id).filter(_models.ChartAccount.company_id == company_id, _models.ChartAccount.code == "1111").scalar()  # type: ignore[attr-defined]
        AccountingEngine.create_entry(
            db=db, company_id=company_id, user_id=1,
            description="قيد معلق", date="2027-03-05", status="pending_approval",
            items=[{"account_id": rev["id"], "debit": "999", "credit": "0"},
                   {"account_id": cash_id, "debit": "0", "credit": "999"}],
        )
        db.commit()
        db.close()
        rep2 = ok(c.get(f"/budgets/{b['id']}/report"))
        by2 = {a["account_id"]: a for a in rep2["accounts"]}
        assert by2[rev["id"]]["months"][2] is None  # مارس بلا موازنة ولا فعلي مُرحّل
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()
