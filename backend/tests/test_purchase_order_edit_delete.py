"""اختبارات تعديل وحذف أوامر الشراء:
PUT /purchase-orders/{id}: المسودة تُعدَّل بلا حركة مخزون · المستلم يُعكس استلامه ويُعاد بالبيانات الجديدة ·
DELETE /purchase-orders/{id}: المسودة/الملغاة تُحذف مباشرة · المستلم يُخصم مخزونه ويُعكس قيده ثم يُحذف ·
الحراس تمنع العكس: مرتجع مسجل · دفعة مسددة · بضاعة مصروفة · أصناف تسلسلية (409).
"""
from decimal import Decimal
import io
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from pypdf import PdfReader
from openpyxl import load_workbook

from app.database import Base, get_db
from app.main import app
from tests.test_warehouse_stock import make_warehouses


@pytest.fixture()
def api():
    test_database_url = os.getenv("ERP_TEST_DATABASE_URL")
    if test_database_url:
        engine = create_engine(test_database_url)
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
    else:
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


def make_draft_po(c, supplier_id, warehouse_id, product_id, qty=10, cost="20"):
    """مسودة شراء (استلام لاحق) بصنف واحد."""
    return ok(c.post("/purchase-orders", json={
        "supplier_id": supplier_id, "warehouse_id": warehouse_id,
        "payment_mode": "credit", "auto_receive": False,
        "items": [{"product_id": product_id, "quantity": qty, "unit_cost": cost}],
    }), 201)


def stock_of(c, product_id, warehouse_id):
    rows = ok(c.get(f"/products/{product_id}/stock"))
    for r in rows:
        if r["warehouse_id"] == warehouse_id:
            return r["quantity"]
    return 0


def _reason_id(c):
    """سبب تسوية جاهز للاختبارات — ينشئه إن غاب."""
    r = c.get("/products/adjustment-reasons")
    rows = r.json() if r.status_code == 200 else []
    if rows:
        return rows[0]["id"]
    return c.post("/products/adjustment-reasons", json={"name": "تسوية اختبار"}).json()["id"]


# ================================================== تعديل المسودة

def test_update_draft_po_replaces_items_and_recalculates_totals(api):
    c = api
    w1, w2 = make_warehouses(c)
    sup = ok(c.post("/suppliers", json={"name": "مورد التعديل"}), 201)
    sup2 = ok(c.post("/suppliers", json={"name": "مورد آخر"}), 201)
    p = ok(c.post("/products", json={"sku": "ED1", "name": "صنف تعديل", "sale_price": "50", "cost_price": "20", "quantity": 0}), 201)
    p2 = ok(c.post("/products", json={"sku": "ED2", "name": "صنف ثانٍ", "sale_price": "30", "cost_price": "10", "quantity": 0}), 201)
    po = make_draft_po(c, sup["id"], w1["id"], p["id"], qty=10, cost="20")

    # تعديل: مورد آخر + مخزن آخر + استبدال البنود + خصم 10% مع ضريبة
    updated = ok(c.put(f"/purchase-orders/{po['id']}", json={
        "supplier_id": sup2["id"], "warehouse_id": w2["id"],
        "notes": "ملاحظة معدّلة", "discount_mode": "percent", "discount_value": "10", "tax_rate": "14",
        "items": [{"product_id": p2["id"], "quantity": 4, "unit_cost": "10"}],
    }))
    assert updated["supplier_id"] == sup2["id"] and updated["warehouse_id"] == w2["id"]
    # 4 × 10 = 40 · خصم 10% → 36 · ضريبة 14% → 41.04
    assert Decimal(str(updated["total_amount"])) == Decimal("41.04")
    assert Decimal(str(updated["discount_amount"])) == Decimal("4")
    assert Decimal(str(updated["tax_amount"])) == Decimal("5.04")
    assert [it["product_id"] for it in updated["items"]] == [p2["id"]]
    assert "ملاحظة معدّلة" in (updated["notes"] or "")
    # ملاحظات الخصم/الضريبة مُولَّدة من جديد (وليست متراكمة)
    assert (updated["notes"] or "").count("الخصم:") == 1

    # بلا أي حركة مخزون في المخزنين
    assert stock_of(c, p["id"], w1["id"]) == 0
    assert stock_of(c, p2["id"], w2["id"]) == 0
    assert updated["status"] == "draft"


def test_update_draft_po_clears_currency_when_absent(api):
    c = api
    w1, _ = make_warehouses(c)
    sup = ok(c.post("/suppliers", json={"name": "مورد العملات"}), 201)
    p = ok(c.post("/products", json={"sku": "CU1", "name": "صنف عملة", "sale_price": "50", "cost_price": "20", "quantity": 0}), 201)
    po = make_draft_po(c, sup["id"], w1["id"], p["id"])

    currencies = ok(c.get("/currencies"))
    if currencies:
        active = [x for x in currencies if x["is_active"]]
        if active:
            updated = ok(c.put(f"/purchase-orders/{po['id']}", json={
                "supplier_id": sup["id"], "warehouse_id": w1["id"],
                "currency_id": active[0]["id"],
                "items": [{"product_id": p["id"], "quantity": 1, "unit_cost": "20"}],
            }))
            assert updated["currency_id"] == active[0]["id"]
            # إزالة العملة من التعديل التالي → تعود NULL
            cleared = ok(c.put(f"/purchase-orders/{po['id']}", json={
                "supplier_id": sup["id"], "warehouse_id": w1["id"],
                "items": [{"product_id": p["id"], "quantity": 1, "unit_cost": "20"}],
            }))
            assert cleared["currency_id"] is None and cleared["exchange_rate"] is None
    else:
        assert po["currency_id"] is None


def test_update_rejects_nonexistent_refs_and_excessive_discount(api):
    c = api
    w1, _ = make_warehouses(c)
    sup = ok(c.post("/suppliers", json={"name": "مورد تحقق"}), 201)
    p = ok(c.post("/products", json={"sku": "VR1", "name": "صنف تحقق", "sale_price": "50", "cost_price": "20", "quantity": 0}), 201)
    po = make_draft_po(c, sup["id"], w1["id"], p["id"])

    assert c.put(f"/purchase-orders/{po['id']}", json={
        "supplier_id": 999999, "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 1, "unit_cost": "20"}],
    }).status_code == 422
    # الخصم يتجاوز الإجمالي
    assert c.put(f"/purchase-orders/{po['id']}", json={
        "supplier_id": sup["id"], "warehouse_id": w1["id"],
        "discount_mode": "amount", "discount_value": "99999",
        "items": [{"product_id": p["id"], "quantity": 1, "unit_cost": "20"}],
    }).status_code == 422


def test_update_received_order_reverses_and_re_receives(api):
    """الحراس فقط تمنع تعديل المستلم: مرتجع مسجل · دفعة مسددة · بضاعة مصروفة · أصناف تسلسلية."""
    c = api
    w1, _ = make_warehouses(c)
    sup = ok(c.post("/suppliers", json={"name": "مورد مستلم"}), 201)
    p = ok(c.post("/products", json={"sku": "RC1", "name": "صنف مستلم", "sale_price": "50", "cost_price": "20", "quantity": 0}), 201)
    po = make_draft_po(c, sup["id"], w1["id"], p["id"])
    ok(c.post(f"/purchase-orders/{po['id']}/receive"), 200)

    # البضاعة على الرف وبدون دفعات → التعديل يعمل (يُعكس الاستلام ويُعاد)
    updated = ok(c.put(f"/purchase-orders/{po['id']}", json={
        "supplier_id": sup["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 5, "unit_cost": "30"}],
    }))
    assert updated["status"] == "received"
    assert Decimal(str(updated["total_amount"])) == Decimal("171.00")  # 5 × 30 = 150 + ضريبة 14%
    rows = ok(c.get("/general-ledger?limit=500"))
    descs = [r["description"] for r in rows]
    assert f"Purchase Receipt Reversal PO-{po['id']}" in descs
    assert f"Purchase Receipt PO-{po['id']} (edited)" in descs
    # المخزون والتكلفة يعكسان إعادة الاستلام من اللقطة الصحيحة فقط.
    assert stock_of(c, p["id"], w1["id"]) == 5
    product_after = ok(c.get(f"/products/{p['id']}"))
    assert Decimal(str(product_after["cost_price"])) == Decimal("30.00")


def test_update_received_blocked_when_stock_consumed(api):
    c = api
    w1, _ = make_warehouses(c)
    sup = ok(c.post("/suppliers", json={"name": "مورد مصروف"}), 201)
    p = ok(c.post("/products", json={"sku": "CS1", "name": "صنف مصروف", "sale_price": "50", "cost_price": "20", "quantity": 0}), 201)
    po = make_draft_po(c, sup["id"], w1["id"], p["id"])
    ok(c.post(f"/purchase-orders/{po['id']}/receive"), 200)
    ok(c.post(f"/products/{p['id']}/adjust-stock", json={"reason_id": _reason_id(c), "change": -10, "warehouse_id": w1["id"]}))

    r = c.put(f"/purchase-orders/{po['id']}", json={
        "supplier_id": sup["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 5, "unit_cost": "20"}],
    })
    assert r.status_code == 409
    assert "تم صرفه من المخزون" in r.json()["detail"]


def test_update_received_blocked_when_paid(api):
    c = api
    w1, _ = make_warehouses(c)
    branch = ok(c.post("/company/branches", json={"name": "فرع الخزينة"}), 201)
    safe = ok(c.post("/safes", json={"name": "خزينة الدفع", "branch_id": branch["id"]}), 201)
    sup = ok(c.post("/suppliers", json={"name": "مورد مدفوع"}), 201)
    p = ok(c.post("/products", json={"sku": "PD1", "name": "صنف مدفوع", "sale_price": "50", "cost_price": "20", "quantity": 0}), 201)
    # شراء نقدي باستلام فوري → سند دفع مسجل تلقائيًا
    ok(c.post("/purchase-orders", json={
        "supplier_id": sup["id"], "warehouse_id": w1["id"], "payment_mode": "cash", "safe_id": safe["id"],
        "items": [{"product_id": p["id"], "quantity": 2, "unit_cost": "20"}],
    }), 201)
    orders = ok(c.get("/purchase-orders?limit=50"))
    po = [o for o in orders if o["supplier_id"] == sup["id"]][0]

    r = c.put(f"/purchase-orders/{po['id']}", json={
        "supplier_id": sup["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 1, "unit_cost": "20"}],
    })
    assert r.status_code == 409
    assert "سُددت دفعة" in r.json()["detail"]


def test_delete_received_order_reverses_receipt(api):
    """الحذف للمستلم يعمل مع عكس الاستلام عندما لا تمنعه الحراس."""
    c = api
    w1, _ = make_warehouses(c)
    sup = ok(c.post("/suppliers", json={"name": "مورد محذوف مستلم"}), 201)
    p = ok(c.post("/products", json={"sku": "DR1", "name": "صنف محذوف مستلم", "sale_price": "50", "cost_price": "20", "quantity": 0}), 201)
    po = make_draft_po(c, sup["id"], w1["id"], p["id"])
    ok(c.post(f"/purchase-orders/{po['id']}/receive"), 200)

    assert c.delete(f"/purchase-orders/{po['id']}").status_code == 204
    assert c.get(f"/purchase-orders/{po['id']}").status_code == 404
    # عكس الاستلام: المخزون رجع صفر
    assert stock_of(c, p["id"], w1["id"]) == 0
    # القيد العكسي موثق بالدفاتر (مرجع نفس الأمر)
    rows = ok(c.get("/general-ledger?limit=500"))
    assert any(r["description"] == f"Purchase Receipt Reversal PO-{po['id']}" for r in rows)
    # سجل التدقيق يوثّق الحذف مع عكس الاستلام
    audit = ok(c.get("/audit-logs?limit=50"))
    entry = [a for a in audit if a["action"] == "delete" and a["entity"] == "purchase_order" and a["entity_id"] == po["id"]]
    assert entry and "عكس الاستلام" in (entry[0]["summary"] or "")


# ================================================== عكس أمر جزئي وتكلفة المتوسط المرجّح

def test_delete_partial_po_reverses_only_posted_receipts_and_restores_cost(api):
    c = api
    w1, _ = make_warehouses(c)
    sup = ok(c.post("/suppliers", json={"name": "مورد جزئي للعكس"}), 201)
    p = ok(c.post("/products", json={"sku": "PRV1", "name": "صنف متوسط التكلفة", "sale_price": "80", "cost_price": "20", "quantity": 5, "warehouse_id": w1["id"]}), 201)
    po = make_draft_po(c, sup["id"], w1["id"], p["id"], qty=10, cost="40")

    ok(c.post(f"/purchase-orders/{po['id']}/receive-partial", json={"items": [{"product_id": p["id"], "quantity": 4}]}))
    ok(c.post(f"/purchase-orders/{po['id']}/receive-partial", json={"items": [{"product_id": p["id"], "quantity": 2}]}))
    after_receipt = ok(c.get(f"/products/{p['id']}"))
    # متوسط مرجح على دفعتين: (5×20 + 6×40) / 11 = 30.91
    assert Decimal(str(after_receipt["cost_price"])) == Decimal("30.91")
    assert Decimal(str(after_receipt["quantity"])) == Decimal("11")

    # مجموع قيدي الاستلام الجزئي هو 6×40 + ضريبة 14%، وليس كامل أمر العشرة.
    ledger_before = ok(c.get("/general-ledger?limit=500"))
    original = [r for r in ledger_before if r["reference"] == f"PO-{po['id']}" and r["description"] == f"Purchase Receipt (partial) PO-{po['id']}"]
    assert original
    original_by_account = {}
    for row in original:
        original_by_account[row["account_code"]] = original_by_account.get(row["account_code"], Decimal("0")) + Decimal(str(row["debit"])) - Decimal(str(row["credit"]))
    assert original_by_account["1101"] == Decimal("240.00")
    assert original_by_account["1145"] == Decimal("33.60")
    assert sum(original_by_account.values(), Decimal("0")) == 0
    assert sum((abs(v) for v in original_by_account.values()), Decimal("0")) == Decimal("547.20")

    assert c.delete(f"/purchase-orders/{po['id']}").status_code == 204
    after_delete = ok(c.get(f"/products/{p['id']}"))
    assert Decimal(str(after_delete["quantity"])) == Decimal("5")
    assert Decimal(str(after_delete["cost_price"])) == Decimal("20.00")

    ledger = ok(c.get("/general-ledger?limit=500"))
    reversal = [r for r in ledger if r["description"] == f"Purchase Receipt Reversal PO-{po['id']}"]
    assert reversal
    reversal_by_account = {}
    for row in reversal:
        reversal_by_account[row["account_code"]] = reversal_by_account.get(row["account_code"], Decimal("0")) + Decimal(str(row["debit"])) - Decimal(str(row["credit"]))
    assert reversal_by_account == {code: -amount for code, amount in original_by_account.items()}


def test_repeated_received_po_edits_reverse_only_current_net_entry_and_cost(api):
    c = api
    w1, _ = make_warehouses(c)
    sup = ok(c.post("/suppliers", json={"name": "مورد تعديل متكرر"}), 201)
    p = ok(c.post("/products", json={"sku": "PRV3", "name": "صنف تعديل متكرر", "sale_price": "80", "cost_price": "20", "quantity": 0}), 201)
    po = make_draft_po(c, sup["id"], w1["id"], p["id"], qty=10, cost="20")
    ok(c.post(f"/purchase-orders/{po['id']}/receive"))

    first = ok(c.put(f"/purchase-orders/{po['id']}", json={
        "supplier_id": sup["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 5, "unit_cost": "30"}],
    }))
    assert first["status"] == "received"
    assert Decimal(str(ok(c.get(f"/products/{p['id']}"))["cost_price"])) == Decimal("30.00")

    second = ok(c.put(f"/purchase-orders/{po['id']}", json={
        "supplier_id": sup["id"], "warehouse_id": w1["id"],
        "items": [{"product_id": p["id"], "quantity": 3, "unit_cost": "25"}],
    }))
    assert second["status"] == "received"
    product = ok(c.get(f"/products/{p['id']}"))
    assert Decimal(str(product["quantity"])) == Decimal("3")
    assert Decimal(str(product["cost_price"])) == Decimal("25.00")

    assert c.delete(f"/purchase-orders/{po['id']}").status_code == 204
    product = ok(c.get(f"/products/{p['id']}"))
    assert Decimal(str(product["quantity"])) == Decimal("0")
    assert Decimal(str(product["cost_price"])) == Decimal("20.00")
    assert_books = ok(c.get("/reports/financial/inventory-reconcile"))
    assert Decimal(str(assert_books["difference"])) == 0


def test_edit_received_po_keeps_number_updates_preview_pdf_and_duplicate_product_costs(api):
    c = api
    w1, _ = make_warehouses(c)
    sup = ok(c.post("/suppliers", json={"name": "مورد تكرار البنود"}), 201)
    p1 = ok(c.post("/products", json={"sku": "DUP1", "name": "صنف متكرر أول", "sale_price": "80", "cost_price": "10", "quantity": 0}), 201)
    p2 = ok(c.post("/products", json={"sku": "DUP2", "name": "صنف مضاف", "sale_price": "80", "cost_price": "12", "quantity": 0}), 201)
    po = make_draft_po(c, sup["id"], w1["id"], p1["id"], qty=2, cost="10")
    original_id = po["id"]
    ok(c.post(f"/purchase-orders/{original_id}/receive"), 200)

    updated = ok(c.put(f"/purchase-orders/{original_id}", json={
        "supplier_id": sup["id"], "warehouse_id": w1["id"],
        "items": [
            {"product_id": p1["id"], "quantity": 3, "unit_cost": "20"},
            {"product_id": p1["id"], "quantity": 2, "unit_cost": "30"},
            {"product_id": p2["id"], "quantity": 4, "unit_cost": "12"},
        ],
    }))
    assert updated["id"] == original_id
    assert updated["status"] == "received"
    assert [(i["product_id"], Decimal(str(i["quantity"])), Decimal(str(i["unit_cost"]))) for i in updated["items"]] == [
        (p1["id"], Decimal("3.0"), Decimal("20.00")),
        (p1["id"], Decimal("2.0"), Decimal("30.00")),
        (p2["id"], Decimal("4.0"), Decimal("12.00")),
    ]
    assert Decimal(str(updated["total_amount"])) == Decimal("191.52")
    assert Decimal(str(stock_of(c, p1["id"], w1["id"]))) == Decimal("5.0")
    assert Decimal(str(stock_of(c, p2["id"], w1["id"]))) == Decimal("4.0")
    p1_after = ok(c.get(f"/products/{p1['id']}"))
    assert Decimal(str(p1_after["cost_price"])) == Decimal("24.00")

    # قراءة التفاصيل بعد التعديل هي مصدر معاينة الفاتورة، وتبقى بنفس الرقم والبنود الجديدة.
    preview = ok(c.get(f"/purchase-orders/{original_id}"))
    assert preview["id"] == original_id
    assert [i["product_name"] for i in preview["items"]] == ["صنف متكرر أول", "صنف متكرر أول", "صنف مضاف"]
    pdf = c.get(f"/purchase-orders/{original_id}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    pdf_text = "\\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(pdf.content)).pages)
    assert str(original_id) in pdf_text
    xlsx = c.get(f"/purchase-orders/{original_id}/xlsx")
    assert xlsx.status_code == 200
    cells = [str(cell) for row in load_workbook(io.BytesIO(xlsx.content), data_only=True).active.iter_rows(values_only=True) for cell in row if cell is not None]
    assert "صنف متكرر أول" in cells and "صنف مضاف" in cells

    rows = ok(c.get("/general-ledger?limit=500"))
    descriptions = [row["description"] for row in rows]
    assert f"Purchase Receipt Reversal PO-{original_id}" in descriptions
    assert f"Purchase Receipt PO-{original_id} (edited)" in descriptions


def test_reverse_received_po_rejected_after_later_stock_movement(api):
    c = api
    w1, _ = make_warehouses(c)
    sup = ok(c.post("/suppliers", json={"name": "مورد حركة لاحقة"}), 201)
    p = ok(c.post("/products", json={"sku": "PRV2", "name": "صنف حركة لاحقة", "sale_price": "80", "cost_price": "20", "quantity": 0}), 201)
    po = make_draft_po(c, sup["id"], w1["id"], p["id"], qty=5, cost="40")
    ok(c.post(f"/purchase-orders/{po['id']}/receive"))
    # حركة مخزون مستقلة بعد الاستلام تجعل إعادة المتوسط التاريخي غير آمنة.
    ok(c.post(f"/products/{p['id']}/adjust-stock", json={"reason_id": _reason_id(c), "change": 1, "warehouse_id": w1["id"]}))

    result = c.delete(f"/purchase-orders/{po['id']}")
    assert result.status_code == 409
    assert "حركة أخرى" in result.json()["detail"]
    assert c.get(f"/purchase-orders/{po['id']}").status_code == 200
    product = ok(c.get(f"/products/{p['id']}"))
    assert Decimal(str(product["quantity"])) == Decimal("6")
    assert Decimal(str(product["cost_price"])) == Decimal("40.00")


# ================================================== حذف الأمر (مباشرة أو بعكس الاستلام)

def test_delete_draft_po_removes_order_and_items_without_stock(api):
    c = api
    w1, _ = make_warehouses(c)
    sup = ok(c.post("/suppliers", json={"name": "مورد حذف"}), 201)
    p = ok(c.post("/products", json={"sku": "DL1", "name": "صنف حذف", "sale_price": "50", "cost_price": "20", "quantity": 0}), 201)
    po = make_draft_po(c, sup["id"], w1["id"], p["id"])

    assert c.delete(f"/purchase-orders/{po['id']}").status_code == 204
    assert c.get(f"/purchase-orders/{po['id']}").status_code == 404
    assert stock_of(c, p["id"], w1["id"]) == 0  # بلا حركة مخزون
    # سجل التدقيق يوثّق الحذف
    audit = ok(c.get("/audit-logs?limit=50"))
    assert any(a["action"] == "delete" and a["entity"] == "purchase_order" and a["entity_id"] == po["id"] for a in audit)

