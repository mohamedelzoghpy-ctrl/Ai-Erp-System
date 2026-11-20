"""اختبارات المرحلة 1 تكملة — backflush وإرجاع المواد الجزئي (خارطة SAP):

Backflush: تأكيد الإنتاج على أمر مسودّة لمنتج مفعّل يصرف الخامات آليًا
على حجم الإنتاج الفعلي — ومرفوض للتجميعات العميقة (مكونات لها BOM).
إرجاع المواد الجزئي: Dr المخزون / Cr WIP بتكلفة الاستهلاك الأصلية
مع خصم اللوطات المرتبطة، والفروق النهائية لقيد الإغلاق.
"""

import pytest
from decimal import Decimal
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models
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
    yield client, factory
    app.dependency_overrides.pop(get_db, None)


def _product(c, sku: str, cost: str, qty: int, warehouse_id: int, **extra):
    return c.post("/products", json={
        "sku": sku, "name": f"Item {sku}", "sale_price": "20", "cost_price": cost,
        "quantity": qty, "warehouse_id": warehouse_id, **extra,
    }).json()


def _bom(c, product_id: int, items: list):
    return c.post("/boms", json={"product_id": product_id, "version": "v1", "items": items, "operations": []}).json()


def _create_mo(c, product_id: int, qty: int, raw_wh: int, out_wh: int):
    return c.post("/production-orders", json={
        "product_id": product_id, "qty_planned": qty,
        "raw_warehouse_id": raw_wh, "output_warehouse_id": out_wh,
    }).json()


# ---------------------------------------------------------------- Backflush
def test_backflush_consumes_on_produce_from_draft(api):
    """منتج backflush: أمر مسودّة يُنتَج مباشرة — الخامات تُصرف آليًا على حجم
    الإنتاج الفعلي (2 × 1) بقيد WIP، والأمر يمضي in_progress ثم يكتمل."""
    c, factory = api
    company_id = _company_id(api[1])
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    raw = _product(c, "BF-RAW", "3", 10, w["id"])
    finished = _product(c, "BF-1", "0", 0, w["id"], backflush_enabled=True)
    _bom(c, finished["id"], [{"component_id": raw["id"], "qty_per_output": 1}])
    mo = _create_mo(c, finished["id"], 2, w["id"], w["id"])
    assert mo["status"] == "draft"
    company_id = _company_id(factory)

    r = c.post(f"/production-orders/{mo['id']}/produce", json={"qty": 2})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "completed"
    # الخامات حُصِمت: 2 × 3 = 6 مخزونًا
    db = factory()
    try:
        raw_row = db.get(models.Product, raw["id"])
        assert Decimal(str(raw_row.quantity)) == Decimal("8")
        cons = db.query(models.ProductionConsumption).filter(
            models.ProductionConsumption.order_id == mo["id"],
            models.ProductionConsumption.component_id == raw["id"],
        ).all()
        assert cons and Decimal(str(cons[0].qty)) == Decimal("2")
        assert Decimal(str(cons[0].unit_cost)) == Decimal("3.00")
        # قيد الصرف (Dr WIP/Cr مخزون) موجود
        je = db.query(models.JournalEntry).filter(
            models.JournalEntry.company_id == company_id,
            models.JournalEntry.description.like(f"Production Order {mo['code']}: صرف خامات%"),
        ).first()
        assert je is not None
    finally:
        db.close()


def test_backflush_rejects_multi_level(api):
    """مكوّن له BOM خاص → backflush مرفوض 422 (الأوامر الفرعية لا تُنشأ آليًا هنا)
    — التجميعات العميقة تستخدم الصرف المسبق."""
    c, _factory = api
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    sub_raw = _product(c, "BF-DEEP", "2", 10, w["id"])
    sub = _product(c, "BF-SUB", "0", 0, w["id"])
    finished = _product(c, "BF-TOP", "0", 0, w["id"], backflush_enabled=True)
    _bom(c, sub["id"], [{"component_id": sub_raw["id"], "qty_per_output": 1}])
    _bom(c, finished["id"], [{"component_id": sub["id"], "qty_per_output": 1}])
    mo = _create_mo(c, finished["id"], 2, w["id"], w["id"])
    r = c.post(f"/production-orders/{mo['id']}/produce", json={"qty": 2})
    assert r.status_code == 422, r.text
    assert "متعددة المستويات" in r.text


def test_produce_from_draft_still_blocked_without_backflush(api):
    c, _factory = api
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    raw = _product(c, "BF-OFF", "3", 10, w["id"])
    finished = _product(c, "BF-OFF2", "0", 0, w["id"])
    _bom(c, finished["id"], [{"component_id": raw["id"], "qty_per_output": 1}])
    mo = _create_mo(c, finished["id"], 2, w["id"], w["id"])
    r = c.post(f"/production-orders/{mo['id']}/produce", json={"qty": 2})
    assert r.status_code == 409, "بلا backflush تبقى المسودة بلا إنتاج مباشر"


# ---------------------------------------------------------------- إرجاع المواد الجزئي
def test_material_return_partial(api):
    """صرف 5 خامة (3 لكل وحدة) ثم إنتاج 2 ثم إرجاع 2 من الخامة:
    Dr المخزون 6 / Cr WIP 6 بتكلفة الاستهلاك الأصلية، واللوط يُستعاد."""
    c, factory = api
    company_id = _company_id(api[1])
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    raw = _product(c, "MR-RAW", "3", 10, w["id"])
    # استلام لوط فعلي — مسار تتبع اللوطات (الصرف بلا لوط سلوك موثق لخامات قديمة)
    assert c.post("/lots", json={
        "product_id": raw["id"], "warehouse_id": w["id"], "lot_code": "L1", "qty": 10,
    }).status_code == 201
    finished = _product(c, "MR-1", "0", 0, w["id"])
    _bom(c, finished["id"], [{"component_id": raw["id"], "qty_per_output": 1}])
    mo = _create_mo(c, finished["id"], 5, w["id"], w["id"])
    assert c.post(f"/production-orders/{mo['id']}/issue", json={}).status_code == 200
    assert c.post(f"/production-orders/{mo['id']}/produce", json={"qty": 2}).status_code == 200
    company_id = _company_id(factory)

    wip_before = _account(factory, company_id, "1130").balance
    raw_stock_before = _account(factory, company_id, "1101").balance
    r = c.post(f"/production-orders/{mo['id']}/material-return", json={
        "component_id": raw["id"], "qty": 2, "reason": "خامة زائدة",
    })
    assert r.status_code == 200, r.text
    db = factory()
    try:
        je = db.query(models.JournalEntry).filter(
            models.JournalEntry.company_id == company_id,
            models.JournalEntry.description.like(f"Production Order {mo['code']}: إرجاع مواد%"),
        ).first()
        assert je is not None
        items = {i.account_id: (i.debit, i.credit) for i in je.items}
        inv_acc = _account(factory, company_id, "1101")
        assert items[inv_acc.id][0] == Decimal("6.00")
        wip_acc = _account(factory, company_id, "1130")
        assert items[wip_acc.id][1] == Decimal("6.00")
        # اللوط المستعاد
        lot = db.query(models.StockLot).filter(models.StockLot.product_id == raw["id"]).first()
        assert lot is not None and Decimal(str(lot.qty_remaining)) >= Decimal("2")
    finally:
        db.close()
    assert _account(factory, company_id, "1130").balance == wip_before - Decimal("6")
    assert _account(factory, company_id, "1101").balance == raw_stock_before + Decimal("6")
    # المخزون الفعلي للخامة رجع +2
    db = factory()
    try:
            assert Decimal(str(db.get(models.Product, raw["id"]).quantity)) == Decimal("17")  # 10 أولي + 10 اللوط − 5 صرف + 2 مرتجع
    finally:
        db.close()


def test_material_return_rejects_over_consumed(api):
    c, _factory = api
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    raw = _product(c, "MR-RAW2", "3", 10, w["id"])
    finished = _product(c, "MR-2", "0", 0, w["id"])
    _bom(c, finished["id"], [{"component_id": raw["id"], "qty_per_output": 1}])
    mo = _create_mo(c, finished["id"], 2, w["id"], w["id"])
    assert c.post(f"/production-orders/{mo['id']}/issue", json={}).status_code == 200
    r = c.post(f"/production-orders/{mo['id']}/material-return", json={
        "component_id": raw["id"], "qty": 5,
    })
    assert r.status_code == 409, r.text
    assert "المُستهلك" in r.text


def _account(factory, company_id: int, code: str):
    db = factory()
    try:
        return db.query(models.ChartAccount).filter(
            models.ChartAccount.company_id == company_id, models.ChartAccount.code == code
        ).first()
    finally:
        db.close()


def _company_id(factory) -> int:
    db = factory()
    try:
        return db.query(models.Company.id).first()[0]
    finally:
        db.close()


def test_backflush_cumulative_relief_on_multi_produce(api):
    """إنتاج دفعتين على أمر backflush: كل دفعة تُخفّف نصيبها التراكمي —
    إنتاج 2 ثم 2 على أمر 4 → استهلاك 4 خامة (وليس 2 فقط) وتكلفة الدفعتين
    تستنفد WIP بالكامل (صفر علاف) وتكلفة الوحدة النهائية 3."""
    c, factory = api
    company_id = _company_id(api[1])
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    raw = _product(c, "BFC-RAW", "3", 10, w["id"])
    finished = _product(c, "BFC-1", "0", 0, w["id"], backflush_enabled=True)
    _bom(c, finished["id"], [{"component_id": raw["id"], "qty_per_output": 1}])
    mo = _create_mo(c, finished["id"], 4, w["id"], w["id"])

    r1 = c.post(f"/production-orders/{mo['id']}/produce", json={"qty": 2})
    assert r1.status_code == 200, r1.text
    assert r1.json()["status"] == "in_progress"
    r2 = c.post(f"/production-orders/{mo['id']}/produce", json={"qty": 2})
    assert r2.status_code == 200, r2.text  # كان ينهار قبل الإصلاح؟ لا — كان يصفر الخامات صامتًا
    assert r2.json()["status"] == "completed"

    db = factory()
    try:
        raw_row = db.get(models.Product, raw["id"])
        assert Decimal(str(raw_row.quantity)) == Decimal("6"), "الدفعة الثانية لم تُخفّف خاماتها"
        cons = db.query(models.ProductionConsumption).filter(
            models.ProductionConsumption.order_id == mo["id"],
            models.ProductionConsumption.component_id == raw["id"],
        ).one()
        assert Decimal(str(cons.qty)) == Decimal("4"), "الاستهلاك التراكمي مفقود"
        # التكلفة الفعلية للناتج = 3 (لا تخفيف مزدوج ولا علاف)
        fg = db.get(models.Product, finished["id"])
        assert Decimal(str(fg.cost_price)) == Decimal("3.00")
        # WIP يقفل صفرًا: الدفعات 12 = الخامات 12
        wip = db.query(models.ChartAccount).filter(
            models.ChartAccount.company_id == company_id, models.ChartAccount.code == "1130"
        ).first()
        assert Decimal(str(wip.balance)) == Decimal("0")
    finally:
        db.close()


def test_child_mo_multi_batch_no_integrity_error(api):
    """أمر ابن (مجموعة فرعية) يُنتج دفعتين: سطر استهلاك الأب يتراكم بالمتوسط المرجح
    بدل IntegrityError 500 (uq_production_consumption)."""
    c, factory = api
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    c_raw = _product(c, "CB-RAW", "2", 20, w["id"])
    sub = _product(c, "CB-SUB", "0", 0, w["id"])
    parent = _product(c, "CB-P", "0", 0, w["id"])
    _bom(c, sub["id"], [{"component_id": c_raw["id"], "qty_per_output": 1}])
    _bom(c, parent["id"], [{"component_id": sub["id"], "qty_per_output": 1}])
    mo = _create_mo(c, parent["id"], 4, w["id"], w["id"])
    assert c.post(f"/production-orders/{mo['id']}/issue", json={}).status_code == 200
    children = [x for x in c.get("/production-orders").json() if x.get("parent_order_id") == mo["id"]]
    child = children[0]
    assert c.post(f"/production-orders/{child['id']}/issue", json={}).status_code == 200

    r1 = c.post(f"/production-orders/{child['id']}/produce", json={"qty": 2})
    assert r1.status_code == 200, r1.text
    r2 = c.post(f"/production-orders/{child['id']}/produce", json={"qty": 2})
    assert r2.status_code == 200, r2.text  # قبل الإصلاح: IntegrityError 500

    db = factory()
    try:
        rows = db.query(models.ProductionConsumption).filter(
            models.ProductionConsumption.order_id == mo["id"],
            models.ProductionConsumption.component_id == sub["id"],
        ).all()
        assert len(rows) == 1, "القيد الفريد انتهك — صفان لنفس المكوّن"
        assert Decimal(str(rows[0].qty)) == Decimal("4"), "التراكم مفقود"
        assert Decimal(str(rows[0].unit_cost)) == Decimal("2.00")
    finally:
        db.close()


def test_expired_lot_blocked_in_production_issue(api):
    """لوط خامة منتهي الصلاحية لا يدخل الإنتاج — حتى لو كان الوحيد المتاح (كان FEFO يفضّله)."""
    c, _factory = api
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    raw = _product(c, "EXP-RAW", "3", 0, w["id"])
    finished = _product(c, "EXP-1", "0", 0, w["id"])
    _bom(c, finished["id"], [{"component_id": raw["id"], "qty_per_output": 1}])
    # استلام لوط منتهي الصلاحية فقط
    assert c.post("/lots", json={
        "product_id": raw["id"], "warehouse_id": w["id"],
        "lot_code": "OLD", "qty": 10, "expiry_date": "2020-01-01",
    }).status_code == 201
    mo = _create_mo(c, finished["id"], 5, w["id"], w["id"])
    r = c.post(f"/production-orders/{mo['id']}/issue", json={})
    assert r.status_code == 409, r.text
    assert "منتهية الصلاحية" in r.text
    # الخامات لم تُصرف (all-or-nothing)
    db = _factory()
    try:
        raw_row = db.get(models.Product, raw["id"])
        assert Decimal(str(raw_row.quantity)) == Decimal("10")
    finally:
        db.close()


def test_staged_component_with_bom_gets_child_order(api):
    """مكوّن مرحلي له BOM: الصرف المرحلي يُنشئ له أمر ابن آليًا — تكلفة المجموعة
    تُحمّل على WIP الأب عند إنتاج الابن بدل أن تسقط صمتًا من التكلفة الفعلية."""
    c, factory = api
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    sub_raw = _product(c, "STG-RAW", "2", 20, w["id"])
    sub = _product(c, "STG-SUB", "0", 0, w["id"])
    parent = _product(c, "STG-P", "0", 0, w["id"])
    _bom(c, sub["id"], [{"component_id": sub_raw["id"], "qty_per_output": 1}])
    # بند مرحلي وحيد (المرحلة 1) ومكوّنه له BOM — مع تعريف المرحلة في مسار التشغيل
    assert c.post("/boms", json={
        "product_id": parent["id"], "version": "v1", "output_qty": 1,
        "items": [{"component_id": sub["id"], "qty_per_output": "1", "operation_seq": 1}],
        "operations": [{"seq": 1, "name": "تجميع", "work_center_id": None, "run_minutes_per_unit": 0}],
    }).status_code == 201
    mo = _create_mo(c, parent["id"], 4, w["id"], w["id"])
    # الصرف المجمّع يتخطى البنود المرحلية (لا شيء يُصرف ولا أبناء لها)
    assert c.post(f"/production-orders/{mo['id']}/issue", json={}).status_code == 200
    # الصرف المرحلي يُنشئ أمر ابن للمكوّن ذي BOM — كان يتصرف كأن لا خامات في المرحلة
    r = c.post(f"/production-orders/{mo['id']}/operations/1/issue")
    assert r.status_code == 200, r.text
    children = [x for x in c.get("/production-orders").json() if x.get("parent_order_id") == mo["id"]]
    assert len(children) == 1, "أمر ابن للمكوّن المرحلي مفقود"
    child = children[0]
    assert c.post(f"/production-orders/{child['id']}/issue", json={}).status_code == 200
    assert c.post(f"/production-orders/{child['id']}/produce", json={"qty": 4}).status_code == 200
    db = factory()
    try:
        rows = db.query(models.ProductionConsumption).filter(
            models.ProductionConsumption.order_id == mo["id"],
            models.ProductionConsumption.component_id == sub["id"],
        ).all()
        assert rows and Decimal(str(rows[0].qty)) == Decimal("4"), "تكلفة المجموعة المرحلية لم تُحمّل على WIP الأب"
    finally:
        db.close()


def test_late_child_charge_revalues_on_hand_fg(api):
    """ثغرة التوقيت: الأب أنتج دفعتين قبل أن يُنتج ابنه — شِحن الابن لاحقًا حمّل 8 على WIP
    والدفعات امتصت 4 فقط. عند الاكتمال: نصيب الوحدات على الرف يُعاد تقييمه لمخزون الناتج
    (Dr مخزون / Cr WIP) بدل العلاف، وcost_price يرتقي للتكلفة الحقيقية 2/وحدة."""
    c, factory = api
    company_id = _company_id(api[1])
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    c_raw = _product(c, "LC-RAW", "2", 20, w["id"])
    sub = _product(c, "LC-SUB", "0", 0, w["id"])
    parent = _product(c, "LC-P", "0", 0, w["id"])
    _bom(c, sub["id"], [{"component_id": c_raw["id"], "qty_per_output": 1}])
    _bom(c, parent["id"], [{"component_id": sub["id"], "qty_per_output": 1}])
    mo = _create_mo(c, parent["id"], 4, w["id"], w["id"])
    assert c.post(f"/production-orders/{mo['id']}/issue", json={}).status_code == 200
    children = [x for x in c.get("/production-orders").json() if x.get("parent_order_id") == mo["id"]]
    child = children[0]
    # الأب ينتج أولًا (تكلفة المجموعة لم تصل بعد — الدفعة تُسعّر على المتاح فقط)
    assert c.post(f"/production-orders/{mo['id']}/produce", json={"qty": 2}).status_code == 200
    # ثم الابن يُنتج كامل كميته: 4 × 2 = 8 تُحمّل على WIP الأب متأخرة
    assert c.post(f"/production-orders/{child['id']}/issue", json={}).status_code == 200
    assert c.post(f"/production-orders/{child['id']}/produce", json={"qty": 4}).status_code == 200
    # الأب يكمل: الدفعة الثانية تمتص نصيبها (unit = (8 − 0)/4 = 2 × 2 = 4) والمتبقي 4 كان علافًا
    assert c.post(f"/production-orders/{mo['id']}/produce", json={"qty": 2}).status_code == 200
    db = factory()
    try:
        po = db.get(models.ProductionOrder, mo["id"])
        assert po.status == "completed"
        wip = db.query(models.ChartAccount).filter(
            models.ChartAccount.company_id == company_id, models.ChartAccount.code == "1130"
        ).first()
        assert Decimal(str(wip.balance)) == Decimal("0"), "WIP لم يُصفَّر"
        # إعادة التقييم: 4 للناتج على الرف بدل العلاف
        je = db.query(models.JournalEntry).filter(
            models.JournalEntry.company_id == company_id,
            models.JournalEntry.description.like("%إعادة تقييم ناتج%"),
        ).first()
        assert je is not None, "قيد إعادة التقييم مفقود"
        fg = db.get(models.Product, parent["id"])
        assert Decimal(str(fg.cost_price)) == Decimal("2.00"), "التكلفة الحقيقية للمجموعة لم تصل للناتج"
        # لا قيد علاف لهذا الأمر — الفرق امتصه المخزون
        var_je = db.query(models.JournalEntry).filter(
            models.JournalEntry.company_id == company_id,
            models.JournalEntry.description.like(f"Production Order {po.code}: فروق تصنيع%"),
        ).first()
        assert var_je is None, "الفروق كان يجب أن تمتصها إعادة التقييم"
    finally:
        db.close()


def test_mrp_demand_basis_declared(api):
    """أساس الطلب معلن وقابل للاختيار في كلا المحركين — confirmed/draft/all بنفس الدلالة."""
    c, _factory = api
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    fin = _product(c, "MRP-B", "0", 10, w["id"])  # رصيد ابتدائي ليُقبل تأكيد أمر البيع
    raw = _product(c, "MRP-RAW", "1", 0, w["id"])
    _bom(c, fin["id"], [{"component_id": raw["id"], "qty_per_output": 1}])
    cust = c.post("/customers", json={"name": "عميل MRP"}).json()
    # مسودة بكمية 5 + مؤكدة غير مسلّمة بكمية 3
    c.post("/sales-orders", json={"customer_id": cust["id"], "warehouse_id": w["id"], "items": [{"product_id": fin["id"], "quantity": 5}]})
    so = c.post("/sales-orders", json={"customer_id": cust["id"], "warehouse_id": w["id"], "items": [{"product_id": fin["id"], "quantity": 3}]}).json()
    assert c.post(f"/sales-orders/{so['id']}/confirm").status_code == 200

    r = c.get("/mrp?demand=draft").json()
    assert r["demand_basis"] == "draft"
    row_d = [x for x in r["rows"] if x["product_id"] == fin["id"]]
    assert row_d and float(row_d[0]["gross"]) == 5.0

    r2 = c.get("/mrp?demand=confirmed").json()
    assert r2["demand_basis"] == "confirmed"
    row_c = [x for x in r2["rows"] if x["product_id"] == fin["id"]]
    assert row_c and float(row_c[0]["gross"]) == 3.0

    r3 = c.get("/mrp?demand=all").json()
    row_a = [x for x in r3["rows"] if x["product_id"] == fin["id"]]
    assert row_a and float(row_a[0]["gross"]) == 8.0

    agg = c.get("/production-orders/mrp/aggregate?status=all").json()
    assert agg["demand_basis"] == "all"
    agg_row = [x for x in agg["lines"] if x["product_id"] == fin["id"]]
    assert agg_row and float(agg_row[0]["open_demand"]) == 8.0
