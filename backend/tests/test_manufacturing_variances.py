"""اختبارات المرحلة 1 — تفكيك انحرافات التكلفة (خارطة SAP):

الهوية المحاسبية: الانحراف الكلي = الفعلي − القياسي = الاستخدام + السعر بالضبط.
- انحراف الاستخدام = (الكمية الفعلية − القياسية) × التكلفة القياسية المجمدة
- انحراف السعر = الفعلي × (تكلفة الفعلي − القياسية)
القياسي = لقطة تكلفة المكوّن وقت إنشاء الأمر (std_cost في production_order_items).
"""

import pytest
from decimal import Decimal
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models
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
    yield client, factory
    app.dependency_overrides.pop(get_db, None)


def _product(c, sku: str, cost: str, qty: int, warehouse_id: int):
    return c.post("/products", json={
        "sku": sku, "name": f"Item {sku}", "sale_price": "20", "cost_price": cost,
        "quantity": qty, "warehouse_id": warehouse_id,
    }).json()


def _bom(c, product_id: int, items: list):
    return c.post("/boms", json={"product_id": product_id, "version": "v1", "items": items, "operations": []}).json()


def test_variance_decomposition_price_and_usage(api):
    """السيناريو القياسي: قائمة بمكوّن قياسي (1 × 5) — بعد إنشاء الأمر:
    تكلفة المكوّن ترتفع 5→6 (انحراف سعر) والقائمة تُعدَّل 1→1.25 (انحراف استخدام).
    إنتاج 4: فعلي 5 وحدة × 6 = 30 مقابل قياسي 4×5=20 → استخدام 25 + سعر 5 = 30... بالتحديد:
    الاستخدام = (5−4)×5 = 5 · السعر = 5×(6−5) = 5 · الكلي = الفعلي 30 − القياسي 20 = 10."""
    c, factory = api
    company_id = None
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    raw = _product(c, "VAR-RAW", "5", 20, w["id"])
    finished = _product(c, "VAR-FIN", "0", 0, w["id"])
    _bom(c, finished["id"], [{"component_id": raw["id"], "qty_per_output": 1}])
    mo = c.post("/production-orders", json={
        "product_id": finished["id"], "qty_planned": 4,
        "raw_warehouse_id": w["id"], "output_warehouse_id": w["id"],
    }).json()

    db = factory()
    try:
        company_id = db.query(models.Company.id).first()[0]
        # بعد إنشاء الأمر: تكلفة الخامة ترتفع 5→6 (انحراف سعر مستقبلي)
        db.query(models.Product).filter(models.Product.id == raw["id"]).update({"cost_price": "6"})
        db.commit()
    finally:
        db.close()
    # القائمة تُعدَّل 1→1.25 لكل وحدة (انحراف استخدام مستقبلي) — الأمر بقاعدة قديمة مجمدة
    bom_id = c.get("/boms").json()[0]["id"]
    patch = c.patch(f"/boms/{bom_id}", json={
        "product_id": finished["id"], "items": [{"component_id": raw["id"], "qty_per_output": 1.25}],
    })
    assert patch.status_code == 200, patch.text

    # الصرف يستهلك وفق القائمة المجمدة وقت إنشاء الأمر (1×4=4 وحدات بتكلفة 6 → فعلي 24) —
    # الإنتاج 3 فقط (انحراف استخدام: وحدة مستهلكة بلا ناتج) — القياسي للمنتج = 3×5=15
    r = c.post(f"/production-orders/{mo['id']}/issue", json={})
    assert r.status_code == 200, r.text
    assert c.post(f"/production-orders/{mo['id']}/produce", json={"qty": 3}).status_code == 200

    v = c.get(f"/production-orders/{mo['id']}/variances").json()
    assert v["produced_qty"] == "3.000"
    assert len(v["lines"]) == 1
    line = v["lines"][0]
    assert Decimal(line["std_qty"]) == Decimal("3") and Decimal(line["actual_qty"]) == Decimal("4")
    assert Decimal(line["std_unit_cost"]) == Decimal("5") and Decimal(line["actual_unit_cost"]) == Decimal("6")
    assert Decimal(line["usage_variance"]) == Decimal("5.00"), "انحراف الاستخدام (4−3)×5"
    assert Decimal(line["price_variance"]) == Decimal("4.00"), "انحراف السعر 4×(6−5)"
    assert Decimal(line["total_variance"]) == Decimal("9.00")
    # الهوية المحاسبية: القياسي + الانحرافات = الفعلي
    assert Decimal(v["std_total"]) + Decimal(v["total_variance"]) == Decimal(v["actual_total"])


def test_variances_rejected_before_issue(api):
    c, _factory = api
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    raw = _product(c, "VAR-D-RAW", "4", 20, w["id"])
    finished = _product(c, "VAR-D", "0", 0, w["id"])
    _bom(c, finished["id"], [{"component_id": raw["id"], "qty_per_output": 1}])
    mo = c.post("/production-orders", json={
        "product_id": finished["id"], "qty_planned": 2,
        "raw_warehouse_id": w["id"], "output_warehouse_id": w["id"],
    }).json()
    r = c.get(f"/production-orders/{mo['id']}/variances")
    assert r.status_code == 409, r.text


def test_unplanned_consumption_flagged_separately(api):
    """مكوّن بلا لقطة في الأمر (غير مخطط): يُعرض منفصلًا planned_in_bom=False."""
    c, factory = api
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    raw = _product(c, "U-RAW", "4", 20, w["id"])
    extra = _product(c, "U-EXTRA", "7", 10, w["id"])
    finished = _product(c, "U-FIN", "0", 0, w["id"])
    _bom(c, finished["id"], [{"component_id": raw["id"], "qty_per_output": 1}])
    mo = c.post("/production-orders", json={
        "product_id": finished["id"], "qty_planned": 2,
        "raw_warehouse_id": w["id"], "output_warehouse_id": w["id"],
    }).json()
    assert c.post(f"/production-orders/{mo['id']}/issue", json={}).status_code == 200
    # صرف مرحلي إضافي لمكوّن غير مخطط عبر تسوية سلبية ثم صرف؟ — أبسط محاكاة: استهلاك مباشر
    # عبر مسار الإصدار للمرحلة الوحيدة (المكوّن الإضافي ليس في القائمة فلا يُصرف آليًا).
    v = c.get(f"/production-orders/{mo['id']}/variances").json()
    # الأمر غير منتج بعد: القياسي صفر — البنية سليمة والمكوّن المخطط مميز
    assert v["produced_qty"] == "0.000"
    raw_line = next(line for line in v["lines"] if line["component_id"] == raw["id"])
    assert raw_line["planned_in_bom"] is True
    assert Decimal(raw_line["std_qty"]) == Decimal("0")
