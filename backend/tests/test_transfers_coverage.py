"""تغطية تحويلات المخزون: العداد المعلّق، الفلاتر، الرفض، الإلغاء في الطريق، التعديل، والحذف."""

from tests.test_warehouse_stock import api, approve_and_receive, make_product, make_warehouses, ok  # noqa: F401


def _transfer(c, w1, w2, pid, qty=2):
    return ok(c.post("/stock-transfers", json={
        "from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"],
        "items": [{"product_id": pid, "quantity": qty}],
    }), 201)


def test_pending_count_filters_and_missing_paths(api):
    w1, w2 = make_warehouses(api)
    p = make_product(api, "TRF", 20, w1["id"])
    t1 = _transfer(api, w1, w2, p["id"])
    t2 = _transfer(api, w1, w2, p["id"])
    assert ok(api.get("/stock-transfers/pending-count")) == {"count": 2}
    assert len(ok(api.get(f"/stock-transfers?warehouse_id={w1['id']}"))) == 2
    assert len(ok(api.get("/stock-transfers?status=pending"))) == 2
    assert ok(api.get("/stock-transfers?status=approved")) == []

    # الحالات غير الصالحة لكل إجراء
    ok(api.post(f"/stock-transfers/{t1['id']}/receive"), 409)  # لم يُعتمد بعد
    ok(api.post("/stock-transfers/999999/approve"), 404)
    ok(api.post("/stock-transfers/999999/reject"), 404)
    ok(api.post("/stock-transfers/999999/cancel"), 404)
    ok(api.post("/stock-transfers/999999/receive"), 404)
    ok(api.put("/stock-transfers/999999/edit", json={
        "from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"], "items": [{"product_id": p["id"], "quantity": 1}]}), 404)
    ok(api.delete("/stock-transfers/999999"), 404)

    # رفض ثم إعادة رفض وإعتماد
    rej = ok(api.post(f"/stock-transfers/{t2['id']}/reject?reason=ليس+الآن"))
    assert rej["status"] == "rejected"
    ok(api.post(f"/stock-transfers/{t2['id']}/reject"), 409)
    ok(api.post(f"/stock-transfers/{t2['id']}/approve"), 409)
    assert ok(api.get("/stock-transfers/pending-count")) == {"count": 1}


def test_edit_cancel_and_delete_lifecycle(api):
    w1, w2 = make_warehouses(api)
    p = make_product(api, "LCY", 30, w1["id"])
    t = _transfer(api, w1, w2, p["id"], qty=4)

    # التعديل مسموح فقط للتحويل في الطريق أو المكتمل
    edit = {"from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"], "items": [{"product_id": p["id"], "quantity": 3}]}
    ok(api.put(f"/stock-transfers/{t['id']}/edit", json=edit), 409)
    ok(api.post(f"/stock-transfers/{t['id']}/approve"))
    edited = ok(api.put(f"/stock-transfers/{t['id']}/edit", json=edit))
    assert edited["status"] != "pending"

    # حذف تحويل معلّق
    ok(api.delete(f"/stock-transfers/{t['id']}"), 204)
    ok(api.get(f"/stock-transfers/{t['id']}"), 404)

    # تحويل مكتمل: يُعدّل، ولا يُلغى في الطريق، ويُحذف عكسياً للمدير
    t2 = _transfer(api, w1, w2, p["id"], qty=2)
    approve_and_receive(api, t2["id"])
    ok(api.put(f"/stock-transfers/{t2['id']}/edit", json={
        "from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"], "items": [{"product_id": p["id"], "quantity": 1}]}))
    ok(api.post(f"/stock-transfers/{t2['id']}/cancel"), 409)
    ok(api.delete(f"/stock-transfers/{t2['id']}"), 204)


def test_cancel_in_transit_returns_remaining_stock(api):
    w1, w2 = make_warehouses(api)
    p = make_product(api, "CNL", 20, w1["id"])
    t = _transfer(api, w1, w2, p["id"], qty=5)
    ok(api.post(f"/stock-transfers/{t['id']}/approve"))
    canc = ok(api.post(f"/stock-transfers/{t['id']}/cancel"))
    assert canc["status"] in ("cancelled", "canceled")
    # المخزون لم يخرج نهائياً: يعود للمصدر
    stock = {r["warehouse_id"]: r["quantity"] for r in ok(api.get(f"/products/{p['id']}/stock"))}
    assert float(stock[w1["id"]]) == 20
