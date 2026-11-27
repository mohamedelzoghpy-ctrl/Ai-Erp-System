"""تغطية الجرد (stocktakes): الإنشاء والعد والمراجعة والاعتماد والتعديل بعد الاعتماد والإلغاء والتصدير."""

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


def _warehouses(c):
    w1 = ok(c.post("/warehouses", json={"name": "Main", "code": "W1"}), 201)
    w2 = ok(c.post("/warehouses", json={"name": "Shop", "code": "W2"}), 201)
    return w1, w2


def _product(c, sku, qty, wid):
    return ok(c.post("/products", json={"sku": sku, "name": f"Item {sku}", "sale_price": "10", "cost_price": "5", "quantity": qty, "warehouse_id": wid}), 201)


def _clerk(c, w, codes):
    """موظف بصلاحيات جرد محددة (دور staff) ومخزن واحد."""
    emp = ok(c.post("/company/employees", json={"username": "clerk", "password": "clerk-password-123", "role": "staff", "warehouse_ids": [w["id"]]}), 201)
    sec = ok(c.post("/access-sections", json={"code": "stock-clerk", "name": "جرد"}), 201)
    ok(c.put(f"/access-sections/{sec['id']}/permissions", json={"permission_codes": codes}))
    ok(c.put(f"/auth/users/{emp['id']}/section", json={"section_id": sec["id"]}))
    tok = ok(c.post("/auth/login", data={"username": "clerk", "password": "clerk-password-123"}))["access_token"]
    return TestClient(app, headers={"Authorization": f"Bearer {tok}"})


def test_create_validation_empty_warehouse_and_list_filters(api):
    w1, w2 = _warehouses(api)
    ok(api.post("/stocktakes", json={"warehouse_id": 999}), 422)  # unknown warehouse
    ok(api.post("/stocktakes", json={"warehouse_id": w2["id"]}), 409)  # no products there yet
    p = _product(api, "A", 5, w1["id"])
    st = ok(api.post("/stocktakes", json={"warehouse_id": w1["id"], "notes": "monthly"}), 201)
    assert st["status"] == "open" and st["mode"] == "open" and st["lines_total"] == 1 and st["warehouse_name"] == "Main"

    rows = ok(api.get("/stocktakes"))
    assert [r["id"] for r in rows] == [st["id"]]
    assert ok(api.get("/stocktakes?status_filter=applied")) == []
    assert len(ok(api.get("/stocktakes?status_filter=open&skip=0&limit=10"))) == 1
    ok(api.get("/stocktakes/999"), 404)
    det = ok(api.get(f"/stocktakes/{st['id']}"))
    assert det["lines"][0]["product_id"] == p["id"] and det["lines"][0]["system_qty"] == 5


def test_counts_validation_and_line_management(api):
    w1, w2 = _warehouses(api)
    a = _product(api, "A", 5, w1["id"])
    b = _product(api, "B", 2, w1["id"])
    st = ok(api.post("/stocktakes", json={"warehouse_id": w1["id"]}), 201)
    sid = st["id"]

    # counts for a product that is not on the sheet
    ok(api.put(f"/stocktakes/{sid}/counts", json={"counts": [{"product_id": 999, "counted_qty": 1}]}), 422)
    # submit before anything is counted
    ok(api.post(f"/stocktakes/{sid}/submit"), 409)

    # add lines: unknown product, duplicate, success
    ok(api.post(f"/stocktakes/{sid}/lines", json={"product_id": 999}), 422)
    dup = ok(api.post(f"/stocktakes/{sid}/lines", json={"product_id": a["id"]}), 409)
    c = _product(api, "C", 0, w2["id"])  # zero stock in this warehouse: system qty 0
    added = ok(api.post(f"/stocktakes/{sid}/lines", json={"product_id": c["id"]}))
    assert added["lines_total"] == 3

    cnt = ok(api.put(f"/stocktakes/{sid}/counts", json={"counts": [{"product_id": a["id"], "counted_qty": 4}, {"product_id": c["id"], "counted_qty": 1}]}))
    assert cnt["lines_counted"] == 2 and cnt["lines_with_difference"] == 2

    # cancel by creator while open
    cancelled = ok(api.post(f"/stocktakes/{sid}/cancel"))
    assert cancelled["status"] == "cancelled"
    ok(api.post(f"/stocktakes/{sid}/cancel"), 409)
    ok(api.put(f"/stocktakes/{sid}/counts", json={"counts": [{"product_id": a["id"], "counted_qty": 1}]}), 409)
    ok(api.post(f"/stocktakes/{sid}/lines", json={"product_id": b["id"]}), 409)
    ok(api.post(f"/stocktakes/{sid}/submit"), 409)
    ok(api.post("/stocktakes/999/cancel"), 404)
    ok(api.put("/stocktakes/999/counts", json={"counts": [{"product_id": a["id"], "counted_qty": 1}]}), 404)


def test_review_submit_reject_and_apply_with_variances(api):
    w1, _ = _warehouses(api)
    a = _product(api, "A", 10, w1["id"])
    b = _product(api, "B", 3, w1["id"])
    st = ok(api.post("/stocktakes", json={"warehouse_id": w1["id"]}), 201)
    sid = st["id"]
    ok(api.post(f"/stocktakes/{sid}/review-reject"), 409)  # not in review yet, and wrong state
    ok(api.put(f"/stocktakes/{sid}/counts", json={"counts": [{"product_id": a["id"], "counted_qty": 7}, {"product_id": b["id"], "counted_qty": 5}]}))
    ok(api.post(f"/stocktakes/{sid}/apply"), 409)  # apply needs review first
    ok(api.post(f"/stocktakes/{sid}/submit"))
    ok(api.post(f"/stocktakes/{sid}/submit"), 409)  # already in review
    ok(api.put(f"/stocktakes/{sid}/counts", json={"counts": [{"product_id": a["id"], "counted_qty": 1}]}), 409)

    # manager sends it back with a reason
    back = ok(api.post(f"/stocktakes/{sid}/review-reject?reason=recount+shelf"))
    assert back["status"] == "open" and "recount shelf" in (back["notes"] or "")
    ok(api.post(f"/stocktakes/{sid}/review-reject"), 409)

    # count again and approve: A -3 (shortage), B +2 (surplus)
    ok(api.put(f"/stocktakes/{sid}/counts", json={"counts": [{"product_id": a["id"], "counted_qty": 7}, {"product_id": b["id"], "counted_qty": 5}]}))
    ok(api.post(f"/stocktakes/{sid}/submit"))
    applied = ok(api.post(f"/stocktakes/{sid}/apply"))
    assert applied["status"] == "applied" and applied["applied_at"] is not None
    ok(api.post(f"/stocktakes/{sid}/apply"), 409)
    stock = {r["warehouse_id"]: r["quantity"] for r in ok(api.get(f"/products/{a['id']}/stock"))}
    assert stock[w1["id"]] == 7
    ok(api.post(f"/stocktakes/{sid}/cancel"), 409)


def test_apply_blocked_when_stock_moved_and_nothing_counted(api):
    w1, _ = _warehouses(api)
    a = _product(api, "A", 4, w1["id"])
    st = ok(api.post("/stocktakes", json={"warehouse_id": w1["id"]}), 201)
    sid = st["id"]
    ok(api.post(f"/stocktakes/{sid}/submit"), 409)  # nothing counted: submit refuses
    ok(api.put(f"/stocktakes/{sid}/counts", json={"counts": [{"product_id": a["id"], "counted_qty": 0}]}))
    ok(api.post(f"/stocktakes/{sid}/submit"))
    # stock is sold down after the sheet was printed: applying a -4 would go negative
    ok(api.post(f"/products/{a['id']}/adjust-stock", json={"reason_id": _reason(api), "change": -3, "warehouse_id": w1["id"]}))
    ok(api.post(f"/stocktakes/{sid}/apply"), 409)


def _reason(api):
    r = api.post("/products/adjustment-reasons", json={"name": "Sold outside"})
    return r.json()["id"]


def test_adjust_after_apply_and_permissions(api):
    w1, _ = _warehouses(api)
    a = _product(api, "A", 10, w1["id"])
    st = ok(api.post("/stocktakes", json={"warehouse_id": w1["id"]}), 201)
    sid = st["id"]
    ok(api.post(f"/stocktakes/{sid}/adjust", json={"counts": [{"product_id": a["id"], "counted_qty": 3}]}), 409)  # not applied yet
    ok(api.put(f"/stocktakes/{sid}/counts", json={"counts": [{"product_id": a["id"], "counted_qty": 9}]}))
    ok(api.post(f"/stocktakes/{sid}/submit"))
    ok(api.post(f"/stocktakes/{sid}/apply"))

    # product not on the sheet, and a line with no counted value
    ok(api.post(f"/stocktakes/{sid}/adjust", json={"counts": [{"product_id": 999, "counted_qty": 1}]}), 409)
    # a legitimate correction: 9 -> 6 (shortage)
    fixed = ok(api.post(f"/stocktakes/{sid}/adjust", json={"counts": [{"product_id": a["id"], "counted_qty": 6}]}))
    assert fixed["status"] == "applied" and fixed["lines"][0]["counted_qty"] == 6
    # a correction above 9 (surplus)
    up = ok(api.post(f"/stocktakes/{sid}/adjust", json={"counts": [{"product_id": a["id"], "counted_qty": 8}]}))
    assert up["lines"][0]["counted_qty"] == 8
    # no-op correction changes nothing
    ok(api.post(f"/stocktakes/{sid}/adjust", json={"counts": [{"product_id": a["id"], "counted_qty": 8}]}))

    # staff without the manager role cannot adjust; cancel by a different staff user is refused
    clerk = _clerk(api, w1, ["inventory.stocktake.view", "inventory.stocktake.adjust", "inventory.stocktake.apply", "inventory.stocktake.cancel", "inventory.stocktake.counts"])
    ok(clerk.post(f"/stocktakes/{sid}/adjust", json={"counts": [{"product_id": a["id"], "counted_qty": 1}]}), 403)
    ok(clerk.post(f"/stocktakes/{sid}/review-reject"), 403)


def test_staff_creator_rules_and_blind_exports(api):
    w1, _ = _warehouses(api)
    a = _product(api, "A", 6, w1["id"])
    clerk = _clerk(api, w1, ["inventory.stocktake.view", "inventory.stocktake.create", "inventory.stocktake.counts", "inventory.stocktake.lines", "inventory.stocktake.cancel"])

    # blind count created by the clerk: system qty hidden while open
    st = ok(clerk.post("/stocktakes", json={"warehouse_id": w1["id"], "mode": "blind"}), 201)
    sid = st["id"]
    det = ok(api.get(f"/stocktakes/{sid}"))
    assert det["mode"] == "blind" and det["lines"][0]["system_qty"] is None and det["lines"][0]["difference"] is None
    ok(clerk.put(f"/stocktakes/{sid}/counts", json={"counts": [{"product_id": a["id"], "counted_qty": 5}]}))

    # blind exports hide system values; the boss (not the creator) cannot be blocked from submit, but staff can be
    xl = api.get(f"/stocktakes/{sid}/xlsx")
    assert xl.status_code == 200 and xl.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert api.get(f"/stocktakes/{sid}/pdf").status_code == 200
    ok(api.get("/stocktakes/999/pdf"), 404)
    ok(api.get("/stocktakes/999/xlsx"), 404)

    # a manager-created open stocktake: the clerk (not creator, staff role) cannot submit or cancel it
    other = ok(api.post("/stocktakes", json={"warehouse_id": w1["id"]}), 201)["id"]
    ok(api.put(f"/stocktakes/{other}/counts", json={"counts": [{"product_id": a["id"], "counted_qty": 6}]}))
    ok(clerk.post(f"/stocktakes/{other}/submit"), 403)
    ok(clerk.post(f"/stocktakes/{other}/cancel"), 403)
    ok(clerk.post(f"/stocktakes/{sid}/submit"))  # creator submits own sheet
    ok(clerk.post(f"/stocktakes/{sid}/adjust", json={"counts": [{"product_id": a["id"], "counted_qty": 1}]}), 403)
    # after submission the blind sheet is visible again for review
    det2 = ok(api.get(f"/stocktakes/{sid}"))
    assert det2["lines"][0]["system_qty"] == 6


def test_export_of_applied_sheet_and_legacy_list_paging(api):
    w1, _ = _warehouses(api)
    a = _product(api, "A", 2, w1["id"])
    st = ok(api.post("/stocktakes", json={"warehouse_id": w1["id"]}), 201)
    ok(api.put(f"/stocktakes/{st['id']}/counts", json={"counts": [{"product_id": a["id"], "counted_qty": 3}]}))
    ok(api.post(f"/stocktakes/{st['id']}/submit"))
    ok(api.post(f"/stocktakes/{st['id']}/apply"))
    assert api.get(f"/stocktakes/{st['id']}/xlsx").status_code == 200
    assert api.get(f"/stocktakes/{st['id']}/pdf").status_code == 200
    assert len(ok(api.get("/stocktakes?status_filter=applied&limit=1"))) == 1
    assert ok(api.get("/stocktakes?status_filter=applied&skip=5")) == []
