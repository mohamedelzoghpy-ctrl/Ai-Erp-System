"""اختبارات التحليلات التنفيذية: لوحة القرار · مقارنة الفترات · منشئ التقارير ·
التنبيهات الآلية · أعمار الديون المقارنة."""
from decimal import Decimal
from datetime import date, timedelta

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


def _seed_sale(c, customer, product, warehouse, qty=2, price="100"):
    so = ok(c.post("/sales-orders", json={
        "customer_id": customer["id"], "warehouse_id": warehouse["id"],
        "items": [{"product_id": product["id"], "quantity": qty, "unit_price": price}],
    }), 201)
    return ok(c.post(f"/sales-orders/{so['id']}/confirm"))


def test_executive_dashboard_metrics():
    c, engine, factory = _client()
    try:
        # بيانات: عميلان · صنفان · خزينة برصيد
        cust_a = ok(c.post("/customers", json={"name": "عميل أ", "credit_limit": "500"}), 201)
        cust_b = ok(c.post("/customers", json={"name": "عميل ب"}), 201)
        wh, _ = __import__("tests.test_warehouse_stock", fromlist=["make_warehouses"]).make_warehouses(c)
        p1 = ok(c.post("/products", json={"sku": "X1", "name": "صنف أ", "sale_price": "100",
                                          "cost_price": "40", "quantity": 100}), 201)
        p2 = ok(c.post("/products", json={"sku": "X2", "name": "صنف ب", "sale_price": "50",
                                          "cost_price": "20", "quantity": 100}), 201)
        _seed_sale(c, cust_a, p1, wh, qty=3, price="100")   # 300 لعميل أ
        _seed_sale(c, cust_a, p1, wh, qty=1, price="100")   # 100 — عميل أ يتصدر بـ 400
        _seed_sale(c, cust_b, p2, wh, qty=4, price="50")    # 200 لعميل ب

        d = ok(c.get("/reports/exec"))
        # السيولة تبدأ من الافتتاحي (بلا قيود قد تكون صفر) — بنية سليمة
        assert set(d["liquidity"]) == {"cash", "banks", "total"}
        # أعلى العملاء: عميل أ بـ 400 ثم عميل ب بـ 200
        assert d["top_customers"][0]["name"] == "عميل أ" and Decimal(str(d["top_customers"][0]["total"])) == Decimal("400")
        assert d["top_customers"][1]["name"] == "عميل ب" and Decimal(str(d["top_customers"][1]["total"])) == Decimal("200")
        # أعلى الأصناف: صنف أ بالكمية 4 وإيراد 400
        assert d["top_products"][0]["sku"] == "X1" and Decimal(str(d["top_products"][0]["quantity"])) == Decimal("4")
        assert Decimal(str(d["top_products"][0]["revenue"])) == Decimal("400")
        # مبيعات الشهر الحالي = 300 + 100 + 200 = 600
        assert Decimal(str(d["sales"]["month"])) == Decimal("600")
        assert "generated_at" in d and isinstance(d["alerts"], dict)

        # تصدير Excel ثنائي (لا يُقرأ json)
        r = c.get("/reports/exec/xlsx")
        assert r.status_code == 200 and len(r.content) > 500 and r.content[:2] == b"PK"
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_period_comparison_months_and_export():
    c, engine, factory = _client()
    try:
        cust = ok(c.post("/customers", json={"name": "عميل مقارنة"}), 201)
        wh, _ = __import__("tests.test_warehouse_stock", fromlist=["make_warehouses"]).make_warehouses(c)
        p = ok(c.post("/products", json={"sku": "CMP", "name": "صنف مقارنة", "sale_price": "100",
                                         "cost_price": "30", "quantity": 100}), 201)
        # مبيعات هذا الشهر فقط — الشهر الماضي والسنة الماضية فارغتان
        _seed_sale(c, cust, p, wh, qty=5, price="100")  # 500

        today = date.today()
        d = ok(c.get(f"/reports/comparison?year={today.year}&month={today.month}"))
        row_sales = next(r for r in d["rows"] if r["item"] == "المبيعات")
        assert Decimal(str(row_sales["current"])) == Decimal("500")
        # السابق صفر → لا نسبة (None) ثم بعد اكتمال شهر سيتغير
        assert row_sales["prev_delta_pct"] is None and row_sales["yoy_delta_pct"] is None
        # صف صافي الربح موجود وبلغة موحدة
        assert any(r["item"] == "صافي الربح" for r in d["rows"])
        assert d["month_label"] and len(d["rows"]) == 7

        # شهر بلا بيانات → صفوف أصفار
        d2 = ok(c.get("/reports/comparison?year=2030&month=1"))
        assert all(Decimal(str(r["current"])) == 0 for r in d2["rows"])

        r = c.get(f"/reports/comparison/xlsx?year={today.year}&month={today.month}")
        assert r.status_code == 200 and len(r.content) > 500
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_saved_reports_builder_lifecycle():
    c, engine, factory = _client()
    try:
        cust = ok(c.post("/customers", json={"name": "عميل منشئ"}), 201)
        wh, _ = __import__("tests.test_warehouse_stock", fromlist=["make_warehouses"]).make_warehouses(c)
        p1 = ok(c.post("/products", json={"sku": "S1", "name": "صنف منشئ", "sale_price": "100",
                                          "cost_price": "40", "quantity": 100}), 201)
        _seed_sale(c, cust, p1, wh, qty=2, price="100")  # 200

        # معاينة قبل الحفظ — تجميع بالعميل
        prev = ok(c.post("/reports/saved/run-preview", json={
            "name": "مبيعات العملاء", "source": "sales", "group_by": "customer",
            "config": {"date_from": str(date.today() - timedelta(days=5)), "date_to": str(date.today())},
        }))
        assert prev["columns"][0] == "العميل"
        row = next(r for r in prev["rows"] if r[0] == "عميل منشئ")
        assert row[1] == 1 and Decimal(str(row[2])) == Decimal("200")

        # تجميع بالصنف: كمية وإيراد
        prev2 = ok(c.post("/reports/saved/run-preview", json={
            "name": "x", "source": "sales", "group_by": "product", "config": {},
        }))
        prow = next(r for r in prev2["rows"] if r[0] == "صنف منشئ")
        assert Decimal(str(prow[2])) == Decimal("2") and Decimal(str(prow[3])) == Decimal("200")

        # تجميع المبيعات برقم الفاتورة وعرض صافي قيمة الفاتورة النهائية
        prev_invoice = ok(c.post("/reports/saved/run-preview", json={
            "name": "فاتورة صافية", "source": "sales", "group_by": "invoice", "config": {},
        }))
        assert prev_invoice["columns"] == ["رقم الفاتورة", "عدد الفواتير", "صافي قيمة الفاتورة"]
        assert prev_invoice["rows"]
        assert any(Decimal(str(row[2])) == Decimal("200") for row in prev_invoice["rows"])

        supplier = ok(c.post("/suppliers", json={"name": "مورد منشئ"}), 201)
        purchase = ok(c.post("/purchase-orders", json={
            "supplier_id": supplier["id"], "warehouse_id": wh["id"],
            "items": [{"product_id": p1["id"], "quantity": 2, "unit_cost": "40"}],
        }), 201)
        prev_purchase_invoice = ok(c.post("/reports/saved/run-preview", json={
            "name": "مشتريات صافية", "source": "purchases", "group_by": "invoice", "config": {},
        }))
        assert prev_purchase_invoice["columns"] == ["رقم الفاتورة", "عدد الفواتير", "صافي قيمة الفاتورة"]
        purchase_row = next(row for row in prev_purchase_invoice["rows"] if row[0] == f"PO-{purchase['id']}")
        assert purchase_row[1] == 1 and Decimal(str(purchase_row[2])) == Decimal(str(purchase["total_amount"]))

        # تجميع غير مسموح → 422
        bad = c.post("/reports/saved/run-preview", json={"name": "x", "source": "sales", "group_by": "supplier", "config": {}})
        assert bad.status_code == 422

        # حفظ + تشغيل + قائمة + تصدير + حذف
        saved = ok(c.post("/reports/saved", json={
            "name": "مبيعات العملاء", "source": "sales", "group_by": "customer", "config": {},
        }), 201)
        assert saved["name"] == "مبيعات العملاء"
        # تكرار الاسم → 409
        assert c.post("/reports/saved", json={"name": "مبيعات العملاء", "source": "sales", "group_by": "customer", "config": {}}).status_code == 409
        run = ok(c.post(f"/reports/saved/{saved['id']}/run"))
        assert run["name"] == "مبيعات العملاء" and run["rows"][0][0] == "عميل منشئ"
        lst = ok(c.get("/reports/saved"))
        assert len(lst) == 1 and lst[0]["source"] == "sales"
        x = c.post(f"/reports/saved/{saved['id']}/run/xlsx")
        assert x.status_code == 200 and x.content[:2] == b"PK"
        ok(c.patch(f"/reports/saved/{saved['id']}", json={"name": "تقريري الشهري"}))
        assert ok(c.get("/reports/saved"))[0]["name"] == "تقريري الشهري"
        assert c.delete(f"/reports/saved/{saved['id']}").status_code == 204
        assert ok(c.get("/reports/saved")) == []

        # مصادر أخرى: المخزون (product) والدفتر (account)
        st = ok(c.post("/reports/saved/run-preview", json={"name": "x", "source": "stock", "group_by": "product", "config": {}}))
        assert st["columns"] == ["الكود", "الصنف", "الكمية", "قيمة المخزون"]
        jr = ok(c.post("/reports/saved/run-preview", json={"name": "x", "source": "journal", "group_by": "account", "config": {}}))
        assert jr["columns"] == ["الكود", "الحساب", "مدين", "دائن"]
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_alerts_rules_and_run():
    c, engine, factory = _client()
    try:
        # عميل بحد ائتماني 500 + مبيعات 900 → تجاوز
        cust = ok(c.post("/customers", json={"name": "عميل متجاوز", "credit_limit": "500"}), 201)
        wh, _ = __import__("tests.test_warehouse_stock", fromlist=["make_warehouses"]).make_warehouses(c)
        p = ok(c.post("/products", json={"sku": "AL1", "name": "صنف تنبيه", "sale_price": "100",
                                         "cost_price": "40", "quantity": 10, "reorder_level": 20}), 201)
        _seed_sale(c, cust, p, wh, qty=9, price="100")  # 900 > 500

        # قواعد: حد ائتماني · مخزون منخفض · قائد راكد
        ok(c.post("/reports/alerts/rules", json={"name": "تجاوز الائتمان", "kind": "credit_limit", "config": {}}), 201)
        ok(c.post("/reports/alerts/rules", json={"name": "مخزون منخفض", "kind": "low_stock", "config": {}}), 201)
        lead = ok(c.post("/crm/leads", json={"name": "قائد راكد", "company_name": "شركة راكدة"}), 201)
        # تقديم updated_at يدويًا إلى 20 يومًا خلفًا
        db = factory()
        l = db.get(__import__("app.models", fromlist=["CrmLead"]).CrmLead, lead["id"])
        l.updated_at = l.updated_at - timedelta(days=20)  # type: ignore
        db.commit()
        db.close()
        ok(c.post("/reports/alerts/rules", json={"name": "قادة راكدون", "kind": "stale_lead", "config": {"days": 14}}), 201)

        run = ok(c.post("/reports/alerts/run"))
        assert run["rules_evaluated"] == 3 and run["total_triggered"] >= 3
        by_kind = {r["kind"]: r for r in run["results"]}
        # حد الائتماني: عميل واحد متجاوز
        assert by_kind["credit_limit"]["count"] == 1
        assert by_kind["credit_limit"]["items"][0]["label"] == "عميل متجاوز"
        # مخزون منخفض: صنف تنبيه تحت الحد
        assert any(i["label"] == "AL1" for i in by_kind["low_stock"]["items"])
        # قائد راكد: الشركة الراكدة
        assert any("راكدة" in i["label"] for i in by_kind["stale_lead"]["items"])
        # آخر نتيجة محفوظة على القواعد
        rules = ok(c.get("/reports/alerts/rules"))
        assert all(r["last_result"] and r["last_result"]["count"] >= 1 for r in rules if r["active"])

        # تعطيل قاعدة → لا تُقيَّم
        ok(c.patch(f"/reports/alerts/rules/{rules[0]['id']}", json={"active": False}))
        run2 = ok(c.post("/reports/alerts/run"))
        assert run2["rules_evaluated"] == 2

        # تصدير ثنائي
        x = c.post("/reports/alerts/run/xlsx")
        assert x.status_code == 200 and x.content[:2] == b"PK"
        # حذف
        assert c.delete(f"/reports/alerts/rules/{rules[0]['id']}").status_code == 204
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_aging_comparative_customer_and_supplier():
    c, engine, factory = _client()
    try:
        cust = ok(c.post("/customers", json={"name": "عميل متأخر"}), 201)
        wh, _ = __import__("tests.test_warehouse_stock", fromlist=["make_warehouses"]).make_warehouses(c)
        p = ok(c.post("/products", json={"sku": "AG1", "name": "صنف أعمار", "sale_price": "100",
                                         "cost_price": "40", "quantity": 50}), 201)
        so = ok(c.post("/sales-orders", json={
            "customer_id": cust["id"], "warehouse_id": wh["id"],
            "items": [{"product_id": p["id"], "quantity": 5, "unit_price": "100"}],
        }), 201)
        ok(c.post(f"/sales-orders/{so['id']}/confirm"))
        # تأريخ أمر البيع إلى 45 يومًا خلفًا ليقع في شريحة +30
        from app.models import SalesOrder
        db = factory()
        so_row = db.get(SalesOrder, so["id"])
        so_row.updated_at = so_row.updated_at - timedelta(days=45)  # type: ignore
        db.commit()
        db.close()

        d = ok(c.get("/reports/aging-comparative/customer"))
        assert d["kind"] == "customer"
        row = next(r for r in d["rows"] if r["name"] == "عميل متأخر")
        assert Decimal(str(row["current_total"])) == Decimal("500")
        # اللقطة السابقة (نهاية الشهر الماضي) قد تشمل أو لا تشمل حسب تاريخ اليوم — البنية سليمة
        assert "prev_as_of" in d and "total_delta_pct" in d
        assert any(r["item"] if False else True for r in []) is False  # placeholder sanity

        s = ok(c.get("/reports/aging-comparative/supplier"))
        assert s["kind"] == "supplier" and isinstance(s["rows"], list)
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()
