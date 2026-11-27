"""اختبارات تعديل فاتورة بيع مؤكدة بنفس الرقم (طلب 2026-11-22):

POST /sales-orders/{id}/update  — فروق فقط (delta): مخزون + تكلفة + إيراد + ضريبة + رصيد عميل
POST /sales-orders/{id}/reverse — مرتجع كامل آلي (حذف من نقطة البيع)
الحماية: 409 لملغاة/مرتجعة/مُرسلة لـ ETA · نقص المخزون ذري · 403 لغير المدير.
"""
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models
from app.database import Base, get_db
from app.main import app
from tests.test_warehouse_stock import make_warehouses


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
    return client, factory


def ok(r, code=200):
    assert r.status_code == code, (r.status_code, r.text)
    return r.json()


def stock_of(c, product_id, warehouse_id):
    for r in ok(c.get(f"/products/{product_id}/stock")):
        if r["warehouse_id"] == warehouse_id:
            return r["quantity"]
    return 0


def make_stock(c, product_id, warehouse_id, qty=10, cost="5", **extra):
    """مخزون عبر أمر شراء باستلام فوري آجل."""
    sup = ok(c.post("/suppliers", json={"name": "مورد التحديث"}), 201)
    po = ok(c.post("/purchase-orders", json={
        "supplier_id": sup["id"], "warehouse_id": warehouse_id, "payment_mode": "credit",
        "items": [{"product_id": product_id, "quantity": qty, "unit_cost": cost}],
        **extra,
    }), 201)
    assert po["status"] == "received"


def make_confirmed_invoice(c, customer_id, warehouse_id, product_id, qty=2, price="10", **extra):
    so = ok(c.post("/sales-orders", json={
        "customer_id": customer_id, "warehouse_id": warehouse_id,
        "items": [{"product_id": product_id, "quantity": qty, "unit_price": price}],
        **extra,
    }), 201)
    assert so["status"] == "draft"
    return ok(c.post(f"/sales-orders/{so['id']}/confirm"))


def ledger_descriptions(c):
    return [r["description"] for r in ok(c.get("/general-ledger?limit=500"))]


def acc_id(c, code):
    return next(a["id"] for a in ok(c.get("/chart-of-accounts")) if a["code"] == code)


def gl_closing(c, code):
    """رصيد الحساب: مدين − دائن، لذا المبيعات/الضريبة تظهر سالبة."""
    r = ok(c.get(f"/reports/financial/general-ledger/statement?account_id={acc_id(c, code)}"))
    return Decimal(str(r["totals"]["closing"]))


def d(value):
    return Decimal(str(value))


def setup_product(c, sku, warehouse_id, **extra):
    return ok(c.post("/products", json={
        "sku": sku, "name": f"صنف {sku}", "sale_price": "10", "cost_price": "5",
        "quantity": 0, **extra,
    }), 201)


# ================================================== تحديث الفاتورة بنفس الرقم

def test_update_keeps_number_and_applies_stock_delta():
    c, _ = api()
    w1, _ = make_warehouses(c)
    cust = ok(c.post("/customers", json={"name": "عميل التحديث"}), 201)
    p = setup_product(c, "UP1", w1["id"])
    make_stock(c, p["id"], w1["id"], 10)
    inv = make_confirmed_invoice(c, cust["id"], w1["id"], p["id"], qty=2, price="10")
    assert stock_of(c, p["id"], w1["id"]) == 8

    # 2 → 4: يُصرف فرق 2 فقط (لا عكس كامل ثم إعادة صرف)
    updated = ok(c.post(f"/sales-orders/{inv['id']}/update", json={
        "customer_id": cust["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 4, "unit_price": "12"}],
        "tax_rate": "0",
    }))
    assert updated["id"] == inv["id"]
    assert updated["status"] == "confirmed"
    assert d(updated["total_amount"]) == Decimal("48.00")
    assert [d(i["unit_price"]) for i in updated["items"]] == [Decimal("12.00")]
    assert stock_of(c, p["id"], w1["id"]) == 6

    descs = ledger_descriptions(c)
    assert f"Sales Invoice Edit SO-{inv['id']}" in descs
    assert f"COGS Edit SO-{inv['id']}" in descs
    assert not any("Sales Return" in x and f"SO-{inv['id']}" in x for x in descs)

    # المعاينة بعد الحفظ تُظهر التعديلات فعليًا
    preview = ok(c.get(f"/sales-orders/{inv['id']}"))
    assert d(preview["total_amount"]) == Decimal("48.00")
    assert [d(i["unit_price"]) for i in preview["items"]] == [Decimal("12.00")]


def test_update_reducing_qty_returns_only_the_difference():
    c, _ = api()
    w1, _ = make_warehouses(c)
    cust = ok(c.post("/customers", json={"name": "عميل التقليل"}), 201)
    p = setup_product(c, "DN1", w1["id"])
    make_stock(c, p["id"], w1["id"], 5)
    inv = make_confirmed_invoice(c, cust["id"], w1["id"], p["id"], qty=3, price="10")
    updated = ok(c.post(f"/sales-orders/{inv['id']}/update", json={
        "customer_id": cust["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 1, "unit_price": "10"}],
        "tax_rate": "0",
    }))
    assert d(updated["total_amount"]) == Decimal("10.00")
    assert stock_of(c, p["id"], w1["id"]) == 4  # 2 + 1 فقط
    assert [d(i["quantity"]) for i in updated["items"]] == [Decimal("1")]


def test_update_removing_and_adding_items_keeps_same_invoice():
    c, _ = api()
    w1, _ = make_warehouses(c)
    cust = ok(c.post("/customers", json={"name": "عميل الأصناف"}), 201)
    p1 = setup_product(c, "IT1", w1["id"])
    p2 = setup_product(c, "IT2", w1["id"], sale_price="20", cost_price="8")
    make_stock(c, p1["id"], w1["id"], 10)
    make_stock(c, p2["id"], w1["id"], 10)
    inv = make_confirmed_invoice(c, cust["id"], w1["id"], p1["id"], qty=2, price="10")

    updated = ok(c.post(f"/sales-orders/{inv['id']}/update", json={
        "customer_id": cust["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p2["id"], "quantity": 3, "unit_price": "20"}],
        "tax_rate": "0",
    }))
    assert updated["id"] == inv["id"]
    assert [(i["product_id"], d(i["quantity"])) for i in updated["items"]] == [(p2["id"], Decimal("3"))]
    assert d(updated["total_amount"]) == Decimal("60.00")
    assert stock_of(c, p1["id"], w1["id"]) == 10  # أُرجع الصنف المحذوف
    assert stock_of(c, p2["id"], w1["id"]) == 7   # صُرف الصنف الجديد


def test_update_with_fractional_quantities():
    c, _ = api()
    w1, _ = make_warehouses(c)
    cust = ok(c.post("/customers", json={"name": "عميل كسور"}), 201)
    p = setup_product(c, "FR1", w1["id"])
    make_stock(c, p["id"], w1["id"], 5)
    inv = make_confirmed_invoice(c, cust["id"], w1["id"], p["id"], qty=2, price="10")
    updated = ok(c.post(f"/sales-orders/{inv['id']}/update", json={
        "customer_id": cust["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 1.5, "unit_price": "10"}],
        "tax_rate": "0",
    }))
    assert updated["id"] == inv["id"]
    assert stock_of(c, p["id"], w1["id"]) == 3.5  # 8 − 0.5


def test_update_is_blocked_when_return_exists():
    c, _ = api()
    w1, _ = make_warehouses(c)
    cust = ok(c.post("/customers", json={"name": "عميل مرتجع"}), 201)
    p = setup_product(c, "RT1", w1["id"])
    make_stock(c, p["id"], w1["id"], 10)
    inv = make_confirmed_invoice(c, cust["id"], w1["id"], p["id"], qty=3, price="10")
    ok(c.post("/sales-returns", json={
        "order_id": inv["id"], "items": [{"order_item_id": inv["items"][0]["id"], "quantity": 1}],
        "refund_amount": "0",
    }), 201)
    r = c.post(f"/sales-orders/{inv['id']}/update", json={
        "customer_id": cust["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 2, "unit_price": "10"}],
    })
    assert r.status_code == 409


# ================================================== رصيد العميل والقيود

def test_update_moves_only_the_balance_difference():
    c, _ = api()
    w1, _ = make_warehouses(c)
    cust = ok(c.post("/customers", json={"name": "عميل السداد"}), 201)
    p = setup_product(c, "BL1", w1["id"], sale_price="100")
    make_stock(c, p["id"], w1["id"], 20)
    inv = make_confirmed_invoice(c, cust["id"], w1["id"], p["id"], qty=2, price="100", tax_rate="14")
    assert d(inv["total_amount"]) == Decimal("228.00")

    # سداد جزئي 100 → الرصيد 128 (سند قبض بوجهة نقدية ليُقيَّد في الأستاذ)
    branch = ok(c.post("/company/branches", json={"name": "فرع السداد"}), 201)
    safe = ok(c.post("/safes", json={"name": "خزينة السداد", "branch_id": branch["id"]}), 201)
    ok(c.post("/payments", json={
        "customer_id": cust["id"], "safe_id": safe["id"], "amount": "100", "method": "cash",
    }), 201)
    balance = lambda: d(ok(c.get(f"/customers/{cust['id']}"))["balance"])
    statement = lambda: d(ok(c.get(f"/customers/{cust['id']}/statement"))["closing"])
    assert balance() == Decimal("128.00")
    assert statement() == Decimal("128.00")
    assert gl_closing(c, "1120") == Decimal("128.00")

    # تعديل الكمية 2 → 1: الإجمالي 114، والمدفوع 100 كما هو → الرصيد 14 فقط
    updated = ok(c.post(f"/sales-orders/{inv['id']}/update", json={
        "customer_id": cust["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 1, "unit_price": "100"}],
        "tax_rate": "14",
    }))
    assert d(updated["total_amount"]) == Decimal("114.00")
    assert d(updated["paid_amount"]) == Decimal("100.00")
    assert d(updated["balance_due"]) == Decimal("14.00")
    assert balance() == Decimal("14.00")
    assert statement() == Decimal("14.00")
    assert gl_closing(c, "1120") == Decimal("14.00")
    assert gl_closing(c, "4101") == Decimal("100.00")
    assert gl_closing(c, "2130") == Decimal("14.00")

    # رفع السعر 100 → 200: الرصيد يزيد بفرق الإجمالي فقط (14 + 114 = 128 = 228 − المدفوع 100)
    ok(c.post(f"/sales-orders/{inv['id']}/update", json={
        "customer_id": cust["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 1, "unit_price": "200"}],
        "tax_rate": "14",
    }))
    assert balance() == Decimal("128.00")
    assert gl_closing(c, "1120") == Decimal("128.00")
    assert gl_closing(c, "4101") == Decimal("200.00")
    assert gl_closing(c, "2130") == Decimal("28.00")


def test_update_with_discount_keeps_net_revenue_and_vat():
    c, _ = api()
    w1, _ = make_warehouses(c)
    cust = ok(c.post("/customers", json={"name": "عميل الخصم"}), 201)
    p = setup_product(c, "DS1", w1["id"], sale_price="100")
    make_stock(c, p["id"], w1["id"], 20)
    inv = make_confirmed_invoice(c, cust["id"], w1["id"], p["id"], qty=2, price="100",
                                 tax_rate="14", discount_mode="amount", discount_value="20")
    assert d(inv["subtotal"]) == Decimal("180.00")
    assert d(inv["tax_amount"]) == Decimal("25.20")
    assert gl_closing(c, "4101") == Decimal("180.00")
    assert gl_closing(c, "2130") == Decimal("25.20")

    # تغيير كمية مع الحفاظ على الخصم: القافلة الصافية تُعكس لا الإجمالي قبل الخصم
    updated = ok(c.post(f"/sales-orders/{inv['id']}/update", json={
        "customer_id": cust["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 1, "unit_price": "100"}],
        "tax_rate": "14", "discount_mode": "amount", "discount_value": "20",
    }))
    assert d(updated["subtotal"]) == Decimal("80.00")
    assert d(updated["tax_amount"]) == Decimal("11.20")
    assert gl_closing(c, "4101") == Decimal("80.00")
    assert gl_closing(c, "2130") == Decimal("11.20")
    assert gl_closing(c, "1120") == Decimal("91.20")


def test_update_uses_frozen_cost_when_cost_price_changed():
    c, factory = api()
    w1, _ = make_warehouses(c)
    cust = ok(c.post("/customers", json={"name": "عميل التكلفة"}), 201)
    p = setup_product(c, "CS1", w1["id"])
    make_stock(c, p["id"], w1["id"], 10, cost="5")
    inv = make_confirmed_invoice(c, cust["id"], w1["id"], p["id"], qty=2, price="10")

    def frozen_cost():
        with factory() as db:
            return d(db.get(models.SalesOrderItem, inv["items"][0]["id"]).unit_cost)

    assert frozen_cost() == Decimal("5.00")
    assert gl_closing(c, "5100") == Decimal("10.00")

    # تغيّر تكلفة الصنف بعد البيع ثم تقليل الكمية: المرتجع يعكس التكلفة المجمدة (5) لا الحالية (8)
    ok(c.patch(f"/products/{p['id']}", json={"cost_price": "8"}))
    ok(c.post(f"/sales-orders/{inv['id']}/update", json={
        "customer_id": cust["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 1, "unit_price": "10"}],
        "tax_rate": "0",
    }))
    assert frozen_cost() == Decimal("5.00")
    assert gl_closing(c, "5100") == Decimal("5.00")


def test_update_does_not_move_invoice_reporting_date():
    c, factory = api()
    w1, _ = make_warehouses(c)
    cust = ok(c.post("/customers", json={"name": "عميل التاريخ"}), 201)
    p = setup_product(c, "DT1", w1["id"])
    make_stock(c, p["id"], w1["id"], 10)
    inv = make_confirmed_invoice(c, cust["id"], w1["id"], p["id"], qty=2, price="10")
    with factory() as db:
        before = db.get(models.SalesOrder, inv["id"]).updated_at
    updated = ok(c.post(f"/sales-orders/{inv['id']}/update", json={
        "customer_id": cust["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 1, "unit_price": "10"}],
        "tax_rate": "0",
    }))
    assert updated["id"] == inv["id"]
    with factory() as db:
        assert db.get(models.SalesOrder, inv["id"]).updated_at == before


# ================================================== الأرقام التسلسلية

def test_update_releases_unused_serials():
    c, _ = api()
    w1, _ = make_warehouses(c)
    cust = ok(c.post("/customers", json={"name": "عميل الأرقام"}), 201)
    p = setup_product(c, "SN1", w1["id"], serial_tracking=True)
    make_stock(c, p["id"], w1["id"], 4, serials={str(p["id"]): ["S-1", "S-2", "S-3", "S-4"]})
    inv = make_confirmed_invoice(c, cust["id"], w1["id"], p["id"], qty=2, price="10")
    sold = [s for s in ok(c.get(f"/products/{p['id']}/serials")) if s["status"] == "sold"]
    assert len(sold) == 2 and all(s["sale_ref"] == f"SO-{inv['id']}" for s in sold)

    updated = ok(c.post(f"/sales-orders/{inv['id']}/update", json={
        "customer_id": cust["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 1, "unit_price": "10"}],
        "tax_rate": "0",
    }))
    assert updated["id"] == inv["id"]
    statuses = [s["status"] for s in ok(c.get(f"/products/{p['id']}/serials"))]
    assert statuses.count("sold") == 1
    assert statuses.count("in_stock") == 3


# ================================================== الحذف/الإلغاء

def test_reverse_restores_stock_without_double_credit():
    c, _ = api()
    w1, _ = make_warehouses(c)
    cust = ok(c.post("/customers", json={"name": "عميل الحذف"}), 201)
    p = setup_product(c, "RV1", w1["id"])
    make_stock(c, p["id"], w1["id"], 10)
    inv = make_confirmed_invoice(c, cust["id"], w1["id"], p["id"], qty=3, price="10")
    assert stock_of(c, p["id"], w1["id"]) == 7
    balance = lambda: d(ok(c.get(f"/customers/{cust['id']}"))["balance"])
    assert balance() == Decimal("30.00")

    reversed_order = ok(c.post(f"/sales-orders/{inv['id']}/reverse"))
    assert reversed_order["id"] == inv["id"]
    assert reversed_order["status"] == "cancelled"
    assert stock_of(c, p["id"], w1["id"]) == 10
    assert any("Sales Return" in x for x in ledger_descriptions(c))
    # الفاتورة أُلغيت والمرتجع المرتبط بها لا يُحتسب مرتين → الرصيد يعود لما كان قبل البيع
    assert balance() == Decimal("0.00")
    assert d(ok(c.get(f"/customers/{cust['id']}/statement"))["closing"]) == Decimal("0.00")
    for code in ("1120", "4101", "2130", "5100"):
        assert gl_closing(c, code) == Decimal("0.00"), code


def test_reverse_after_edit_zeroes_all_ledger_accounts():
    c, _ = api()
    w1, _ = make_warehouses(c)
    cust = ok(c.post("/customers", json={"name": "عميل حذف بعد تعديل"}), 201)
    p = setup_product(c, "RE1", w1["id"], sale_price="100")
    make_stock(c, p["id"], w1["id"], 20)
    inv = make_confirmed_invoice(c, cust["id"], w1["id"], p["id"], qty=2, price="100", tax_rate="14")
    ok(c.post(f"/sales-orders/{inv['id']}/update", json={
        "customer_id": cust["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 1, "unit_price": "120"}],
        "tax_rate": "14",
    }))
    ok(c.post(f"/sales-orders/{inv['id']}/reverse"))
    for code in ("1120", "4101", "2130", "5100"):
        assert gl_closing(c, code) == Decimal("0.00"), code
    assert d(ok(c.get(f"/customers/{cust['id']}"))["balance"]) == Decimal("0.00")


def test_eta_submitted_invoice_cannot_be_edited_or_deleted():
    c, factory = api()
    w1, _ = make_warehouses(c)
    cust = ok(c.post("/customers", json={"name": "عميل ETA"}), 201)
    p = setup_product(c, "ET1", w1["id"])
    make_stock(c, p["id"], w1["id"], 10)
    inv = make_confirmed_invoice(c, cust["id"], w1["id"], p["id"], qty=2, price="10")
    with factory() as db:
        db.info["company_id"] = 1
        db.add(models.EtaSubmission(
            company_id=1, order_id=inv["id"], document_type="I",
            internal_id=f"SO-{inv['id']}", status="valid",
        ))
        db.commit()
    payload = {
        "customer_id": cust["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 1, "unit_price": "10"}],
    }
    assert c.post(f"/sales-orders/{inv['id']}/update", json=payload).status_code == 409
    assert c.post(f"/sales-orders/{inv['id']}/reverse").status_code == 409


def test_update_fails_atomically_when_extra_stock_unavailable():
    c, _ = api()
    w1, _ = make_warehouses(c)
    cust = ok(c.post("/customers", json={"name": "عميل النقص"}), 201)
    p = setup_product(c, "SH1", w1["id"])
    make_stock(c, p["id"], w1["id"], 3)
    inv = make_confirmed_invoice(c, cust["id"], w1["id"], p["id"], qty=3, price="10")
    assert stock_of(c, p["id"], w1["id"]) == 0

    r = c.post(f"/sales-orders/{inv['id']}/update", json={
        "customer_id": cust["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 5, "unit_price": "10"}],
        "tax_rate": "0",
    })
    assert r.status_code == 409
    assert stock_of(c, p["id"], w1["id"]) == 0  # لا عكس جزئي ولا حركة مخزون
    reloaded = ok(c.get(f"/sales-orders/{inv['id']}"))
    assert reloaded["status"] == "confirmed"
    assert [d(i["quantity"]) for i in reloaded["items"]] == [Decimal("3")]
    assert d(reloaded["total_amount"]) == Decimal("30.00")


def test_non_manager_cannot_update_or_reverse():
    c, _ = api()
    w1, _ = make_warehouses(c)
    cust = ok(c.post("/customers", json={"name": "عميل الصلاحيات"}), 201)
    p = setup_product(c, "PM1", w1["id"])
    make_stock(c, p["id"], w1["id"], 5)
    inv = make_confirmed_invoice(c, cust["id"], w1["id"], p["id"], qty=1, price="10")

    ok(c.post("/auth/users", json={
        "username": "cashier1", "password": "long-password-123", "role": "staff", "warehouse_ids": [w1["id"]],
    }), 201)
    c2 = TestClient(app)
    token2 = c2.post("/auth/login", data={"username": "cashier1", "password": "long-password-123"}).json()["access_token"]
    c2.headers["Authorization"] = f"Bearer {token2}"

    assert c2.post(f"/sales-orders/{inv['id']}/update", json={
        "customer_id": cust["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 1, "unit_price": "10"}],
    }).status_code == 403
    assert c2.post(f"/sales-orders/{inv['id']}/reverse").status_code == 403
