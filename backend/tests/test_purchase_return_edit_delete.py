"""اختبارات تعديل وحذف مرتجعات الشراء:
PUT /purchase-returns/{id} (الكميات والملاحظات فقط): فرق المخزون بحركة واحدة + عكس القيد وإعادة ترحيله ·
DELETE /purchase-returns/{id}: إرجاع المخزون + قيد عكسي ثم الحذف ·
الحراس (409): مردود نقدي بسند صرف · زيادة كمية فوق المتاح · تجاوز سقف بند الأمر.
"""
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from tests.test_warehouse_stock import make_warehouses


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


def make_received_po(c, supplier_id, warehouse_id, product_id, qty=10, cost="5"):
    """أمر شراء باستلام فوري آجل — مخزون جاهز للمرتجع."""
    po = ok(c.post("/purchase-orders", json={
        "supplier_id": supplier_id, "warehouse_id": warehouse_id, "payment_mode": "credit",
        "items": [{"product_id": product_id, "quantity": qty, "unit_cost": cost}],
    }), 201)
    assert po["status"] == "received"
    return po


def make_return(c, po, qty=2):
    item = po["items"][0]
    return ok(c.post("/purchase-returns", json={
        "order_id": po["id"],
        "items": [{"order_item_id": item["id"], "quantity": qty}],
        "refund_amount": "0", "method": "cash", "notes": "مرتجع اختبار",
    }), 201)


# ================================================== تعديل المرتجع

def test_update_return_quantity_adjusts_stock_and_ledger(api):
    c = api
    w1, _ = make_warehouses(c)
    sup = ok(c.post("/suppliers", json={"name": "مورد مرتجع"}), 201)
    p = ok(c.post("/products", json={"sku": "RT1", "name": "صنف مرتجع", "sale_price": "10", "cost_price": "5", "quantity": 0}), 201)
    po = make_received_po(c, sup["id"], w1["id"], p["id"], qty=10, cost="5")
    ret = make_return(c, po, qty=4)
    assert stock_of(c, p["id"], w1["id"]) == 6  # 10 − 4

    # تقليص المرتجع 4 → 1: ترجع 3 للرف
    updated = ok(c.put(f"/purchase-returns/{ret['id']}", json={
        "items": [{"return_item_id": ret["items"][0]["id"], "quantity": 1}],
        "notes": "مرتجع معدَّل",
    }))
    assert Decimal(str(updated["total_amount"])) == Decimal("5.00")
    assert stock_of(c, p["id"], w1["id"]) == 9  # 6 + 3
    rows = ok(c.get("/general-ledger?limit=500"))
    descs = [r["description"] for r in rows]
    assert f"Purchase Return Reversal PR-{ret['id']}" in descs
    assert "مرتجع معدَّل" in (updated["notes"] or "")

    # زيادة المرتجع 1 → 8: خصم إضافي 7 من المخزون
    updated2 = ok(c.put(f"/purchase-returns/{ret['id']}", json={
        "items": [{"return_item_id": ret["items"][0]["id"], "quantity": 8}],
    }))
    assert Decimal(str(updated2["total_amount"])) == Decimal("40.00")
    assert stock_of(c, p["id"], w1["id"]) == 2  # 9 − 7


def test_update_can_add_remove_order_line_and_change_unit_cost(api):
    c = api
    w1, _ = make_warehouses(c)
    sup = ok(c.post("/suppliers", json={"name": "مورد تعديل البنود"}), 201)
    p1 = ok(c.post("/products", json={"sku": "AD1", "name": "الصنف الأول", "sale_price": "10", "cost_price": "5", "quantity": 0}), 201)
    p2 = ok(c.post("/products", json={"sku": "AD2", "name": "الصنف الثاني", "sale_price": "20", "cost_price": "8", "quantity": 0}), 201)
    po = ok(c.post("/purchase-orders", json={
        "supplier_id": sup["id"], "warehouse_id": w1["id"], "payment_mode": "credit",
        "items": [
            {"product_id": p1["id"], "quantity": 5, "unit_cost": "5"},
            {"product_id": p2["id"], "quantity": 4, "unit_cost": "8"},
        ],
    }), 201)
    ret = make_return(c, po, qty=2)
    original_item_id = ret["items"][0]["id"]

    added = ok(c.put(f"/purchase-returns/{ret['id']}", json={
        "items": [
            {"return_item_id": original_item_id, "quantity": 1, "unit_price": "6.25"},
            {"order_item_id": po["items"][1]["id"], "quantity": 2, "unit_price": "9"},
        ],
        "notes": "إضافة بند وتعديل التكلفة",
    }))
    assert added["id"] == ret["id"]
    assert len(added["items"]) == 2
    assert Decimal(str(added["total_amount"])) == Decimal("24.25")
    assert stock_of(c, p1["id"], w1["id"]) == 4
    assert stock_of(c, p2["id"], w1["id"]) == 2

    removed = ok(c.put(f"/purchase-returns/{ret['id']}", json={
        "items": [{"return_item_id": added["items"][1]["id"], "quantity": 1}],
        "notes": "تم حذف البند الأول",
    }))
    assert removed["id"] == ret["id"]
    assert len(removed["items"]) == 1
    assert removed["items"][0]["product_id"] == p2["id"]
    assert Decimal(str(removed["total_amount"])) == Decimal("9.00")
    assert stock_of(c, p1["id"], w1["id"]) == 5
    assert stock_of(c, p2["id"], w1["id"]) == 3


def test_update_can_add_and_remove_standalone_items(api):
    c = api
    w1, _ = make_warehouses(c)
    p1 = ok(c.post("/products", json={"sku": "SA1", "name": "صنف مستقل أول", "sale_price": "10", "cost_price": "5", "quantity": 0}), 201)
    p2 = ok(c.post("/products", json={"sku": "SA2", "name": "صنف مستقل ثان", "sale_price": "20", "cost_price": "8", "quantity": 0}), 201)
    reason = ok(c.post("/products/adjustment-reasons", json={"name": "تهيئة مرتجع مستقل"}), 201)
    ok(c.post(f"/products/{p1['id']}/adjust-stock", json={"reason_id": reason["id"], "change": 10, "warehouse_id": w1["id"]}))
    ok(c.post(f"/products/{p2['id']}/adjust-stock", json={"reason_id": reason["id"], "change": 10, "warehouse_id": w1["id"]}))
    ret = ok(c.post("/purchase-returns", json={
        "warehouse_id": w1["id"], "items": [{"product_id": p1["id"], "quantity": 2, "unit_price": "5"}],
        "refund_amount": "0", "method": "credit",
    }), 201)

    updated = ok(c.put(f"/purchase-returns/{ret['id']}", json={
        "items": [
            {"return_item_id": ret["items"][0]["id"], "quantity": 1, "unit_price": "6"},
            {"product_id": p2["id"], "quantity": 2, "unit_price": "7"},
        ],
    }))
    assert updated["id"] == ret["id"]
    assert Decimal(str(updated["total_amount"])) == Decimal("20.00")
    assert stock_of(c, p1["id"], w1["id"]) == 9
    assert stock_of(c, p2["id"], w1["id"]) == 8


def test_update_rejects_over_line_cap_and_missing_line(api):
    c = api
    w1, _ = make_warehouses(c)
    sup = ok(c.post("/suppliers", json={"name": "مورد سقف"}), 201)
    p = ok(c.post("/products", json={"sku": "CP1", "name": "صنف سقف", "sale_price": "10", "cost_price": "5", "quantity": 0}), 201)
    po = make_received_po(c, sup["id"], w1["id"], p["id"], qty=6, cost="5")
    ret1 = make_return(c, po, qty=2)
    ret2 = make_return(c, po, qty=2)  # المتبقي القابل للإرجاع للبند = 2

    # تعديل الأول إلى 5 يتجاوز سقف البند (2 + 5 > 6)
    r = c.put(f"/purchase-returns/{ret1['id']}", json={
        "items": [{"return_item_id": ret1["items"][0]["id"], "quantity": 5}],
    })
    assert r.status_code == 409
    # بند مرتجع غير موجود
    r = c.put(f"/purchase-returns/{ret1['id']}", json={
        "items": [{"return_item_id": 999999, "quantity": 1}],
    })
    assert r.status_code == 422


def test_update_rejects_quantity_beyond_available_stock(api):
    c = api
    w1, _ = make_warehouses(c)
    sup = ok(c.post("/suppliers", json={"name": "مورد أرصدة"}), 201)
    p = ok(c.post("/products", json={"sku": "AV1", "name": "صنف أرصدة", "sale_price": "10", "cost_price": "5", "quantity": 0}), 201)
    po = make_received_po(c, sup["id"], w1["id"], p["id"], qty=10, cost="5")
    ret = make_return(c, po, qty=2)
    assert stock_of(c, p["id"], w1["id"]) == 8
    # صرف المخزون المتبقي كله بتسوية
    r = c.get("/products/adjustment-reasons")
    rows = r.json() if r.status_code == 200 else []
    reason_id = rows[0]["id"] if rows else ok(c.post("/products/adjustment-reasons", json={"name": "تسوية اختبار"}), 201)["id"]
    ok(c.post(f"/products/{p['id']}/adjust-stock", json={"reason_id": reason_id, "change": -8, "warehouse_id": w1["id"]}))
    # زيادة المرتجع تحتاج خصم إضافي والمخزون صفر → مرفوض
    r = c.put(f"/purchase-returns/{ret['id']}", json={
        "items": [{"return_item_id": ret["items"][0]["id"], "quantity": 3}],
    })
    assert r.status_code == 409


def test_update_and_delete_blocked_when_refunded(api):
    c = api
    w1, _ = make_warehouses(c)
    branch = ok(c.post("/company/branches", json={"name": "فرع مردود"}), 201)
    safe = ok(c.post("/safes", json={"name": "خزينة مردود", "branch_id": branch["id"]}), 201)
    sup = ok(c.post("/suppliers", json={"name": "مورد مردود نقدي"}), 201)
    p = ok(c.post("/products", json={"sku": "RF1", "name": "صنف مردود", "sale_price": "10", "cost_price": "5", "quantity": 0}), 201)
    po = make_received_po(c, sup["id"], w1["id"], p["id"], qty=10, cost="5")
    ret = ok(c.post("/purchase-returns", json={
        "order_id": po["id"],
        "items": [{"order_item_id": po["items"][0]["id"], "quantity": 2}],
        "refund_amount": "10", "method": "cash",
    }), 201)

    assert c.put(f"/purchase-returns/{ret['id']}", json={
        "items": [{"return_item_id": ret["items"][0]["id"], "quantity": 1}],
    }).status_code == 409
    assert c.delete(f"/purchase-returns/{ret['id']}").status_code == 409
    assert c.get(f"/purchase-returns/{ret['id']}").status_code == 200


# ================================================== حذف المرتجع

def test_delete_return_restores_stock_and_reverses_entry(api):
    c = api
    w1, _ = make_warehouses(c)
    sup = ok(c.post("/suppliers", json={"name": "مورد حذف مرتجع"}), 201)
    p = ok(c.post("/products", json={"sku": "DL1", "name": "صنف حذف مرتجع", "sale_price": "10", "cost_price": "5", "quantity": 0}), 201)
    po = make_received_po(c, sup["id"], w1["id"], p["id"], qty=10, cost="5")
    ret = make_return(c, po, qty=3)
    assert stock_of(c, p["id"], w1["id"]) == 7

    assert c.delete(f"/purchase-returns/{ret['id']}").status_code == 204
    assert c.get(f"/purchase-returns/{ret['id']}").status_code == 404
    assert stock_of(c, p["id"], w1["id"]) == 10  # رجع المخزون كله
    rows = ok(c.get("/general-ledger?limit=500"))
    descs = [r["description"] for r in rows]
    assert f"Purchase Return Reversal PR-{ret['id']}" in descs
    audit = ok(c.get("/audit-logs?limit=50"))
    entry = [a for a in audit if a["action"] == "delete" and a["entity"] == "purchase_return" and a["entity_id"] == ret["id"]]
    assert entry and "قيد عكسي" in (entry[0]["summary"] or "")


def test_delete_standalone_return(api):
    """المرتجع الحر (بلا أمر) يُحذف بنفس المنطق — إرجاع المخزون فقط."""
    c = api
    w1, _ = make_warehouses(c)
    p = ok(c.post("/products", json={"sku": "ST1", "name": "صنف حر", "sale_price": "10", "cost_price": "5", "quantity": 0}), 201)
    r = c.get("/products/adjustment-reasons")
    rows = r.json() if r.status_code == 200 else []
    reason_id = rows[0]["id"] if rows else ok(c.post("/products/adjustment-reasons", json={"name": "تسوية اختبار"}), 201)["id"]
    ok(c.post(f"/products/{p['id']}/adjust-stock", json={"reason_id": reason_id, "change": 20, "warehouse_id": w1["id"]}))
    ret = ok(c.post("/purchase-returns", json={
        "warehouse_id": w1["id"], "supplier_id": None,
        "items": [{"product_id": p["id"], "quantity": 4, "unit_price": "5"}],
        "refund_amount": "0", "method": "credit",
    }), 201)
    assert stock_of(c, p["id"], w1["id"]) == 16

    assert c.delete(f"/purchase-returns/{ret['id']}").status_code == 204
    assert stock_of(c, p["id"], w1["id"]) == 20


def test_return_pdf(api):
    """فاتورة المرتجع PDF: عربية ببنود المرتجع والإجماليات — تُطبع وتُنزَّل."""
    c = api
    w1, _ = make_warehouses(c)
    sup = ok(c.post("/suppliers", json={"name": "مورد طباعة"}), 201)
    p = ok(c.post("/products", json={"sku": "PP1", "name": "صنف طباعة", "sale_price": "10", "cost_price": "5", "quantity": 0}), 201)
    po = make_received_po(c, sup["id"], w1["id"], p["id"], qty=10, cost="5")
    ret = make_return(c, po, qty=2)
    r = c.get(f"/purchase-returns/{ret['id']}/pdf")
    assert r.status_code == 200, r.text
    assert r.content[:4] == b"%PDF"
    assert "purchase-return-PR-" in r.headers.get("Content-Disposition", "")


def test_list_search(api):
    """محرك البحث في الأوامر والمرتجعات: اسم الطرف · رقم المستند."""
    c = api
    w1, _ = make_warehouses(c)
    sup = ok(c.post("/suppliers", json={"name": "مورد البحث المميز"}), 201)
    p = ok(c.post("/products", json={"sku": "SE1", "name": "صنف بحث", "sale_price": "10", "cost_price": "5", "quantity": 0}), 201)
    po = make_received_po(c, sup["id"], w1["id"], p["id"], qty=10, cost="5")
    make_return(c, po, qty=2)

    # بحث أوامر الشراء: باسم المورد · برقم الأمر · بلا نتائج
    rows = ok(c.get("/purchase-orders?search=البحث المميز"))
    assert [r["id"] for r in rows if r["id"] == po["id"]]
    rows = ok(c.get(f"/purchase-orders?search={po['id']}"))
    assert [r["id"] for r in rows if r["id"] == po["id"]]
    assert ok(c.get("/purchase-orders?search=غير موجود")) == []

    # بحث المرتجعات (شراء): باسم المورد · برقم المرتجع · بلا نتائج
    rows = ok(c.get("/purchase-returns?search=البحث المميز"))
    assert len(rows) == 1
    assert ok(c.get("/purchase-returns?search=zzz")) == []
