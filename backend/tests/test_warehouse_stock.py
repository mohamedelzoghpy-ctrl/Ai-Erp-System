"""Per-warehouse stock and transfers, end to end through the API (in-memory SQLite)."""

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
    """نظام الصلاحيات: قسم مؤقت للاختبار + إسناده للمستخدم."""
    sec = ok(c.post("/access-sections", json={"code": f"t{user_id}", "name": "قسم اختبار"}), 201)
    ok(c.put(f"/access-sections/{sec['id']}/permissions", json={"permission_codes": codes}))
    ok(c.put(f"/auth/users/{user_id}/section", json={"section_id": sec["id"]}))
    return sec


def by_wh(c, pid):
    return {r["warehouse_id"]: r["quantity"] for r in ok(c.get(f"/products/{pid}/stock"))}


def total(c, pid):
    return ok(c.get(f"/products/{pid}"))["quantity"]




def _reason_id(c):
    r = c.get("/products/adjustment-reasons")
    rows = r.json() if r.status_code == 200 else []
    if rows:
        return rows[0]["id"]
    return c.post("/products/adjustment-reasons", json={"name": "تسوية اختبار"}).json()["id"]


def test_data_io_warehouse_stock_export_and_undo_routes(api):
    from io import BytesIO
    import openpyxl

    warehouse, _ = make_warehouses(api)
    product = make_product(api, "DATA-IO", 5, warehouse["id"])

    export_response = api.get(f"/data-io/warehouses/stock/xlsx?warehouse_id={warehouse['id']}")
    assert export_response.status_code == 200, export_response.text
    assert export_response.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    assert export_response.content[:2] == b"PK"
    workbook = openpyxl.load_workbook(BytesIO(export_response.content))
    sheet = workbook.active
    header_row = next(row for row in range(1, sheet.max_row + 1) if sheet.cell(row, 1).value == "الكود (SKU)")
    data_row = next(row for row in range(header_row + 1, sheet.max_row + 1) if sheet.cell(row, 1).value == "DATA-IO")
    sheet.cell(data_row, 5).value = 7
    edited = BytesIO()
    workbook.save(edited)

    upload = api.post(
        f"/data-io/warehouses/stock/xlsx?warehouse_id={warehouse['id']}",
        files={"file": ("stock.xlsx", edited.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert upload.status_code == 200, upload.text
    assert upload.json()["applied"] == 1
    assert total(api, product["id"]) == 7

    undo = api.post(f"/data-io/warehouses/stock/undo?warehouse_id={warehouse['id']}")
    assert undo.status_code == 200, undo.text
    assert undo.json()["products"] == 1
    assert total(api, product["id"]) == 5


def test_opening_stock_sits_in_the_products_warehouse(api):
    w1, w2 = make_warehouses(api)
    p = make_product(api, "A", 10, w1["id"])
    assert by_wh(api, p["id"]) == {w1["id"]: 10} and total(api, p["id"]) == 10
    # without a warehouse of its own the opening stock goes to the oldest warehouse
    q = ok(api.post("/products", json={"sku": "B", "name": "B", "quantity": 3}), 201)
    assert by_wh(api, q["id"]) == {w1["id"]: 3}


def test_incoming_stock_adds_existing_product_at_current_cost_without_supplier(api):
    main, shop = make_warehouses(api)
    product = make_product(api, "GIFT-01", 2, main["id"], cost_price="7.25")
    assert by_wh(api, product["id"]) == {main["id"]: 2}
    branches = ok(api.get("/company/branches"))
    branch_by_id = {branch["id"]: branch for branch in branches}
    gift_branch = branch_by_id[shop["branch_id"]]

    payload = {
        "branch_id": gift_branch["id"],
        "warehouse_id": shop["id"],
        "product_id": product["id"],
        "quantity": 3.5,
        "note": "هدية تسويقية",
    }
    received = ok(api.post("/incoming-stock", json=payload), 201)

    assert received["branch_id"] == gift_branch["id"]
    assert received["warehouse_id"] == shop["id"]
    assert received["product_id"] == product["id"]
    assert received["quantity"] == 3.5
    assert received["unit_cost"] == "7.25"
    assert received["total_cost"] == "25.38"
    assert received["reason"] == "هدية تسويقية"
    assert received["reference"].startswith("IN-")
    incoming_docs = ok(api.get(f"/incoming-stock?search={received['reference']}"))
    assert len(incoming_docs) == 1
    assert incoming_docs[0]["reference"] == received["reference"]
    assert incoming_docs[0]["sku"] == "GIFT-01"
    assert incoming_docs[0]["quantity"] == 3.5
    assert by_wh(api, product["id"]) == {main["id"]: 2, shop["id"]: 3.5}
    assert total(api, product["id"]) == 5.5
    updated = ok(api.get(f"/products/{product['id']}"))
    assert updated["cost_price"] == "7.25"
    assert ok(api.get("/suppliers")) == []
    movement = next(m for m in ok(api.get(f"/products/{product['id']}/movements")) if m["reference"] == received["reference"])
    assert (movement["reason"], movement["change"], movement["warehouse_id"]) == ("incoming_stock", 3.5, shop["id"])


def test_staff_can_record_incoming_stock_only_with_its_permission(api):
    warehouse, _ = make_warehouses(api)
    product = make_product(api, "GIFT-STAFF", 0, warehouse["id"])
    employee = ok(api.post("/company/employees", json={
        "username": "gift-clerk",
        "password": "gift-clerk-password-123",
        "role": "staff",
        "branch_ids": [warehouse["branch_id"]],
        "warehouse_ids": [warehouse["id"]],
    }), 201)
    section = give_section(api, employee["id"], ["inventory.product.view"])
    token = api.post("/auth/login", data={"username": "gift-clerk", "password": "gift-clerk-password-123"}).json()["access_token"]
    payload = {"branch_id": warehouse["branch_id"], "warehouse_id": warehouse["id"], "product_id": product["id"], "quantity": 1}
    headers = {"Authorization": f"Bearer {token}"}
    assert api.post("/incoming-stock", json=payload, headers=headers).status_code == 403
    assert api.get("/incoming-stock", headers=headers).status_code == 403

    ok(api.put(f"/access-sections/{section['id']}/permissions", json={
        "permission_codes": ["inventory.product.view", "inventory.product.incoming_stock"],
    }))
    assert api.get("/company/branches", headers=headers).status_code == 200
    assert api.get("/warehouses", headers=headers).status_code == 200
    saved = api.post("/incoming-stock", json=payload, headers=headers)
    assert saved.status_code == 201, saved.text
    listed = api.get("/incoming-stock", headers=headers)
    assert listed.status_code == 200, listed.text
    assert listed.json()[0]["reference"] == saved.json()["reference"]
    assert by_wh(api, product["id"]) == {warehouse["id"]: 1}


def test_outgoing_stock_deducts_only_selected_warehouse_at_current_cost(api):
    main, shop = make_warehouses(api)
    product = make_product(api, "ISSUE-01", 5, main["id"], cost_price="4.25")
    received = ok(api.post("/incoming-stock", json={
        "branch_id": shop["branch_id"], "warehouse_id": shop["id"], "product_id": product["id"], "quantity": 4,
    }), 201)
    assert by_wh(api, product["id"]) == {main["id"]: 5, shop["id"]: 4}

    issued = ok(api.post("/outgoing-stock", json={
        "branch_id": shop["branch_id"],
        "warehouse_id": shop["id"],
        "product_id": product["id"],
        "quantity": 1.5,
        "note": "عينة للعميل",
    }), 201)

    assert issued["branch_id"] == shop["branch_id"]
    assert issued["warehouse_id"] == shop["id"]
    assert issued["product_id"] == product["id"]
    assert issued["quantity"] == 1.5
    assert issued["unit_cost"] == "4.25"
    assert issued["total_cost"] == "6.38"
    assert issued["reason"] == "عينة للعميل"
    assert issued["reference"].startswith("OUT-")
    assert issued["reference"] != received["reference"]
    outgoing_docs = ok(api.get(f"/outgoing-stock?search={issued['reference']}"))
    assert len(outgoing_docs) == 1
    assert outgoing_docs[0]["reference"] == issued["reference"]
    assert outgoing_docs[0]["sku"] == "ISSUE-01"
    assert outgoing_docs[0]["quantity"] == 1.5
    assert by_wh(api, product["id"]) == {main["id"]: 5, shop["id"]: 2.5}
    assert total(api, product["id"]) == 7.5
    movement = next(m for m in ok(api.get(f"/products/{product['id']}/movements")) if m["reference"] == issued["reference"])
    assert (movement["reason"], movement["change"], movement["warehouse_id"]) == ("outgoing_stock", -1.5, shop["id"])
    updated = ok(api.get(f"/products/{product['id']}"))
    assert updated["cost_price"] == "4.25"


def test_stock_documents_can_be_edited_and_deleted_safely(api):
    warehouse, _ = make_warehouses(api)
    product = make_product(api, "DOC-EDIT", 10, warehouse["id"], cost_price="2")
    branch_id = warehouse["branch_id"]

    incoming = ok(api.post("/incoming-stock", json={"branch_id": branch_id, "warehouse_id": warehouse["id"], "product_id": product["id"], "quantity": 2, "note": "قبل"}), 201)
    edited_in = api.patch(f"/incoming-stock/{incoming['reference']}", json={"quantity": 3, "note": "بعد"})
    assert edited_in.status_code == 200, edited_in.text
    assert edited_in.json()["quantity"] == 3
    assert edited_in.json()["reason"] == "بعد"
    assert by_wh(api, product["id"])[warehouse["id"]] == 13
    assert api.delete(f"/incoming-stock/{incoming['reference']}").status_code == 204
    assert by_wh(api, product["id"])[warehouse["id"]] == 10

    outgoing = ok(api.post("/outgoing-stock", json={"branch_id": branch_id, "warehouse_id": warehouse["id"], "product_id": product["id"], "quantity": 2, "note": "صرف"}), 201)
    edited_out = api.patch(f"/outgoing-stock/{outgoing['reference']}", json={"quantity": 3, "note": "صرف معدل"})
    assert edited_out.status_code == 200, edited_out.text
    assert edited_out.json()["quantity"] == 3
    assert edited_out.json()["reason"] == "صرف معدل"
    assert by_wh(api, product["id"])[warehouse["id"]] == 7
    assert api.delete(f"/outgoing-stock/{outgoing['reference']}").status_code == 204
    assert by_wh(api, product["id"])[warehouse["id"]] == 10
    assert ok(api.get(f"/incoming-stock?search={incoming['reference']}")) == []
    assert ok(api.get(f"/outgoing-stock?search={outgoing['reference']}")) == []


def test_stock_document_edit_can_replace_and_add_products(api):
    warehouse, _ = make_warehouses(api)
    branch_id = warehouse["branch_id"]
    original = make_product(api, "DOC-MULTI-A", 5, warehouse["id"], cost_price="2")
    replacement = make_product(api, "DOC-MULTI-B", 6, warehouse["id"], cost_price="3")
    extra = make_product(api, "DOC-MULTI-C", 7, warehouse["id"], cost_price="4")

    incoming = ok(api.post("/incoming-stock", json={"branch_id": branch_id, "warehouse_id": warehouse["id"], "product_id": original["id"], "quantity": 2}), 201)
    incoming_doc = ok(api.get(f"/incoming-stock?search={incoming['reference']}"))[0]
    edited_in = api.patch(f"/incoming-stock/{incoming['reference']}", json={"items": [
        {"movement_id": incoming_doc["items"][0]["movement_id"], "product_id": replacement["id"], "quantity": 3},
        {"product_id": extra["id"], "quantity": 2},
    ]})
    assert edited_in.status_code == 200, edited_in.text
    assert {item["product_id"] for item in edited_in.json()["items"]} == {replacement["id"], extra["id"]}
    assert by_wh(api, original["id"]).get(warehouse["id"], 0) == 5
    assert by_wh(api, replacement["id"])[warehouse["id"]] == 9
    assert by_wh(api, extra["id"])[warehouse["id"]] == 9
    assert api.delete(f"/incoming-stock/{incoming['reference']}").status_code == 204
    assert by_wh(api, replacement["id"])[warehouse["id"]] == 6
    assert by_wh(api, extra["id"])[warehouse["id"]] == 7

    outgoing = ok(api.post("/outgoing-stock", json={"branch_id": branch_id, "warehouse_id": warehouse["id"], "product_id": original["id"], "quantity": 2}), 201)
    outgoing_doc = ok(api.get(f"/outgoing-stock?search={outgoing['reference']}"))[0]
    edited_out = api.patch(f"/outgoing-stock/{outgoing['reference']}", json={"items": [
        {"movement_id": outgoing_doc["items"][0]["movement_id"], "product_id": replacement["id"], "quantity": 2},
        {"product_id": extra["id"], "quantity": 1},
    ]})
    assert edited_out.status_code == 200, edited_out.text
    assert {item["product_id"] for item in edited_out.json()["items"]} == {replacement["id"], extra["id"]}
    assert by_wh(api, replacement["id"])[warehouse["id"]] == 4
    assert by_wh(api, extra["id"])[warehouse["id"]] == 6
    assert api.delete(f"/outgoing-stock/{outgoing['reference']}").status_code == 204
    assert by_wh(api, replacement["id"])[warehouse["id"]] == 6
    assert by_wh(api, extra["id"])[warehouse["id"]] == 7


def test_outgoing_stock_cannot_consume_pending_transfer_reservation(api):
    main, shop = make_warehouses(api)
    product = make_product(api, "ISSUE-TRANSFER-RES", 8, main["id"])
    transfer = ok(api.post("/stock-transfers", json={
        "from_warehouse_id": main["id"], "to_warehouse_id": shop["id"],
        "items": [{"product_id": product["id"], "quantity": 6}],
    }), 201)
    response = api.post("/outgoing-stock", json={
        "branch_id": main["branch_id"], "warehouse_id": main["id"],
        "product_id": product["id"], "quantity": 3,
    })
    assert response.status_code == 409, response.text
    assert by_wh(api, product["id"])[main["id"]] == 8
    assert ok(api.get(f"/stock-transfers/{transfer['id']}"))["status"] == "pending"


def test_outgoing_stock_rejects_overdraw_invalid_location_and_missing_product(api):
    main, shop = make_warehouses(api)
    product = make_product(api, "ISSUE-02", 2, main["id"])
    other_branch = ok(api.post("/company/branches", json={"name": "Issue Other", "code": "ISSUE-OTHER"}), 201)
    payload = {"branch_id": main["branch_id"], "warehouse_id": main["id"], "product_id": product["id"], "quantity": 1}
    assert api.post("/outgoing-stock", json={**payload, "quantity": 3}).status_code == 409
    assert api.post("/outgoing-stock", json={**payload, "quantity": 0.5}).status_code == 422
    assert api.post("/outgoing-stock", json={**payload, "branch_id": other_branch["id"]}).status_code == 422
    assert api.post("/outgoing-stock", json={**payload, "product_id": 999999}).status_code == 422
    assert by_wh(api, product["id"]) == {main["id"]: 2}


def test_outgoing_stock_rejects_pending_quality_and_issues_lots_fefo(api):
    from os import environ

    main, _ = make_warehouses(api)
    gated = make_product(api, "ISSUE-QC", 0, main["id"], qc_required=True)
    regular = make_product(api, "ISSUE-LOT", 0, main["id"])
    main_branch = main["branch_id"]
    environ["PO_QC_GATE"] = "1"
    try:
        pending = ok(api.post("/incoming-stock", json={"branch_id": main_branch, "warehouse_id": main["id"], "product_id": gated["id"], "quantity": 2}), 201)
    finally:
        environ.pop("PO_QC_GATE", None)
    blocked = api.post("/outgoing-stock", json={"branch_id": main_branch, "warehouse_id": main["id"], "product_id": gated["id"], "quantity": 1})
    assert blocked.status_code == 409 and "فحص جودة" in blocked.text
    assert by_wh(api, gated["id"]) == {main["id"]: 2}

    first = ok(api.post("/lots", json={"product_id": regular["id"], "warehouse_id": main["id"], "lot_code": "LOT-EXPIRY", "qty": 1, "expiry_date": "2027-01-01"}), 201)
    second = ok(api.post("/lots", json={"product_id": regular["id"], "warehouse_id": main["id"], "lot_code": "LOT-NO-EXPIRY", "qty": 2}), 201)
    issued = ok(api.post("/outgoing-stock", json={"branch_id": main_branch, "warehouse_id": main["id"], "product_id": regular["id"], "quantity": 2}), 201)
    lots = {row["lot_code"]: row for row in api.get("/lots", params={"product_id": regular["id"]}).json()}
    assert lots[first["lot_code"]]["qty_remaining"] == 0
    assert lots[second["lot_code"]]["qty_remaining"] == 1
    assert issued["quantity"] == 2 and by_wh(api, regular["id"]) == {main["id"]: 1}


def test_outgoing_stock_preserves_serial_tracking(api):
    warehouse, _ = make_warehouses(api)
    product = make_product(api, "ISSUE-SERIAL", 0, warehouse["id"], serial_tracking=True)
    branch_id = warehouse["branch_id"]
    added = ok(api.post("/incoming-stock", json={
        "branch_id": branch_id, "warehouse_id": warehouse["id"], "product_id": product["id"],
        "quantity": 2, "serials": ["issue-sn-1", "issue-sn-2"],
    }), 201)
    payload = {"branch_id": branch_id, "warehouse_id": warehouse["id"], "product_id": product["id"], "quantity": 2}
    assert api.post("/outgoing-stock", json=payload).status_code == 422
    assert by_wh(api, product["id"]) == {warehouse["id"]: 2}
    issued = ok(api.post("/outgoing-stock", json={**payload, "quantity": 1, "serials": ["issue-sn-1"]}), 201)
    assert issued["quantity"] == 1
    serials = api.get(f"/products/{product['id']}/serials", params={"warehouse_id": warehouse["id"]}).json()
    status_by_serial = {row["serial"]: row for row in serials}
    assert status_by_serial["issue-sn-1"]["status"] == "sold"
    assert status_by_serial["issue-sn-1"]["sale_ref"] == issued["reference"]
    assert status_by_serial["issue-sn-2"]["status"] == "in_stock"
    assert added["reference"] != issued["reference"]


def test_staff_can_record_outgoing_stock_only_with_its_permission(api):
    warehouse, _ = make_warehouses(api)
    product = make_product(api, "ISSUE-STAFF", 2, warehouse["id"])
    employee = ok(api.post("/company/employees", json={
        "username": "issue-clerk",
        "password": "issue-clerk-password-123",
        "role": "staff",
        "branch_ids": [warehouse["branch_id"]],
        "warehouse_ids": [warehouse["id"]],
    }), 201)
    section = give_section(api, employee["id"], ["inventory.product.view"])
    token = api.post("/auth/login", data={"username": "issue-clerk", "password": "issue-clerk-password-123"}).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    payload = {"branch_id": warehouse["branch_id"], "warehouse_id": warehouse["id"], "product_id": product["id"], "quantity": 1}
    assert api.post("/outgoing-stock", json=payload, headers=headers).status_code == 403
    assert api.get("/outgoing-stock", headers=headers).status_code == 403

    ok(api.put(f"/access-sections/{section['id']}/permissions", json={
        "permission_codes": ["inventory.product.view", "inventory.product.outgoing_stock"],
    }))
    assert api.get(f"/products/{product['id']}/stock", headers=headers).status_code == 200
    saved = api.post("/outgoing-stock", json=payload, headers=headers)
    assert saved.status_code == 201, saved.text
    listed = api.get("/outgoing-stock", headers=headers)
    assert listed.status_code == 200, listed.text
    assert listed.json()[0]["reference"] == saved.json()["reference"]
    assert by_wh(api, product["id"]) == {warehouse["id"]: 1}


def test_incoming_stock_rejects_invalid_location_or_quantity(api):
    main, _ = make_warehouses(api)
    product = make_product(api, "GIFT-02", 0, main["id"])
    branches = {branch["id"]: branch for branch in ok(api.get("/company/branches"))}
    other_branch = ok(api.post("/company/branches", json={"name": "Other branch", "code": "OTHER"}), 201)
    payload = {"product_id": product["id"], "quantity": 1, "branch_id": branches[main["branch_id"]]["id"], "warehouse_id": main["id"]}
    assert api.post("/incoming-stock", json={**payload, "quantity": 0.5}).status_code == 422
    assert api.post("/incoming-stock", json={**payload, "branch_id": other_branch["id"]}).status_code == 422
    assert api.post("/incoming-stock", json={**payload, "product_id": 999999}).status_code == 422
    assert by_wh(api, product["id"]) == {}


def test_incoming_stock_preserves_quality_and_serial_tracking(api):
    from os import environ

    warehouse, _ = make_warehouses(api)
    gated = make_product(api, "GIFT-QC", 0, warehouse["id"], qc_required=True)
    serial_product = make_product(api, "GIFT-SERIAL", 0, warehouse["id"], serial_tracking=True)
    branches = {branch["id"]: branch for branch in ok(api.get("/company/branches"))}
    branch_id = branches[warehouse["branch_id"]]["id"]

    environ["PO_QC_GATE"] = "1"
    try:
        pending = ok(api.post("/incoming-stock", json={"branch_id": branch_id, "warehouse_id": warehouse["id"], "product_id": gated["id"], "quantity": 2}), 201)
    finally:
        environ.pop("PO_QC_GATE", None)
    assert pending["qc_pending"] is True
    lot = api.get("/lots", params={"product_id": gated["id"]}).json()[0]
    assert lot["reference"] == pending["reference"] and lot["qc_status"] == "pending"

    missing_serials = api.post("/incoming-stock", json={"branch_id": branch_id, "warehouse_id": warehouse["id"], "product_id": serial_product["id"], "quantity": 2})
    assert missing_serials.status_code == 422
    added = ok(api.post("/incoming-stock", json={"branch_id": branch_id, "warehouse_id": warehouse["id"], "product_id": serial_product["id"], "quantity": 2, "serials": ["gift-sn-1", "gift-sn-2"]}), 201)
    assert added["quantity"] == 2
    serials = api.get(f"/products/{serial_product['id']}/serials", params={"warehouse_id": warehouse["id"]}).json()
    assert {row["serial"] for row in serials} == {"gift-sn-1", "gift-sn-2"}


def test_sales_can_only_take_what_the_warehouse_holds(api):
    w1, w2 = make_warehouses(api)
    p = make_product(api, "A", 10, w1["id"])
    cust = ok(api.post("/customers", json={"name": "C"}), 201)
    order = ok(api.post("/sales-orders", json={"customer_id": cust["id"], "warehouse_id": w2["id"], "items": [{"product_id": p["id"], "quantity": 1, "unit_price": "10"}]}), 201)
    r = api.post(f"/sales-orders/{order['id']}/confirm")
    assert r.status_code == 409 and "Shop" in r.text, r.text  # 10 in total, but none of it in this warehouse
    assert total(api, p["id"]) == 10


def test_price_quotation_checkout_records_payment_and_deducts_stock(api):
    warehouse, _ = make_warehouses(api)
    product = make_product(api, "QUOTE-A", 8, warehouse["id"])
    customer = ok(api.post("/customers", json={"name": "Quotation Customer"}), 201)

    receipt = ok(api.post("/pos/checkout", json={
        "customer_id": customer["id"],
        "warehouse_id": warehouse["id"],
        "items": [{"product_id": product["id"], "quantity": 3, "unit_price": "12.50"}],
        "amount_paid": "20.00",
        "method": "cash",
        "notes": "Quotation-style sale",
    }), 201)

    order = ok(api.get(f"/sales-orders/{receipt['order_id']}"))
    assert order["status"] == "confirmed"
    assert receipt["total"] == "37.50"
    assert receipt["paid"] == "20.00"
    assert receipt["balance_due"] == "17.50"
    assert total(api, product["id"]) == 5
    payments = ok(api.get("/payments?kind=receipt"))
    assert any(p["customer_id"] == customer["id"] and p["amount"] == "20.00" for p in payments)

    quotation = api.get(f"/sales-orders/{receipt['order_id']}/quotation.pdf")
    assert quotation.status_code == 200, quotation.text
    assert quotation.headers["content-type"].startswith("application/pdf")
    assert "quotation-SO-" in quotation.headers["content-disposition"]


def approve_and_receive(c, transfer_id: int):
    """الموافقة تنقل البضاعة إلى المخزن العابر — الاستلام يكملها إلى مخزن الهدف."""
    t = ok(c.post(f"/stock-transfers/{transfer_id}/approve"))
    assert t["status"] == "in_transit"
    return ok(c.post(f"/stock-transfers/{transfer_id}/receive"))


def test_transfer_moves_stock_between_warehouses_and_keeps_the_total(api):
    w1, w2 = make_warehouses(api)
    p = make_product(api, "A", 10, w1["id"])
    t = ok(api.post("/stock-transfers", json={"from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"], "notes": "restock shop",
                                              "items": [{"product_id": p["id"], "quantity": 3}, {"product_id": p["id"], "quantity": 1}]}), 201)
    t = approve_and_receive(api, t["id"])  # اعتماد → عابر → استلام يكمل الحركة
    assert t["status"] == "completed"
    assert [(i["product_id"], i["quantity"]) for i in t["items"]] == [(p["id"], 4)]  # duplicate lines merged
    assert t["from_warehouse_name"] == "Main" and t["to_warehouse_name"] == "Shop"
    transit_id = [w["id"] for w in ok(api.get("/warehouses")) if w.get("is_transit")][0]
    assert by_wh(api, p["id"]) == {w1["id"]: 6, w2["id"]: 4} and total(api, p["id"]) == 10
    moves = ok(api.get(f"/products/{p['id']}/movements"))
    assert {(m["reason"], m["change"], m["warehouse_id"], m["reference"]) for m in moves if m["reason"].startswith("transfer")} == {
        ("transfer_out", -4, w1["id"], f"TR-{t['id']}"), ("transfer_in_transit", 4, transit_id, f"TR-{t['id']}"),
        ("transfer_receipt", -4, transit_id, f"TR-{t['id']}"), ("transfer_in", 4, w2["id"], f"TR-{t['id']}"),
    }
    assert ok(api.get(f"/stock-transfers/{t['id']}"))["notes"] == "restock shop"
    assert len(ok(api.get(f"/stock-transfers?warehouse_id={w2['id']}"))) == 1
    pdf = api.get(f"/stock-transfers/{t['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"


def test_transfer_validation_is_all_or_nothing(api):
    w1, w2 = make_warehouses(api)
    a, b = make_product(api, "A", 5, w1["id"]), make_product(api, "B", 1, w1["id"])
    base = {"from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"]}
    ok(api.post("/stock-transfers", json={**base, "to_warehouse_id": w1["id"], "items": [{"product_id": a["id"], "quantity": 1}]}), 422)
    ok(api.post("/stock-transfers", json={**base, "to_warehouse_id": 999, "items": [{"product_id": a["id"], "quantity": 1}]}), 422)
    ok(api.post("/stock-transfers", json={**base, "items": [{"product_id": 999, "quantity": 1}]}), 422)
    ok(api.post("/stock-transfers", json={**base, "items": [{"product_id": a["id"], "quantity": 0}]}), 422)
    ok(api.post("/stock-transfers", json={**base, "items": []}), 422)
    r = api.post("/stock-transfers", json={**base, "items": [{"product_id": a["id"], "quantity": 2}, {"product_id": b["id"], "quantity": 2}]})
    assert r.status_code == 409 and "Item B" in r.text, r.text
    assert by_wh(api, a["id"]) == {w1["id"]: 5} and by_wh(api, b["id"]) == {w1["id"]: 1}  # nothing moved
    assert ok(api.get("/stock-transfers")) == []
    ok(api.get("/stock-transfers/999"), 404)


def test_purchase_credit_invoice_is_received_immediately_and_remains_unpaid(api):
    warehouse, _ = make_warehouses(api)
    product = make_product(api, "CREDIT-A", 0, warehouse["id"])
    supplier = ok(api.post("/suppliers", json={"name": "Credit Supplier"}), 201)

    purchase = ok(api.post("/purchase-orders", json={
        "supplier_id": supplier["id"],
        "warehouse_id": warehouse["id"],
        "payment_mode": "credit",
        "items": [{"product_id": product["id"], "quantity": 4, "unit_cost": "6.25"}],
    }), 201)

    assert purchase["status"] == "received"
    assert purchase["payment_status"] == "unpaid"
    assert purchase["paid_amount"] == "0.00"
    assert purchase["balance_due"] == "28.50"
    assert by_wh(api, product["id"]) == {warehouse["id"]: 4}
    assert ok(api.get("/payments?supplier_id=%d" % supplier["id"])) == []


def test_purchase_invoice_can_disable_vat(api):
    warehouse, _ = make_warehouses(api)
    product = make_product(api, "NO-VAT-A", 0, warehouse["id"])
    supplier = ok(api.post("/suppliers", json={"name": "No VAT Supplier"}), 201)

    purchase = ok(api.post("/purchase-orders", json={
        "supplier_id": supplier["id"],
        "warehouse_id": warehouse["id"],
        "payment_mode": "credit",
        "discount_mode": "amount",
        "discount_value": "5",
        "tax_rate": "0",
        "items": [{"product_id": product["id"], "quantity": 2, "unit_cost": "20"}],
    }), 201)

    assert purchase["status"] == "received"
    assert purchase["total_amount"] == "35.00"
    assert purchase["balance_due"] == "35.00"
    assert by_wh(api, product["id"]) == {warehouse["id"]: 2}


def test_purchase_cash_invoice_is_received_and_paid_immediately(api):
    w1, w2 = make_warehouses(api)
    p = make_product(api, "A", 0, w1["id"])
    sup = ok(api.post("/suppliers", json={"name": "S"}), 201)
    safe = ok(api.post("/safes", json={"name": "Purchase Cash", "branch_id": w2["branch_id"]}), 201)
    po = ok(api.post("/purchase-orders", json={"supplier_id": sup["id"], "warehouse_id": w2["id"], "payment_mode": "cash", "safe_id": safe["id"], "items": [{"product_id": p["id"], "quantity": 8, "unit_cost": "4"}]}), 201)
    assert po["status"] == "received"
    assert po["payment_status"] == "paid"
    assert po["paid_amount"] == "36.48"
    assert by_wh(api, p["id"]) == {w2["id"]: 8}  # received where the order says, immediately on creation
    assert {r["warehouse_id"]: r["quantity"] for r in ok(api.get(f"/products/{p['id']}/stock"))} == {w2["id"]: 8}
    payments = ok(api.get("/payments?supplier_id=%d" % sup["id"]))
    assert len(payments) == 1 and payments[0]["amount"] == "36.48" and payments[0]["safe_id"] == safe["id"]
    line = ok(api.get(f"/purchase-orders/{po['id']}"))["items"][0]["id"]
    ok(api.post("/purchase-returns", json={"order_id": po["id"], "items": [{"order_item_id": line, "quantity": 3}]}), 201)
    assert by_wh(api, p["id"]) == {w2["id"]: 5}
    ok(api.post(f"/products/{p['id']}/adjust-stock", json={"reason_id": _reason_id(api), "change": 2, "warehouse_id": w1["id"]}))
    ok(api.post(f"/products/{p['id']}/adjust-stock", json={"reason_id": _reason_id(api), "change": -3}), 409)  # default is the product's warehouse (Main): only 2 there
    ok(api.post(f"/products/{p['id']}/adjust-stock", json={"reason_id": _reason_id(api), "change": -2, "warehouse_id": w2["id"]}))
    assert by_wh(api, p["id"]) == {w1["id"]: 2, w2["id"]: 3} and total(api, p["id"]) == 5


def test_stocktake_counts_one_warehouse_and_adjusts_only_it(api):
    w1, w2 = make_warehouses(api)
    p = make_product(api, "A", 10, w1["id"])
    ok(api.post("/stock-transfers", json={"from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"], "items": [{"product_id": p["id"], "quantity": 4}]}), 201)
    _ts = ok(api.get("/stock-transfers?status=pending"))[0]
    approve_and_receive(api, _ts["id"])
    ok(api.post("/stocktakes", json={}), 422)  # a count needs a warehouse now
    st = ok(api.post("/stocktakes", json={"warehouse_id": w2["id"]}), 201)
    sheet = ok(api.get(f"/stocktakes/{st['id']}"))["lines"]
    assert [(l["product_id"], l["system_qty"]) for l in sheet] == [(p["id"], 4)]  # the shop's quantity, not the total
    ok(api.put(f"/stocktakes/{st['id']}/counts", json={"counts": [{"product_id": p["id"], "counted_qty": 3}]}))
    ok(api.post(f"/stocktakes/{st['id']}/submit"))
    ok(api.post(f"/stocktakes/{st['id']}/apply"))
    assert by_wh(api, p["id"]) == {w1["id"]: 6, w2["id"]: 3} and total(api, p["id"]) == 9


def test_staff_only_see_and_move_stock_of_their_own_warehouses(api):
    w1, w2 = make_warehouses(api)
    p = make_product(api, "A", 10, w1["id"])
    ok(api.post("/stock-transfers", json={"from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"], "items": [{"product_id": p["id"], "quantity": 4}]}), 201)
    _ts = ok(api.get("/stock-transfers?status=pending"))[0]
    approve_and_receive(api, _ts["id"])
    me = ok(api.get("/auth/me"))
    branch = ok(api.get("/warehouses"))[0]["branch_id"]
    ok(api.post("/company/employees", json={"username": "clerk", "password": "clerk-password-123", "role": "staff", "warehouse_ids": [w2["id"]]}), 201)
    clerk_id = ok(api.get("/auth/users"))[0]["id"] if ok(api.get("/auth/users"))[0]["username"] == "clerk" else [u for u in ok(api.get("/auth/users")) if u["username"] == "clerk"][0]["id"]
    give_section(api, clerk_id, ["inventory.product.view", "inventory.product.stock", "inventory.transfer.view", "inventory.transfer.create"])
    tok = ok(api.post("/auth/login", data={"username": "clerk", "password": "clerk-password-123"}))["access_token"]
    staff = TestClient(app, headers={"Authorization": f"Bearer {tok}"})
    assert by_wh(staff, p["id"]) == {w2["id"]: 4}  # the Main warehouse row is not theirs to see
    assert len(ok(staff.get("/stock-transfers"))) == 1  # but the transfer into their warehouse is
    r = staff.post("/stock-transfers", json={"from_warehouse_id": w2["id"], "to_warehouse_id": w1["id"], "items": [{"product_id": p["id"], "quantity": 1}]})
    assert r.status_code == 422, r.text  # cannot send to a warehouse they have no access to
    assert by_wh(api, p["id"]) == {w1["id"]: 6, w2["id"]: 4}
    del me, branch


def test_products_min_qty_filter_hides_zero_stock_rows(api):
    """أرصدة المخازن: min_qty=1 مع stock_warehouse_id يعرض المتوفر فقط — أصناف الرصيد الصفري وأصناف المخازن الأخرى تختفي."""
    w1, w2 = make_warehouses(api)
    make_product(api, "SKU-FULL", 10, w1["id"])
    make_product(api, "SKU-ONE", 1, w1["id"])
    make_product(api, "SKU-ZERO", 0, w1["id"])
    make_product(api, "SKU-OTHER", 5, w2["id"])
    rows = ok(api.get(f"/products?stock_warehouse_id={w1['id']}&min_qty=1&limit=1000")
              )
    got = {r["sku"]: r["warehouse_quantity"] for r in rows}
    assert set(got) == {"SKU-FULL", "SKU-ONE"}, got
    assert got["SKU-FULL"] == 10 and got["SKU-ONE"] == 1
    rows_all = ok(api.get(f"/products?stock_warehouse_id={w1['id']}&limit=1000"))
    assert len(rows_all) == 4  # بدون الفلتر يبقى السلوك القديم: كل الأصناف النشطة (ومعها رصيد مخزن آخر = 0)
    # رؤوس الإجماليات تخص المجموعة المصفّاة كاملة لا الصفحة: 10+1 قطعة، التكلفة والبيع بسعر الصنف (5/10)
    r = api.get(f"/products?stock_warehouse_id={w1['id']}&min_qty=1&limit=1")
    assert float(r.headers["x-stock-qty"]) == 11.0
    assert float(r.headers["x-stock-cost-value"]) == 55.0
    assert float(r.headers["x-stock-sale-value"]) == 110.0
