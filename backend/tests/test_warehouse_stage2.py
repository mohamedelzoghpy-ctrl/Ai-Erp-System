"""مخازن م2: استلام جزئي لأوامر الشراء + بوابة فحص جودة الاستلام (PO_QC_GATE)
+ التحويلات بمرحلة النقل (مخزن عابر + حساب «مخزون تحت النقل» 1103)."""

from decimal import Decimal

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


def make_warehouses(c):
    w1 = ok(c.post("/warehouses", json={"name": "Main", "code": "W1"}), 201)
    w2 = ok(c.post("/warehouses", json={"name": "Shop", "code": "W2"}), 201)
    return w1, w2


def make_product(c, sku, qty, wid, **extra):
    return ok(c.post("/products", json={"sku": sku, "name": f"Item {sku}", "sale_price": "10", "cost_price": "5", "quantity": qty, "warehouse_id": wid, **extra}), 201)


def give_section(c, user_id: int, codes):
    sec = ok(c.post("/access-sections", json={"code": f"t{user_id}", "name": "قسم اختبار"}), 201)
    ok(c.put(f"/access-sections/{sec['id']}/permissions", json={"permission_codes": codes}))
    ok(c.put(f"/auth/users/{user_id}/section", json={"section_id": sec["id"]}))
    return sec


def by_wh(c, pid):
    return {r["warehouse_id"]: r["quantity"] for r in ok(c.get(f"/products/{pid}/stock"))}


def total_qty(c, p):
    return Decimal(str(ok(c.get(f"/products/{p['id']}"))["quantity"]))


def transit_wh(c) -> int:
    rows = [w for w in ok(c.get("/warehouses")) if w.get("is_transit")]
    assert len(rows) == 1
    return rows[0]["id"]


def reconcile(c):
    return ok(c.get("/reports/financial/inventory-reconcile"))


def assert_books_match(c):
    """القاعدة الذهبية: تقييم المخزون المحسوب = 1101 + 1130 + 1103 دائمًا."""
    r = reconcile(c)
    assert Decimal(r["difference"]) == 0, r


def draft_po(c, supplier_id, warehouse_id, product_id, qty, cost="5"):
    return ok(c.post("/purchase-orders", json={
        "supplier_id": supplier_id, "warehouse_id": warehouse_id, "auto_receive": False,
        "items": [{"product_id": product_id, "quantity": qty, "unit_cost": cost}],
    }), 201)


# ================================================== 1) استلام جزئي لأمر الشراء

def test_po_draft_then_partial_then_full_receive(api):
    c = api
    w1, _ = make_warehouses(c)
    p = make_product(c, "PO-P1", 0, w1["id"])
    sup = ok(c.post("/suppliers", json={"name": "Supplier A"}), 201)

    po = draft_po(c, sup["id"], w1["id"], p["id"], 10)
    assert po["status"] == "draft"
    assert by_wh(c, p["id"]) == {} and total_qty(c, p) == 0
    assert po["items"][0]["received_quantity"] == 0

    # استلام جزء
    po = ok(c.post(f"/purchase-orders/{po['id']}/receive-partial", json={"items": [{"product_id": p["id"], "quantity": 4}]}))
    assert po["status"] == "partial"
    assert po["items"][0]["received_quantity"] == 4
    assert by_wh(c, p["id"]) == {w1["id"]: 4} and total_qty(c, p) == 4
    assert_books_match(c)  # قيد الاستلام الجزئي (20) مطابق للتقييم المحسوب

    # استلام الباقي
    po = ok(c.post(f"/purchase-orders/{po['id']}/receive-partial", json={"items": [{"product_id": p["id"], "quantity": 6}]}))
    assert po["status"] == "received"
    assert by_wh(c, p["id"]) == {w1["id"]: 10} and total_qty(c, p) == 10
    assert_books_match(c)  # مجموع القيود (50) = التقييم الكامل

    # لوط واحد متراكم لكل الاستلامات
    lots = ok(c.get(f"/lots?product_id={p['id']}"))
    assert len(lots) == 1 and Decimal(str(lots[0]["qty_received"])) == 10


def test_po_partial_over_receipt_needs_permission(api):
    c = api
    w1, _ = make_warehouses(c)
    p = make_product(c, "PO-P2", 0, w1["id"])
    sup = ok(c.post("/suppliers", json={"name": "Supplier B"}), 201)
    po = draft_po(c, sup["id"], w1["id"], p["id"], 10)

    # مدير النظام (*) يتجاوز — لكن بلا تجاوز فعلي يرفع 409 للموظف فقط؛ نبدأ بالمسار المحظور
    ok(c.post(f"/purchase-orders/{po['id']}/receive-partial", json={"items": [{"product_id": p["id"], "quantity": 5}]}))

    ok(c.post("/company/employees", json={"username": "buyer", "password": "buyer-password-123", "role": "staff", "warehouse_ids": [w1["id"]]}), 201)
    buyer = [u for u in ok(c.get("/auth/users")) if u["username"] == "buyer"][0]
    give_section(c, buyer["id"], ["purchasing.order.create", "purchasing.order.view", "purchasing.order.receive", "purchasing.order.post"])
    tok = ok(c.post("/auth/login", data={"username": "buyer", "password": "buyer-password-123"}))["access_token"]
    staff = TestClient(app, headers={"Authorization": f"Bearer {tok}"})

    r = staff.post(f"/purchase-orders/{po['id']}/receive-partial", json={"items": [{"product_id": p["id"], "quantity": 6}]})
    assert r.status_code == 409 and "استلام أكثر من المطلوب" in r.text, r.text

    # الترقية بالصلاحية تفتح التجاوز
    sec = ok(c.post("/access-sections", json={"code": "bover", "name": "قسم تجاوز"}), 201)
    ok(c.put(f"/access-sections/{sec['id']}/permissions", json={"permission_codes": ["purchasing.order.receive", "purchasing.order.over_receive"]}))
    ok(c.put(f"/auth/users/{buyer['id']}/section", json={"section_ids": [s["id"] for s in ok(c.get('/access-sections')) if s["code"] in ("t" + str(buyer["id"]), "bover")]}))
    tok = ok(c.post("/auth/login", data={"username": "buyer", "password": "buyer-password-123"}))["access_token"]
    staff = TestClient(app, headers={"Authorization": f"Bearer {tok}"})
    po2 = ok(staff.post(f"/purchase-orders/{po['id']}/receive-partial", json={"items": [{"product_id": p["id"], "quantity": 6}]}))
    assert po2["status"] == "received"
    assert by_wh(c, p["id"]) == {w1["id"]: 11}  # 5 + 6 (تجاوز وحدة)
    assert_books_match(c)


def test_po_partial_rejects_wrong_states_and_foreign_product(api):
    c = api
    w1, _ = make_warehouses(c)
    p = make_product(c, "PO-P3", 0, w1["id"])
    other = make_product(c, "PO-P4", 0, w1["id"])
    sup = ok(c.post("/suppliers", json={"name": "Supplier C"}), 201)
    po = draft_po(c, sup["id"], w1["id"], p["id"], 10)

    ok(c.post(f"/purchase-orders/{po['id']}/receive-partial", json={"items": [{"product_id": other["id"], "quantity": 1}]}), 422)
    ok(c.post(f"/purchase-orders/{po['id']}/cancel"))
    r = c.post(f"/purchase-orders/{po['id']}/receive-partial", json={"items": [{"product_id": p["id"], "quantity": 1}]})
    assert r.status_code == 409, r.text


def test_legacy_full_receive_backfills_received_quantity(api):
    c = api
    w1, _ = make_warehouses(c)
    p = make_product(c, "PO-P5", 0, w1["id"])
    sup = ok(c.post("/suppliers", json={"name": "Supplier D"}), 201)
    po = draft_po(c, sup["id"], w1["id"], p["id"], 7, cost="5")
    po = ok(c.post(f"/purchase-orders/{po['id']}/receive"))
    assert po["status"] == "received"
    assert Decimal(str(po["items"][0]["received_quantity"])) == 7
    assert by_wh(c, p["id"]) == {w1["id"]: 7}
    assert_books_match(c)


def test_po_cash_with_draft_rejected(api):
    c = api
    w1, _ = make_warehouses(c)
    p = make_product(c, "PO-P6", 0, w1["id"])
    sup = ok(c.post("/suppliers", json={"name": "Supplier E"}), 201)
    branch = ok(c.get("/company/branches"))[0]
    safe = ok(c.post("/safes", json={"name": "خزينة الاختبار", "code": "S1", "branch_id": branch["id"]}), 201)
    r = c.post("/purchase-orders", json={
        "supplier_id": sup["id"], "warehouse_id": w1["id"], "auto_receive": False,
        "payment_mode": "cash", "safe_id": safe["id"],
        "items": [{"product_id": p["id"], "quantity": 5, "unit_cost": "5"}],
    })
    assert r.status_code == 422, r.text


# ================================================== 2) بوابة فحص جودة الاستلام

def _qc_setup(c, monkeypatch, sku="QC-A"):
    monkeypatch.setenv("PO_QC_GATE", "1")
    w1, _ = make_warehouses(c)
    p = make_product(c, sku, 0, w1["id"], qc_required=True)
    sup = ok(c.post("/suppliers", json={"name": f"Supplier {sku}"}), 201)
    return w1, p, sup


def test_qc_gate_blocks_sale_until_lot_released(api, monkeypatch):
    c = api
    w1, p, sup = _qc_setup(c, monkeypatch)
    po = ok(c.post("/purchase-orders", json={  # استلام فوري عادي
        "supplier_id": sup["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 10, "unit_cost": "5"}],
    }), 201)
    assert po["status"] == "received"
    lots = ok(c.get(f"/lots?product_id={p['id']}"))
    assert len(lots) == 1 and lots[0]["qc_status"] == "pending"

    # البيع/الـPOS محجوب — الكمية يغطيها لوط معلق
    cust = ok(c.post("/customers", json={"name": "Walk-in"}), 201)
    r = c.post("/pos/checkout", json={
        "customer_id": cust["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 2, "unit_price": "10"}], "amount_paid": "20", "method": "cash",
    })
    assert r.status_code == 409 and "فحص جودة الاستلام" in r.text, r.text

    # اعتماد الفحص يفتح البيع
    ok(c.post(f"/qc/lots/{lots[0]['id']}/release?action=passed"))
    ok(c.post("/pos/checkout", json={
        "customer_id": cust["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 2, "unit_price": "10"}], "amount_paid": "20", "method": "cash",
    }), 201)
    assert by_wh(c, p["id"]) == {w1["id"]: 8}
    assert_books_match(c)


def test_qc_gate_reject_zeroes_stock_to_scrap(api, monkeypatch):
    c = api
    w1, p, sup = _qc_setup(c, monkeypatch, sku="QC-B")
    ok(c.post("/purchase-orders", json={
        "supplier_id": sup["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 6, "unit_cost": "5"}],
    }), 201)
    lot = ok(c.get(f"/lots?product_id={p['id']}"))[0]
    ok(c.post(f"/qc/lots/{lot['id']}/release?action=rejected&notes=تالف"))
    assert total_qty(c, p) == 0
    lot = ok(c.get(f"/lots?product_id={p['id']}"))[0]
    assert lot["qc_status"] == "rejected" and Decimal(str(lot["qty_remaining"])) == 0
    assert_books_match(c)  # قيمة اللوط رحلت إلى حساب الهالك — الدفاتر = التقييم (صفر)

    # رفض بلا سبب مرفوض + حكم مكرر مرفوض
    ok(c.post("/purchase-orders", json={
        "supplier_id": sup["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 3, "unit_cost": "5"}],
    }), 201)
    lots = ok(c.get(f"/lots?product_id={p['id']}"))
    lot2 = max(lots, key=lambda l: l["id"])  # لوط الاستلام الجديد
    assert lot2["qc_status"] == "pending"
    r = c.post(f"/qc/lots/{lot2['id']}/release?action=rejected")
    assert r.status_code == 422, r.text
    ok(c.post(f"/qc/lots/{lot2['id']}/release?action=passed"))
    r = c.post(f"/qc/lots/{lot2['id']}/release?action=passed")
    assert r.status_code == 409, r.text


def test_qc_gate_off_receipts_pass_even_for_sensitive_products(api, monkeypatch):
    c = api
    monkeypatch.delenv("PO_QC_GATE", raising=False)
    w1, _ = make_warehouses(c)
    p = make_product(c, "QC-C", 0, w1["id"], qc_required=True)
    sup = ok(c.post("/suppliers", json={"name": "Supplier QC-C"}), 201)
    ok(c.post("/purchase-orders", json={
        "supplier_id": sup["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 4, "unit_cost": "5"}],
    }), 201)
    lots = ok(c.get(f"/lots?product_id={p['id']}"))
    assert lots[0]["qc_status"] == "passed"
    cust = ok(c.post("/customers", json={"name": "Walk-in"}), 201)
    ok(c.post("/pos/checkout", json={
        "customer_id": cust["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 1, "unit_price": "10"}], "amount_paid": "10", "method": "cash",
    }), 201)  # بلا بوابة — يبيع بحرية


# ================================================== 3) التحويلات بمرحلة النقل

def seed_stock(c, sku, warehouse_id, qty, cost="5"):
    """Opening stock with a journal entry; transfer tests use untracked inventory."""
    p = make_product(c, sku, qty, warehouse_id, cost_price=cost)
    assert_books_match(c)
    return p


def test_transfer_in_transit_partial_receive_completes(api):
    c = api
    w1, w2 = make_warehouses(c)
    p = seed_stock(c, "TR-A", w1["id"], 10)
    t = ok(c.post("/stock-transfers", json={"from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"],
                                            "items": [{"product_id": p["id"], "quantity": 6}]}), 201)
    # pending: لا حركة بعد
    assert t["status"] == "pending"
    assert by_wh(c, p["id"]) == {w1["id"]: 10}

    t = ok(c.post(f"/stock-transfers/{t['id']}/approve"))
    assert t["status"] == "in_transit"
    tr = transit_wh(c)
    assert by_wh(c, p["id"]) == {w1["id"]: 4, tr: 6}
    assert Decimal(str(t["booked_value"])) == 30  # 6 × 5
    assert_books_match(c)  # 1101(20) + 1103(30) = 50 المحسوبة

    # استلام جزئي: نصفي الكمية
    t = ok(c.post(f"/stock-transfers/{t['id']}/receive", json={"items": [{"product_id": p["id"], "quantity": 2}]}))
    assert t["status"] == "in_transit"
    assert by_wh(c, p["id"]) == {w1["id"]: 4, tr: 4, w2["id"]: 2}
    assert Decimal(str(t["items"][0]["received_quantity"])) == 2
    assert_books_match(c)

    # الاستلام الكامل (بلا payload = كل المتبقي)
    t = ok(c.post(f"/stock-transfers/{t['id']}/receive"))
    assert t["status"] == "completed"
    assert by_wh(c, p["id"]) == {w1["id"]: 4, w2["id"]: 6} and transit_wh(c)
    assert_books_match(c)  # 1103 صفّر


def test_transfers_reject_unsupported_tracking_and_sale_valuation(api):
    c = api
    w1, w2 = make_warehouses(c)
    serial_product = make_product(c, "TR-SERIAL", 4, w1["id"], serial_tracking=True)
    response = c.post("/stock-transfers", json={
        "from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"],
        "items": [{"product_id": serial_product["id"], "quantity": 1}],
    })
    assert response.status_code == 409, response.text

    regular = make_product(c, "TR-VALUE", 4, w1["id"])
    response = c.post("/stock-transfers", json={
        "from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"], "valuation": "sale",
        "items": [{"product_id": regular["id"], "quantity": 1}],
    })
    assert response.status_code == 422, response.text


def test_pending_transfer_reserves_source_and_partial_rejection_returns_stock(api):
    c = api
    w1, w2 = make_warehouses(c)
    p = seed_stock(c, "TR-REJECT", w1["id"], 10)
    transfer = ok(c.post("/stock-transfers", json={
        "from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"],
        "items": [{"product_id": p["id"], "quantity": 6}],
    }), 201)

    # الحجز لا يغير الرصيد الفعلي، لكنه يمنع الصرف من الكمية المحجوزة.
    assert by_wh(c, p["id"]) == {w1["id"]: 10}
    product = next(x for x in ok(c.get(f"/products?stock_warehouse_id={w1['id']}")) if x["id"] == p["id"])
    assert product["warehouse_quantity"] == 10
    assert product["warehouse_available_to_issue"] == 4
    card = ok(c.get(f"/products/{p['id']}"))
    assert card["reserved"] == 6 and card["available_to_promise"] == 4
    reason = ok(c.post("/products/adjustment-reasons", json={"name": "صرف اختبار حجز التحويل"}), 201)
    denied = c.post(f"/products/{p['id']}/adjust-stock", json={
        "change": -5, "reason_id": reason["id"], "warehouse_id": w1["id"],
    })
    assert denied.status_code == 409, denied.text
    assert by_wh(c, p["id"]) == {w1["id"]: 10}

    transfer = ok(c.post(f"/stock-transfers/{transfer['id']}/approve"))
    transit = transit_wh(c)
    transfer = ok(c.post(f"/stock-transfers/{transfer['id']}/receive", json={
        "items": [{"product_id": p["id"], "quantity": 3, "rejected_quantity": 2}],
    }))
    assert transfer["status"] == "in_transit"
    assert transfer["items"][0]["received_quantity"] == 3
    assert transfer["items"][0]["rejected_quantity"] == 2
    assert by_wh(c, p["id"]) == {w1["id"]: 6, transit: 1, w2["id"]: 3}
    assert_books_match(c)

    # المتبقي غير المحسوم فقط يُستلم لاحقًا؛ الإكمال يرفع الكمية للوجهة.
    transfer = ok(c.post(f"/stock-transfers/{transfer['id']}/receive"))
    assert transfer["status"] == "completed"
    assert by_wh(c, p["id"]) == {w1["id"]: 6, w2["id"]: 4}
    assert_books_match(c)

    # رفض تحويل كامل يعيده تلقائيًا إلى المصدر دون زيادة الوجهة.
    rejected_transfer = ok(c.post("/stock-transfers", json={
        "from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"],
        "items": [{"product_id": p["id"], "quantity": 2}],
    }), 201)
    rejected_transfer = ok(c.post(f"/stock-transfers/{rejected_transfer['id']}/approve"))
    rejected_transfer = ok(c.post(f"/stock-transfers/{rejected_transfer['id']}/receive", json={
        "items": [{"product_id": p["id"], "quantity": 0, "rejected_quantity": 2}],
    }))
    assert rejected_transfer["status"] == "completed"
    assert by_wh(c, p["id"]) == {w1["id"]: 6, w2["id"]: 4}
    assert_books_match(c)

    # تعديل تحويل مكتمل ذي رفض جزئي يعكس المقبول فقط؛ لا يكرر الكمية المرتجعة.
    edited = ok(c.put(f"/stock-transfers/{transfer['id']}/edit", json={
        "from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"],
        "items": [{"product_id": p["id"], "quantity": 2}], "notes": "تعديل بعد رفض جزئي",
    }))
    assert edited["status"] == "completed"
    assert edited["items"][0]["quantity"] == 4
    assert edited["items"][0]["received_quantity"] == 2
    assert edited["items"][0]["rejected_quantity"] == 2
    assert by_wh(c, p["id"]) == {w1["id"]: 8, w2["id"]: 2}
    assert_books_match(c)


def test_transfer_cancel_returns_remaining_to_source(api):
    c = api
    w1, w2 = make_warehouses(c)
    p = seed_stock(c, "TR-B", w1["id"], 10)
    t = ok(c.post("/stock-transfers", json={"from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"],
                                            "items": [{"product_id": p["id"], "quantity": 6}]}), 201)
    ok(c.post(f"/stock-transfers/{t['id']}/approve"))
    ok(c.post(f"/stock-transfers/{t['id']}/receive", json={"items": [{"product_id": p["id"], "quantity": 2}]}))
    t = ok(c.post(f"/stock-transfers/{t['id']}/cancel"))
    assert t["status"] == "cancelled"
    transit_wh(c)
    assert by_wh(c, p["id"]) == {w1["id"]: 8, w2["id"]: 2} and total_qty(c, p) == 10
    assert_books_match(c)


def test_transfer_edit_changes_source_and_is_atomic_on_shortage(api):
    c = api
    w1, w2 = make_warehouses(c)
    w3 = ok(c.post("/warehouses", json={"name": "Reserve", "code": "W3"}), 201)
    p = seed_stock(c, "TR-EDIT-SOURCE", w1["id"], 10)
    # خزّن كمية مستقلة في المصدر البديل.
    reason = ok(c.post("/products/adjustment-reasons", json={"name": "تهيئة اختبار مصدر"}), 201)
    ok(c.post(f"/products/{p['id']}/adjust-stock", json={
        "change": 7, "reason_id": reason["id"], "warehouse_id": w3["id"], "note": "تهيئة اختبار",
    }))
    transfer = ok(c.post("/stock-transfers", json={
        "from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"],
        "items": [{"product_id": p["id"], "quantity": 4}],
    }), 201)
    transfer = ok(c.post(f"/stock-transfers/{transfer['id']}/approve"))
    transit = transit_wh(c)
    assert by_wh(c, p["id"]) == {w1["id"]: 6, w3["id"]: 7, transit: 4}

    # غيّر المصدر والكمية: يعاد القديم للمصدر القديم، ويُحجز الجديد من المصدر البديل.
    transfer = ok(c.put(f"/stock-transfers/{transfer['id']}/edit", json={
        "from_warehouse_id": w3["id"], "to_warehouse_id": w2["id"],
        "items": [{"product_id": p["id"], "quantity": 3}], "notes": "مصدر بديل",
    }))
    assert transfer["status"] == "in_transit" and transfer["notes"] == "مصدر بديل"
    assert by_wh(c, p["id"]) == {w1["id"]: 10, w3["id"]: 4, transit: 3}
    assert_books_match(c)

    # نقص المصدر البديل يرفض التعديل ذريًا: لا يتغير السند أو أي مخزون.
    response = c.put(f"/stock-transfers/{transfer['id']}/edit", json={
        "from_warehouse_id": w3["id"], "to_warehouse_id": w2["id"],
        "items": [{"product_id": p["id"], "quantity": 8}], "notes": "يجب ألا يُحفظ",
    })
    assert response.status_code == 409, response.text
    current = ok(c.get(f"/stock-transfers/{transfer['id']}"))
    assert current["notes"] == "مصدر بديل" and current["items"][0]["quantity"] == 3
    assert by_wh(c, p["id"]) == {w1["id"]: 10, w3["id"]: 4, transit: 3}
    assert_books_match(c)


def test_completed_transfer_can_be_edited_and_deleted_atomically(api):
    c = api
    w1, w2 = make_warehouses(c)
    p = seed_stock(c, "TR-EDIT-DONE", w1["id"], 10)
    transfer = ok(c.post("/stock-transfers", json={
        "from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"],
        "items": [{"product_id": p["id"], "quantity": 4}],
    }), 201)
    transfer = ok(c.post(f"/stock-transfers/{transfer['id']}/approve"))
    transfer = ok(c.post(f"/stock-transfers/{transfer['id']}/receive"))
    assert transfer["status"] == "completed"
    assert by_wh(c, p["id"]) == {w1["id"]: 6, w2["id"]: 4}

    transfer = ok(c.put(f"/stock-transfers/{transfer['id']}/edit", json={
        "from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"],
        "items": [{"product_id": p["id"], "quantity": 3}], "notes": "تعديل مكتمل",
    }))
    assert transfer["status"] == "completed" and transfer["notes"] == "تعديل مكتمل"
    assert transfer["items"][0]["quantity"] == 3
    assert transfer["items"][0]["received_quantity"] == 3
    assert by_wh(c, p["id"]) == {w1["id"]: 7, w2["id"]: 3}
    assert_books_match(c)

    ok(c.delete(f"/stock-transfers/{transfer['id']}"), 204)
    assert by_wh(c, p["id"]) == {w1["id"]: 10}
    assert_books_match(c)


def test_completed_transfer_edit_rejected_when_destination_stock_was_consumed(api):
    c = api
    w1, w2 = make_warehouses(c)
    p = seed_stock(c, "TR-EDIT-DONE-SHORT", w1["id"], 10)
    transfer = ok(c.post("/stock-transfers", json={
        "from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"],
        "items": [{"product_id": p["id"], "quantity": 4}],
    }), 201)
    transfer = ok(c.post(f"/stock-transfers/{transfer['id']}/approve"))
    transfer = ok(c.post(f"/stock-transfers/{transfer['id']}/receive"))
    reason = ok(c.post("/products/adjustment-reasons", json={"name": "صرف بعد التحويل"}), 201)
    ok(c.post(f"/products/{p['id']}/adjust-stock", json={
        "change": -1, "reason_id": reason["id"], "warehouse_id": w2["id"], "note": "صرف لاحق للاختبار",
    }))

    response = c.put(f"/stock-transfers/{transfer['id']}/edit", json={
        "from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"],
        "items": [{"product_id": p["id"], "quantity": 3}],
    })
    assert response.status_code == 409, response.text
    current = ok(c.get(f"/stock-transfers/{transfer['id']}"))
    assert current["status"] == "completed" and current["items"][0]["quantity"] == 4
    assert by_wh(c, p["id"]) == {w1["id"]: 6, w2["id"]: 3}
    assert_books_match(c)


def test_transfer_receive_and_edit_guards(api):
    c = api
    w1, w2 = make_warehouses(c)
    p = seed_stock(c, "TR-C", w1["id"], 10)
    t = ok(c.post("/stock-transfers", json={"from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"],
                                            "items": [{"product_id": p["id"], "quantity": 5}]}), 201)
    # استلام قبل الاعتماد ممنوع
    r = c.post(f"/stock-transfers/{t['id']}/receive")
    assert r.status_code == 409, r.text
    ok(c.post(f"/stock-transfers/{t['id']}/approve"))

    # تجاوز المتبقي ممنوع + صنف أجنبي ممنوع
    r = c.post(f"/stock-transfers/{t['id']}/receive", json={"items": [{"product_id": p["id"], "quantity": 6}]})
    assert r.status_code == 409, r.text
    r = c.post(f"/stock-transfers/{t['id']}/receive", json={"items": [{"product_id": 999, "quantity": 1}]})
    assert r.status_code == 422, r.text

    # تعديل أثناء الطريق (قبل أي استلام) يعكس ويعيد الحجز
    t = ok(c.put(f"/stock-transfers/{t['id']}/edit", json={"from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"],
                                                           "items": [{"product_id": p["id"], "quantity": 8}]}))
    assert t["status"] == "in_transit" and Decimal(str(t["booked_value"])) == 40
    tr = transit_wh(c)
    assert by_wh(c, p["id"]) == {w1["id"]: 2, tr: 8}
    assert_books_match(c)

    # بعد استلام جزئي: التعديل والحذف ممنوعان، والإلغاء فقط للمتبقي
    ok(c.post(f"/stock-transfers/{t['id']}/receive", json={"items": [{"product_id": p["id"], "quantity": 1}]}))
    r = c.put(f"/stock-transfers/{t['id']}/edit", json={"from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"],
                                                        "items": [{"product_id": p["id"], "quantity": 3}]})
    assert r.status_code == 409, r.text
    r = c.delete(f"/stock-transfers/{t['id']}")
    assert r.status_code == 409, r.text
    t = ok(c.post(f"/stock-transfers/{t['id']}/cancel"))
    assert by_wh(c, p["id"]) == {w1["id"]: 9, w2["id"]: 1}
    assert_books_match(c)


def test_transit_warehouse_is_not_transferable_and_delete_in_transit(api):
    c = api
    w1, w2 = make_warehouses(c)
    p = seed_stock(c, "TR-D", w1["id"], 10)
    t = ok(c.post("/stock-transfers", json={"from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"],
                                            "items": [{"product_id": p["id"], "quantity": 4}]}), 201)
    ok(c.post(f"/stock-transfers/{t['id']}/approve"))
    tr = transit_wh(c)
    r = c.post("/stock-transfers", json={"from_warehouse_id": w1["id"], "to_warehouse_id": tr,
                                         "items": [{"product_id": p["id"], "quantity": 1}]})
    assert r.status_code == 422, r.text

    # حذف تحويل عابر (بلا استلام): عودة كل الكمية للمصدر
    ok(c.delete(f"/stock-transfers/{t['id']}"), 204)
    assert by_wh(c, p["id"]) == {w1["id"]: 10}
    assert_books_match(c)


def test_fractional_transfer_rejection_survives_edit(api):
    c = api
    src, dst = make_warehouses(c)
    p = seed_stock(c, "TR-FRAC", src["id"], 10)
    line = {"product_id": p["id"], "quantity": 1.125}
    data = {"from_warehouse_id": src["id"], "to_warehouse_id": dst["id"], "items": [line]}
    tr = ok(c.post("/stock-transfers", json=data), 201)
    url = f"/stock-transfers/{tr['id']}"
    ok(c.post(url + "/approve"))
    line.update(quantity=0.875, rejected_quantity=0.25)
    ok(c.post(url + "/receive", json={"items": [line]}))
    line.pop("rejected_quantity")
    for _ in range(2):
        result = ok(c.put(url + "/edit", json=data))
        item = result["items"][0]
        assert (item["quantity"], item["received_quantity"], item["rejected_quantity"]) == (1.125, 0.875, 0.25)
    assert_books_match(c)


def test_past_inventory_uses_stored_cost_and_quantity(api, monkeypatch):
    from datetime import date, timedelta
    from app import accounting
    from app.routers import reports_fin
    from io import BytesIO
    from openpyxl import load_workbook

    today = accounting.local_today()
    day = today - timedelta(days=2)
    w, _ = make_warehouses(api)
    monkeypatch.setattr(accounting, "local_today", lambda: day)
    p = make_product(api, "HIST", 3, w["id"])
    monkeypatch.setattr(accounting, "local_today", lambda: today)
    monkeypatch.setattr(reports_fin, "local_today", lambda: today)
    supplier = ok(api.post("/suppliers", json={"name": "New cost"}), 201)
    ok(api.post("/purchase-orders", json={
        "supplier_id": supplier["id"], "warehouse_id": w["id"],
        "items": [{"product_id": p["id"], "quantity": 3, "unit_cost": "9"}],
    }), 201)
    path = "/reports/financial/inventory-reconcile"
    assert ok(api.get(path, params={"as_of": str(day - timedelta(days=1))}))["lines"] == []
    past = ok(api.get(path, params={"as_of": str(day + timedelta(days=1))}))
    assert past["computed_value"] == 15 and past["lines"][0]["quantity"] == 3
    assert reconcile(api)["computed_value"] == 42
    assert api.get(path, params={"as_of": str(today + timedelta(days=1))}).status_code == 422
    sheet = load_workbook(BytesIO(api.get(path + "/xlsx", params={"as_of": str(day)}).content)).active
    assert sheet.cell(5, 3).value == 3 and sheet.cell(5, 5).value == 15


def test_tracked_transfer_partial_return_cancel_and_serial_identity(api):
    a, b = make_warehouses(api)
    p = make_product(api, "TRACKED", 0, a["id"], serial_tracking=True)
    pid = p["id"]
    supplier = ok(api.post("/suppliers", json={"name": "Tracking"}), 201)
    po = ok(api.post("/purchase-orders", json={
        "supplier_id": supplier["id"], "warehouse_id": a["id"],
        "items": [{"product_id": pid, "quantity": 4, "unit_cost": "5"}],
        "serials": {str(pid): ["S1", "S2", "S3", "S4"]},
    }), 201)
    def ship(n):
        doc = ok(api.post("/stock-transfers", json={"from_warehouse_id": a["id"],
                 "to_warehouse_id": b["id"], "items": [{"product_id": pid, "quantity": n}]}), 201)
        path = f"/stock-transfers/{doc['id']}"
        flow = ok(api.post(path + "/approve"))
        assert flow["traces"][0]["allocations"][0]["lot_code"] == f"PO-{po['id']}"
        return path
    first = ship(3)
    second = ship(1)
    ok(api.post(second + "/receive"))
    assert api.post(first + "/receive", json={"items": [{"product_id": pid, "quantity": 0.5}]}).status_code == 409
    ok(api.post(first + "/receive", json={"items": [{"product_id": pid, "quantity": 1, "rejected_quantity": 1}]}))
    ok(api.post(first + "/cancel"))
    rows = ok(api.get(f"/products/{pid}/serials"))
    assert {u["serial"] for u in rows if u["warehouse_id"] == b["id"]} == {"S1", "S4"}
    assert all(u["status"] == "in_stock" for u in rows)
    lots = ok(api.get(f"/lots?product_id={pid}"))
    assert {l["warehouse_id"]: float(l["qty_remaining"]) for l in lots} == {a["id"]: 2, b["id"]: 2}
    assert api.delete(second).status_code == 409
    assert_books_match(api)
