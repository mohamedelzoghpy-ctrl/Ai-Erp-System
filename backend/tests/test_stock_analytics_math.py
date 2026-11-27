"""تحليلات المخزون: حدود تصنيف ABC، فلتر المخزن على المبيعات، ومجاميع الملخص."""

import pytest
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
    yield client
    app.dependency_overrides.pop(get_db, None)


def ok(resp, code=200):
    assert resp.status_code == code, (resp.status_code, resp.text)
    return resp.json() if resp.content else None


def make_product(c, sku, qty, wid, cost="1"):
    return ok(c.post("/products", json={"sku": sku, "name": f"Item {sku}", "sale_price": "10", "cost_price": cost,
                                        "quantity": qty, "warehouse_id": wid}), 201)


def draft_so(c, customer_id, warehouse_id, product_id, qty):
    return ok(c.post("/sales-orders", json={
        "customer_id": customer_id, "warehouse_id": warehouse_id,
        "items": [{"product_id": product_id, "quantity": qty, "unit_price": "10"}],
    }), 201)


def test_abc_boundaries_80_15_5(api):
    """قيم 80 / 15 / 5 من إجمالي 100: التراكم 0.80 يبقى A (حد شامل)، و0.95 يبقى B، والباقي C."""
    c = api
    w1 = ok(c.post("/warehouses", json={"name": "Main", "code": "W1"}), 201)
    a = make_product(c, "ABC-A", 80, w1["id"])
    b = make_product(c, "ABC-B", 15, w1["id"])
    d = make_product(c, "ABC-C", 5, w1["id"])

    rep = ok(c.get("/reports/stock-analytics"))
    classes = {r["product_id"]: r["abc_class"] for r in rep["rows"]}
    assert classes[a["id"]] == "A"
    assert classes[b["id"]] == "B"
    assert classes[d["id"]] == "C"
    assert rep["summary"]["total_value"] == 100.0
    assert rep["summary"]["class_a_value"] == 80.0


def test_zero_stock_and_zero_cost_items_have_no_abc_class(api):
    """الأصناف بلا رصيد أو بلا تكلفة لا تُصنَّف ABC ولا تُحسب كراكدة."""
    c = api
    w1 = ok(c.post("/warehouses", json={"name": "Main", "code": "W1"}), 201)
    empty = make_product(c, "ZERO-Q", 0, w1["id"])
    free = make_product(c, "ZERO-C", 10, w1["id"], cost="0")
    rep = ok(c.get("/reports/stock-analytics"))
    rows = {r["product_id"]: r for r in rep["rows"]}
    assert rows[empty["id"]]["abc_class"] is None and rows[empty["id"]]["is_dead"] is False
    assert rows[free["id"]]["abc_class"] is None
    assert rep["summary"]["total_value"] == 0.0


def test_warehouse_filter_excludes_other_warehouse_sales(api):
    """بيع من المخزن الثاني لا يظهر عند فلترة المخزن الأول."""
    c = api
    w1 = ok(c.post("/warehouses", json={"name": "Main", "code": "W1"}), 201)
    w2 = ok(c.post("/warehouses", json={"name": "Shop", "code": "W2"}), 201)
    p = make_product(c, "WF-A", 10, w2["id"])
    cust = ok(c.post("/customers", json={"name": "C-WF"}), 201)
    ok(c.post(f"/sales-orders/{draft_so(c, cust['id'], w2['id'], p['id'], 3)['id']}/confirm"))

    everywhere = {r["product_id"]: r for r in ok(c.get("/reports/stock-analytics"))["rows"]}
    assert everywhere[p["id"]]["sold_qty"] == 3

    only_w1 = ok(c.get(f"/reports/stock-analytics?warehouse_id={w1['id']}"))
    assert all(r["product_id"] != p["id"] for r in only_w1["rows"])
    assert only_w1["summary"]["sold_value_period"] == 0.0
