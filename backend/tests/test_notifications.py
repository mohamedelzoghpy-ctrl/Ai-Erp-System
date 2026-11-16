"""اختبارات صندوق الإشعارات + دفع تنبيهات المجدول للإدارة + مؤشر الموازنة باللوحة."""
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


def test_notifications_box_and_manual_run_notifies():
    """التشغيل اليدوي للتنبيهات يُشعر الإدارة · الصندوق: قراءة/تعليم/تعليم الكل · بلا تكرار مُزعج."""
    c, engine, _ = _client()
    try:
        # عميل تجاوز حد الائتماني
        cust = ok(c.post("/customers", json={"name": "عميل إشعار", "credit_limit": "500"}), 201)
        wh = ok(c.post("/warehouses", json={"name": "مخزن إشعارات", "branch_id": 1}), 201)
        p = ok(c.post("/products", json={"sku": "NTF1", "name": "صنف إشعار", "sale_price": "100",
                                         "cost_price": "40", "quantity": 100}), 201)
        so = ok(c.post("/sales-orders", json={
            "customer_id": cust["id"], "warehouse_id": wh["id"],
            "items": [{"product_id": p["id"], "quantity": 9, "unit_price": "100"}],
        }), 201)
        ok(c.post(f"/sales-orders/{so['id']}/confirm"))
        ok(c.post("/reports/alerts/rules", json={"name": "ائتمان إشعارات", "kind": "credit_limit", "config": {}}), 201)

        # الصندوق فارغ قبل التشغيل
        assert ok(c.get("/notifications"))["unread"] == 0

        # تشغيل يدوي → إشعار للإدارة (المستخدم الحالي admin)
        run = ok(c.post("/reports/alerts/run"))
        assert run["total_triggered"] == 1

        box = ok(c.get("/notifications"))
        assert box["unread"] == 1
        item = box["items"][0]
        assert item["kind"] == "alert" and "ائتمان إشعارات" in item["title"]
        assert "عميل إشعار" in item["body"]

        # تشغيل ثانٍ بنفس البنود → لا إشعار مكرر
        ok(c.post("/reports/alerts/run"))
        assert ok(c.get("/notifications"))["unread"] == 1

        # تعليم مقروء → يختفي من غير المقروء
        ok(c.post(f"/notifications/{item['id']}/read"))
        assert ok(c.get("/notifications"))["unread"] == 0
        assert ok(c.get("/notifications", params={"unread": 0}))["unread"] == 0

        # تعليم الكل على دفعة جديدة
        cust2 = ok(c.post("/customers", json={"name": "عميل إشعار 2", "credit_limit": "100"}), 201)
        so2 = ok(c.post("/sales-orders", json={
            "customer_id": cust2["id"], "warehouse_id": wh["id"],
            "items": [{"product_id": p["id"], "quantity": 5, "unit_price": "100"}],
        }), 201)
        ok(c.post(f"/sales-orders/{so2['id']}/confirm"))
        ok(c.post("/reports/alerts/run"))  # بنود جديدة (عميل 2) → إشعار جديد
        assert ok(c.get("/notifications"))["unread"] >= 1
        marked = ok(c.post("/notifications/read-all"))
        assert marked["marked"] >= 1
        assert ok(c.get("/notifications"))["unread"] == 0

        # إشعار مستخدم آخر غير مرئي (عزل): أنشئ مستخدمًا وأتحقق من فراغ صندوقه
        other = ok(c.post("/auth/users", json={
            "username": "manager2", "password": "other-pass99", "full_name": "مدير ثانٍ", "role": "manager",
        }), 201)
        token2 = c.post("/auth/login", data={"username": "manager2", "password": "other-pass99"}).json()["access_token"]
        c.headers["Authorization"] = f"Bearer {token2}"
        assert ok(c.get("/notifications"))["unread"] == 0
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_exec_budget_snapshot_indicator():
    """اللوحة التنفيذية تعرض مؤشر تحقق موازنة السنة الحالية لهذا الشهر."""
    c, engine, _ = _client()
    try:
        accs = {a["code"]: a for a in ok(c.get("/chart-of-accounts"))}
        rev, exp = accs["4101"], accs["5100"]

        # بلا موازنة → مؤشر None
        assert ok(c.get("/reports/exec"))["budget"] is None

        # موازنة السنة الحالية: شهر الحالي ميزانية 1000
        from datetime import date
        today = date.today()
        b = ok(c.post("/budgets", json={"year": today.year, "lines": [
            {"account_id": rev["id"], "month": today.month, "amount": "1000"},
            {"account_id": exp["id"], "month": today.month, "amount": "200"},
        ]}), 201)
        assert b["lines_count"] == 2

        # فعلي هذا الشهر: إيراد 600 (قيود مُرحّلة عبر بيع نقطي… أبسط: قيد مباشر بمحرك)
        from app.accounting import AccountingEngine
        from app import models as _models
        db = None
        from sqlalchemy.orm import sessionmaker as sm
        db = (sm(bind=engine))()
        company_id = db.query(_models.Company.id).first()[0]  # type: ignore[attr-defined]
        cash = db.query(_models.ChartAccount).filter(_models.ChartAccount.code == "1111").first()
        AccountingEngine.create_entry(db=db, company_id=company_id, user_id=1, description="إيراد الشهر",
                                      items=[{"account_id": cash.id, "debit": "600", "credit": "0"},
                                             {"account_id": rev["id"], "debit": "0", "credit": "600"}])
        db.commit()
        db.close()

        d = ok(c.get("/reports/exec"))
        snap = d["budget"]
        assert Decimal(str(snap["month_budget"])) == Decimal("1200")  # 1000 إيراد + 200 مصروف
        assert Decimal(str(snap["month_actual"])) == Decimal("600")  # إيراد 600 + مصروف صفر
        assert snap["utilization_pct"] is not None
        assert 0 < snap["utilization_pct"] < 200
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()
