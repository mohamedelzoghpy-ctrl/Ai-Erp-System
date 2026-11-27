"""تغطية المرتجعات: القراءة والفلترة، تعديل مرتجع البيع (الكميات والسقف والمردود النقدي)،
المرتجع المستقل، وملفات PDF لمرتجعي البيع والشراء."""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from tests.test_warehouse_stock import make_product, make_warehouses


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
    yield client
    app.dependency_overrides.pop(get_db, None)


def ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


def stock_of(c, product_id, warehouse_id):
    for r in ok(c.get(f"/products/{product_id}/stock")):
        if r["warehouse_id"] == warehouse_id:
            return r["quantity"]
    return 0


def sold_order(c, qty=5, sku="SR"):
    w1, _ = make_warehouses(c)
    p = make_product(c, sku, 20, w1["id"])
    cust = ok(c.post("/customers", json={"name": f"عميل {sku}"}), 201)
    order = ok(c.post("/sales-orders", json={
        "customer_id": cust["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": qty, "unit_price": "10"}],
    }), 201)
    ok(c.post(f"/sales-orders/{order['id']}/confirm"))
    return w1, p, cust, order


def sales_return(c, order, qty=2, refund="0", **extra):
    return ok(c.post("/sales-returns", json={
        "order_id": order["id"], "items": [{"order_item_id": order["items"][0]["id"], "quantity": qty}],
        "refund_amount": refund, **extra,
    }), 201)


def test_sales_returns_list_filters_and_get(api):
    w1, p, cust, order = sold_order(api, qty=5, sku="LST")
    r1 = sales_return(api, order, qty=1, notes="كسر في الشحن")
    rows = ok(api.get(f"/sales-returns?order_id={order['id']}"))
    assert [r["id"] for r in rows] == [r1["id"]]
    assert len(ok(api.get(f"/sales-returns?party_id={cust['id']}"))) == 1
    assert len(ok(api.get("/sales-returns?party_id=999999"))) == 0
    assert len(ok(api.get(f"/sales-returns?search={cust['name']}"))) == 1
    assert len(ok(api.get("/sales-returns?search=كسر"))) == 1
    assert len(ok(api.get(f"/sales-returns?search={r1['id']}"))) == 1
    assert len(ok(api.get(f"/sales-returns?search={order['id']}"))) >= 1
    assert len(ok(api.get("/sales-returns?search=zzz-none"))) == 0
    assert ok(api.get(f"/sales-returns/{r1['id']}"))["id"] == r1["id"]
    ok(api.get("/sales-returns/999999"), 404)


def test_sales_return_update_quantity_stock_and_guards(api):
    w1, p, cust, order = sold_order(api, qty=5, sku="UPD")
    ret = sales_return(api, order, qty=2)
    line = ret["items"][0]["id"]
    assert stock_of(api, p["id"], w1["id"]) == 17  # 20 - 5 + 2

    # تقليص 2 → 1 يعيد وحدة للمخزن ويعيد الترحيل
    upd = ok(api.put(f"/sales-returns/{ret['id']}", json={"items": [{"return_item_id": line, "quantity": 1}], "notes": "معدَّل"}))
    assert "معدَّل" in (upd["notes"] or "")
    assert stock_of(api, p["id"], w1["id"]) == 16  # 17 - 1 (the return now restores 1 instead of 2)

    # زيادة فوق بقية بند الأمر (5) مرفوضة
    ok(api.put(f"/sales-returns/{ret['id']}", json={"items": [{"return_item_id": line, "quantity": 6}]}), 409)
    # بند غير موجود في المرتجع
    ok(api.put(f"/sales-returns/{ret['id']}", json={"items": [{"return_item_id": 999999, "quantity": 1}]}), 422)
    # مرتجع غير موجود
    ok(api.put("/sales-returns/999999", json={"items": [{"return_item_id": line, "quantity": 1}]}), 404)

    # زيادة إلى 4 (ضمن السقف 5): المخزن = 20 - 5 + 4
    ok(api.put(f"/sales-returns/{ret['id']}", json={"items": [{"return_item_id": line, "quantity": 4}]}))
    assert stock_of(api, p["id"], w1["id"]) == 19


def test_sales_return_with_cash_refund_cannot_be_edited(api):
    w1, p, cust, order = sold_order(api, qty=3, sku="CSH")
    ret = sales_return(api, order, qty=1, refund="10", method="cash")
    ok(api.put(f"/sales-returns/{ret['id']}", json={"items": [{"return_item_id": ret["items"][0]["id"], "quantity": 1}]}), 409)


def test_standalone_sales_return_and_pdf(api):
    w1, _ = make_warehouses(api)
    p = make_product(api, "STD", 0, w1["id"])
    ret = ok(api.post("/sales-returns", json={
        "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 2, "unit_price": "25"}],
        "refund_amount": "0",
    }), 201)
    assert ret["order_id"] is None
    assert stock_of(api, p["id"], w1["id"]) == 2

    pdf = api.get(f"/sales-returns/{ret['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    ok(api.get("/sales-returns/999999/pdf"), 404)


def test_purchase_return_pdf_and_missing_paths(api):
    w1, _ = make_warehouses(api)
    sup = ok(api.post("/suppliers", json={"name": "مورد PDF"}), 201)
    p = make_product(api, "PDF", 0, w1["id"])
    po = ok(api.post("/purchase-orders", json={
        "supplier_id": sup["id"], "warehouse_id": w1["id"], "payment_mode": "credit",
        "items": [{"product_id": p["id"], "quantity": 4, "unit_cost": "5"}],
    }), 201)
    ret = ok(api.post("/purchase-returns", json={
        "order_id": po["id"], "items": [{"order_item_id": po["items"][0]["id"], "quantity": 1}],
        "refund_amount": "0", "method": "cash",
    }), 201)
    pdf = api.get(f"/purchase-returns/{ret['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    ok(api.get("/purchase-returns/999999/pdf"), 404)
    ok(api.put("/purchase-returns/999999", json={"items": [{"return_item_id": 1, "quantity": 1}]}), 404)
    ok(api.delete("/purchase-returns/999999"), 404)
    ok(api.delete("/sales-returns/999999"), 404)
    assert Decimal(str(ret["total_amount"])) == Decimal("5.00")
