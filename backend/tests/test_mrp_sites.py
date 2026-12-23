from tests.test_mfg_upgrades import api, make_product, make_warehouse, make_bom, ok  # noqa: F401


def setup(c):
    a,b,d = [make_warehouse(c,n,n)["id"] for n in ("A","B","D")]
    customer = ok(c.post("/customers",json={"name":"Buyer"}),201)
    def sell(w,p,n):
        return ok(c.post("/sales-orders",json={"customer_id":customer["id"],"warehouse_id":w,
                  "items":[{"product_id":p,"quantity":n,"unit_price":20}]}),201)
    return a,b,d,sell


def report(c, **params):
    return ok(c.get("/mrp",params={"demand":"draft",**params}))["rows"]


def test_mrp_transfer_cannot_consume_source_demand_or_allocate_twice(api):
    a,b,d,sell = setup(api)
    p = make_product(api,"Parts",quantity=10,warehouse_id=b)["id"]
    sell(a,p,10)
    row, = report(api)
    assert row["action"] == "transfer" and row["on_hand"] == 0 and row["company_stock"] == 10
    assert row["transfers"] == [{"warehouse_id":b,"warehouse_name":"B","quantity":10}]
    sell(b,p,4)
    sell(d,p,5)
    rows = report(api)
    assert sum(t["quantity"] for r in rows for t in r["transfers"]) == 6
    assert sum(r["suggested_qty"] for r in rows) == 9
    assert ok(api.get(f"/products/{p}"))["quantity"] == 10


def test_mrp_partial_and_draft_supply_are_site_specific(api):
    a,b,_,sell = setup(api)
    p = make_product(api,"Sheet")["id"]
    sell(a,p,10)
    sell(b,p,5)
    supplier = ok(api.post("/suppliers",json={"name":"Mill"}),201)
    po = ok(api.post("/purchase-orders",json={"supplier_id":supplier["id"],"warehouse_id":a,
        "payment_mode":"credit","auto_receive":False,"items":[{"product_id":p,"quantity":10,"unit_cost":"5"}]}),201)
    def by_site(**params):
        return {r["warehouse_id"]:r for r in report(api,**params)}
    assert by_site()[a]["draft_purchases"] == 10 and by_site()[a]["net"] == 10
    assert by_site(include_draft_purchases=True)[a]["net"] == 0
    url = f"/purchase-orders/{po['id']}/receive-partial"
    ok(api.post(url,json={"items":[{"product_id":p,"quantity":4}]}))
    rows = by_site()
    assert rows[a]["incoming"] == rows[a]["incoming_used"] == 6
    assert rows[a]["on_hand"] == 4 and rows[a]["net"] == 0 and rows[b]["net"] == 5
    ok(api.post(url,json={"items":[{"product_id":p,"quantity":6}]}))
    assert by_site()[a]["incoming"] == 0 and by_site()[a]["on_hand"] == 10


def test_mrp_transfer_before_explosion_and_source_component_protection(api):
    a,b,_,sell = setup(api)
    raw = make_product(api,"Raw",warehouse_id=b,quantity=9)["id"]
    fin = make_product(api,"Fin",warehouse_id=b,quantity=2)["id"]
    make_bom(api,fin,[{"component_id":raw,"qty_per_output":2}])
    sell(a,fin,5)
    sell(b,raw,5)
    rows = report(api)
    assert sum(r["suggested_qty"] for r in rows if r["product_id"] == fin) == 3
    part = next(r for r in rows if r["level"] == 1)
    assert part["gross"] == 6 and part["transfers"][0]["quantity"] == 4 and part["net"] == 2


def test_mrp_protects_transfer_reservations_and_safety(api):
    a,b,d,sell = setup(api)
    p = make_product(api,"Reserved",warehouse_id=b,quantity=20,reorder_level=3)["id"]
    sell(a,p,10)
    ok(api.post("/stock-transfers",json={"from_warehouse_id":b,"to_warehouse_id":d,
        "items":[{"product_id":p,"quantity":8}]}),201)
    row, = report(api,include_safety=True)
    assert row["gross"] == row["local_shortage"] == 13
    assert row["transfers"][0]["quantity"] == 9 and row["net"] == 4


def test_schedule_pool_orders_before_pagination(api):
    from tests.test_mfg_upgrades import make_order, setup_cycle
    w,_,p,_ = setup_cycle(api)
    urgent = make_order(api,p["id"],1,w["id"],w["id"],priority=1)
    other = make_order(api,p["id"],1,w["id"],w["id"],priority=5)
    url = "/production-orders?scheduled=false&schedulable=true&sort=priority&limit=1"
    page = api.get(url)
    assert page.headers["X-Total-Count"] == "2"
    assert ok(page)[0]["id"] == urgent["id"]
    assert ok(api.get(url+"&skip=1"))[0]["id"] == other["id"]
