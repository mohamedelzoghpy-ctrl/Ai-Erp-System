"""اختبارات المرحلة 1 — نضج PP (تدقيق 2026-11-18 — خارطة SAP):

MRP زمني: إزاحة زمن التسليم، دلاء أسبوعية، أرضية الكمية، توريث التواريخ عبر مستويات BOM ·
مرتجع تامة الصنع (إعادة شغل): WIP يرتفع والمخزون ينخفض والأمر يعود للتنفيذ ·
أولوية أوامر الإنتاج: عمود + فرز القائمة.
"""

import pytest
from decimal import Decimal
from datetime import date, timedelta
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models
from app.database import Base, get_db
from app.main import app
from tests.test_fixes_2026_11_18 import _account, _company_id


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


def _product(c, sku: str, cost: str, qty: int, warehouse_id: int, **extra):
    return c.post("/products", json={
        "sku": sku, "name": f"Item {sku}", "sale_price": "20", "cost_price": cost,
        "quantity": qty, "warehouse_id": warehouse_id, **extra,
    }).json()


def _bom(c, product_id: int, items: list):
    return c.post("/boms", json={"product_id": product_id, "version": "v1", "items": items, "operations": []}).json()


# ---------------------------------------------------------------- MRP الزمني
def test_mrp_time_phased_offsets_and_floors(api):
    """أمر بيع مؤكد بتاريخ حاجة بعد 20 يومًا لمنتج lead=5 وBOM بخامة lead=2:
    صف المنتج order_by = need − 5، وصف الخامة order_by = order_by الأب − 2،
    والأرضية min_order_qty ترفع الصافي، والدلاء أسبوعية."""
    c, factory = api
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    raw = _product(c, "TP-RAW", "3", 0, w["id"], lead_time_days=2, min_order_qty="10")
    finished = _product(c, "TP-FIN", "0", 3, w["id"], lead_time_days=5, min_order_qty="4")
    _bom(c, finished["id"], [{"component_id": raw["id"], "qty_per_output": 1}])

    customer = c.post("/customers", json={"name": "عميل زمني"}).json()
    need_by = date.today() + timedelta(days=20)
    so = c.post("/sales-orders", json={
        "customer_id": customer["id"], "warehouse_id": w["id"], "required_date": need_by.isoformat(),
        "items": [{"product_id": finished["id"], "quantity": 3}],
    })
    assert so.status_code == 201, so.text
    assert c.post(f"/sales-orders/{so.json()['id']}/confirm", json={}).status_code == 200

    report = c.get("/mrp/time-phased").json()
    assert report["summary"]["direct_shortages"] >= 1
    rows = {(r["sku"], r["level"]): r for r in report["rows"]}
    fin = rows.get(("TP-FIN", 0))
    raw_row = rows.get(("TP-RAW", 1))
    assert fin is not None and raw_row is not None
    # المنتج: need_by = تاريخ الحاجة، order_by = need − 5، أرضية 4 على صافي 3
    assert fin["need_by"] == need_by.isoformat()
    assert fin["order_by"] == (need_by - timedelta(days=5)).isoformat()
    assert Decimal(str(fin["net"])) == Decimal("3")
    assert Decimal(str(fin["suggested_qty"])) == Decimal("4"), "أرضية min_order_qty لم تُطبق"
    # الخامة: عند بدء تشغيل الأب، إزاحة lead 2، وأرضية 10
    assert raw_row["need_by"] == fin["order_by"]
    assert raw_row["order_by"] == (date.fromisoformat(raw_row["need_by"]) - timedelta(days=2)).isoformat()
    assert Decimal(str(raw_row["suggested_qty"])) == Decimal("10")
    # الدلاء أسبوعية تبدأ الاثنين
    for r in report["rows"]:
        ws = date.fromisoformat(r["week_start"])
        assert ws.weekday() == 0


# ---------------------------------------------------------------- مرتجع تامة الصنع
def test_fg_return_rework_cycle(api):
    """إنتاج 5 → مرتجع 2 (WIP يرتفع والمخزون ينخفض والأمر يعود قيد التنفيذ)
    → إعادة إنتاج 2 → اكتمال وWIP يقفل صفرًا."""
    c, factory = api
    company_id = _company_id(factory)
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    raw = _product(c, "FG-RAW", "4", 20, w["id"])
    finished = _product(c, "FG-1", "0", 0, w["id"])
    _bom(c, finished["id"], [{"component_id": raw["id"], "qty_per_output": 1}])
    mo = _create_mo(c, finished["id"], None, 5, w["id"], w["id"])
    assert c.post(f"/production-orders/{mo['id']}/issue", json={}).status_code == 200
    assert c.post(f"/production-orders/{mo['id']}/produce", json={"qty": 5}).status_code == 200

    wip_before = _account(factory, company_id, "1130").balance
    inv_before = _account(factory, company_id, "1101").balance
    r = c.post(f"/production-orders/{mo['id']}/fg-return", json={"qty": 2, "reason": "عيوبة جودة"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert Decimal(str(out["qty_produced"])) == Decimal("3"), "الكمية المنتجة لم تنقص"
    assert out["status"] == "in_progress", "الأمر المكتمل يعود للتنفيذ لإعادة الشغل"
    # المحاسبة: Dr WIP 8 / Cr المخزون 8 (2 × متوسط التكلفة)
    db = factory()
    try:
        je = db.query(models.JournalEntry).filter(
            models.JournalEntry.company_id == company_id,
            models.JournalEntry.description.like(f"Production Order {mo['code']}: مرتجع تامة الصنع%"),
        ).first()
        assert je is not None
        items = {i.account_id: (i.debit, i.credit) for i in je.items}
        wip_acc = _account(factory, company_id, "1130")
        inv_acc = _account(factory, company_id, "1101")
        assert items[wip_acc.id][0] == Decimal("8.00")
        assert items[inv_acc.id][1] == Decimal("8.00")
    finally:
        db.close()
    assert _account(factory, company_id, "1130").balance == wip_before + Decimal("8")
    assert _account(factory, company_id, "1101").balance == inv_before - Decimal("8")

    # إعادة الإنتاج 2 → اكتمال مجددًا
    r2 = c.post(f"/production-orders/{mo['id']}/produce", json={"qty": 2})
    assert r2.status_code == 200, r2.text
    assert r2.json()["status"] == "completed"


def test_fg_return_rejects_over_return(api):
    c, _factory = api
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    raw = _product(c, "FG-RAW2", "4", 20, w["id"])
    finished = _product(c, "FG-2", "0", 0, w["id"])
    _bom(c, finished["id"], [{"component_id": raw["id"], "qty_per_output": 1}])
    mo = _create_mo(c, finished["id"], None, 3, w["id"], w["id"])
    assert c.post(f"/production-orders/{mo['id']}/issue", json={}).status_code == 200
    assert c.post(f"/production-orders/{mo['id']}/produce", json={"qty": 2}).status_code == 200
    r = c.post(f"/production-orders/{mo['id']}/fg-return", json={"qty": 1})
    assert r.status_code == 200, r.text
    r2 = c.post(f"/production-orders/{mo['id']}/fg-return", json={"qty": 1})
    assert r2.status_code == 200, r2.text
    # المنتج المُنتَج صفر الآن — مرتجع أكبر من المنتج يُرفض 422 (حارس qty > produced)
    r3 = c.post(f"/production-orders/{mo['id']}/fg-return", json={"qty": 1})
    assert r3.status_code == 422, r3.text


def _create_mo(c, product_id: int, bom_id, qty: int, raw_wh: int, out_wh: int):
    payload = {
        "product_id": product_id, "bom_id": bom_id, "qty_planned": qty,
        "raw_warehouse_id": raw_wh, "output_warehouse_id": out_wh,
    }
    return c.post("/production-orders", json=payload).json()


# ---------------------------------------------------------------- أولوية الأوامر
def test_production_priority_sort(api):
    c, _factory = api
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    raw = _product(c, "PRI-RAW", "1", 50, w["id"])
    finished = _product(c, "PRI-1", "0", 0, w["id"])
    _bom(c, finished["id"], [{"component_id": raw["id"], "qty_per_output": 1}])
    low = c.post("/production-orders", json={
        "product_id": finished["id"], "qty_planned": 5,
        "raw_warehouse_id": w["id"], "output_warehouse_id": w["id"], "priority": 9,
    }).json()
    high = c.post("/production-orders", json={
        "product_id": finished["id"], "qty_planned": 5,
        "raw_warehouse_id": w["id"], "output_warehouse_id": w["id"], "priority": 1,
    }).json()
    rows = c.get("/production-orders", params={"sort": "priority", "status": "draft"}).json()
    ids = [r["id"] for r in rows]
    assert ids.index(high["id"]) < ids.index(low["id"]), "الأولوية الأعلى لم تُقدَّم"
    assert rows[ids.index(high["id"])]["priority"] == 1


def test_mrp_two_orders_share_component(api):
    c, _ = api
    warehouse = c.post("/warehouses", json={"name": "Shared", "code": "MRP"}).json()["id"]
    raw = _product(c, "SHARED-RAW", "3", 0, warehouse)
    sub = _product(c, "COMMON-SUB", "0", 0, warehouse, min_order_qty="4")
    _bom(c, sub["id"], [{"component_id": raw["id"], "qty_per_output": 2}])
    customer = c.post("/customers", json={"name": "Planning"}).json()
    need_by = (date.today() + timedelta(days=20)).isoformat()
    for qty in (2, 3):
        item = _product(c, f"FIN-{qty}", "0", qty, warehouse)
        _bom(c, item["id"], [{"component_id": sub["id"], "qty_per_output": 1}])
        order = c.post("/sales-orders", json={
            "customer_id": customer["id"], "warehouse_id": warehouse, "required_date": need_by,
            "items": [{"product_id": item["id"], "quantity": qty}],
        }).json()
        assert c.post(f"/sales-orders/{order['id']}/confirm", json={}).status_code == 200
    for path in ("/mrp/time-phased", "/mrp?demand=confirmed"):
        rows = {row["sku"]: row for row in c.get(path).json()["rows"]}
        assert rows["COMMON-SUB"]["net"] == 5
        assert rows["SHARED-RAW"]["net"] == 10
        assert rows["SHARED-RAW"]["action"] == "purchase"
