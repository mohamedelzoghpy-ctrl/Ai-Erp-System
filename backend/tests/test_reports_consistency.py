"""اتساق التقارير المالية: الميزان متوازن دائمًا · قائمة الدخل تطابق صافي الربح في
الميزانية · المعادلة المحاسبية assets = liabilities + equity تنطبق بعد العمليات ·
المصroprietary والنطاقات الزمنية تُصفَّر كما يُتوقع.

الاختبارات تُغلق فجوة: القيود المتعددة يجب أن تظل متسقة عبر التقريرين وليس داخل كل تقرير منفردًا.
"""
import pytest
from decimal import Decimal
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app


@pytest.fixture()
def api():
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
    client = TestClient(app)
    assert client.post("/auth/setup", json={"username": "boss", "password": "long-password-123"}).status_code == 201
    token = client.post("/auth/login", data={"username": "boss", "password": "long-password-123"}).json()["access_token"]
    client.headers["Authorization"] = f"Bearer {token}"
    assert client.post("/chart-of-accounts/seed", json={}).status_code == 201
    yield client
    app.dependency_overrides.pop(get_db, None)


def ok(resp, code=200):
    assert resp.status_code == code, (resp.status_code, resp.text)
    return resp.json() if resp.content else None


def acc_id(c, code):
    rows = ok(c.get("/chart-of-accounts"))
    return next(a["id"] for a in rows if a["code"] == code)


def make_je(c, date_, description, lines):
    payload = {"date": date_, "description": description, "items": [
        {"account_id": acc_id(c, code), "debit": d, "credit": cr} for code, d, cr in lines
    ]}
    return ok(c.post("/journal-entries", json=payload), 201)


D = "2026-11-15"  # تاريخ كل العمليات داخل الفترة


def _seed_operations(c):
    """ثلاث عمليات متوازنة: رأس مال 500 · بيع آجل 1000 · إيجار نقدًا 300."""
    make_je(c, D, "إيداع رأس مال", [("1101", "500", "0"), ("3100", "0", "500")])
    make_je(c, D, "بيع آجل", [("1210", "1000", "0"), ("4101", "0", "1000")])
    make_je(c, D, "إيجار نقدًا", [("5220", "300", "0"), ("1101", "0", "300")])


def test_trial_balance_stays_balanced_after_operations(api):
    """ثابت التوازن: الجانب المدين (أصول+مصاريف) = الجانب الدائن (خصوم+حقوق+إيرادات)."""
    _seed_operations(api)
    rows = ok(api.get("/reports/financial/trial-balance"))
    debit_side = sum((Decimal(str(r["balance"])) for r in rows if r["type"] in ("asset", "expense")), Decimal("0"))
    credit_side = sum((Decimal(str(r["balance"])) for r in rows if r["type"] in ("liability", "equity", "revenue")), Decimal("0"))
    assert debit_side == credit_side == Decimal("1500"), (debit_side, credit_side)
    # ومحسوسًا: النقدية 200 والمدينون 1000
    by_code = {r["code"]: Decimal(str(r["balance"])) for r in rows}
    assert by_code["1101"] == Decimal("200")
    assert by_code["1210"] == Decimal("1000")


def test_ledger_rejects_unbalanced_entry(api):
    """حارس الجدالة: قيد غير متوازن يُرفض 422 — الميزان لا يمكن أن ينخلف مطلقًا."""
    payload = {"date": D, "description": "قيد فاسد", "items": [
        {"account_id": acc_id(api, "1101"), "debit": "100", "credit": "0"},
        {"account_id": acc_id(api, "3100"), "debit": "0", "credit": "90"},
    ]}
    assert api.post("/journal-entries", json=payload).status_code == 422


def test_balance_sheet_equation_and_pl_cross_check(api):
    """المعادلة المحاسبية + تطابق صافي الربح بين قائمة الدخل والميزانية."""
    _seed_operations(api)
    pl = ok(api.get("/reports/financial/profit-loss?date_from=2026-11-01&date_to=2026-11-30"))
    assert Decimal(str(pl["total_revenue"])) == Decimal("1000")
    assert Decimal(str(pl["total_expenses"])) == Decimal("300")
    assert Decimal(str(pl["net_profit"])) == Decimal("700")

    bs = ok(api.get("/reports/financial/balance-sheet?as_of=2026-11-30"))
    assert Decimal(str(bs["net_profit"])) == Decimal("700")  # التقريران يتفقان على الربح
    assert Decimal(str(bs["total_assets"])) == Decimal("1200")  # نقدية 200 + مدينون 1000
    assert Decimal(str(bs["total_liabilities"])) == Decimal("0")
    assert Decimal(str(bs["total_equity"])) == Decimal("1200")  # رأس مال 500 + ربح 700
    assert bs["is_balanced"] is True
    # المعادلة رقميًا لا شعوريًا
    assert Decimal(str(bs["total_assets"])) == Decimal(str(bs["total_liabilities"])) + Decimal(str(bs["total_equity"]))


def test_zero_reorder_level_is_not_a_low_stock_alert(api):
    """حد الطلب غير المضبوط (صفر) لا يُعامل كنقص مخزون ولا كتوصية إعادة طلب."""
    warehouse = ok(api.post("/warehouses", json={"name": "Main", "code": "W1"}), 201)
    unconfigured = ok(api.post("/products", json={
        "sku": "NO-ROP", "name": "بدون حد إعادة طلب", "sale_price": "10",
        "cost_price": "5", "quantity": 0, "reorder_level": 0,
    }), 201)
    configured = ok(api.post("/products", json={
        "sku": "HAS-ROP", "name": "له حد إعادة طلب", "sale_price": "10",
        "cost_price": "5", "quantity": 2, "reorder_level": 5, "warehouse_id": warehouse["id"],
    }), 201)

    low_stock = ok(api.get("/reports/low-stock"))
    assert [row["id"] for row in low_stock] == [configured["id"]]
    assert unconfigured["id"] not in {row["id"] for row in low_stock}

    dashboard = ok(api.get("/reports/dashboard"))
    assert dashboard["low_stock_products"] == 1
    alerts = ok(api.get("/reports/dashboard/alerts"))
    low_alert = next(alert for alert in alerts if alert["kind"] == "low_stock")
    assert low_alert["count"] == 1


def test_date_windows_zero_out_correctly(api):
    """النطاق الزمني يعمل: فترة قبل العمليات = أصفار، وبعدها = القيم كاملة."""
    _seed_operations(api)
    before = ok(api.get("/reports/financial/profit-loss?date_from=2026-01-01&date_to=2026-10-31"))
    assert Decimal(str(before["net_profit"])) == Decimal("0")
    after = ok(api.get("/reports/financial/profit-loss?date_from=2026-11-01&date_to=2026-11-30"))
    assert Decimal(str(after["net_profit"])) == Decimal("700")
    # الميزانية حتى منتصف نوفمبر تشمل كل شيء (العمليات يوم 15)
    mid = ok(api.get("/reports/financial/balance-sheet?as_of=2026-11-15"))
    assert mid["is_balanced"] is True
    pre = ok(api.get("/reports/financial/balance-sheet?as_of=2026-11-14"))
    assert Decimal(str(pre["total_assets"])) == Decimal("0")
