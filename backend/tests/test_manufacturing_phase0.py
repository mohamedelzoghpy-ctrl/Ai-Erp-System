"""اختبارات المرحلة 0 من خارطة التصنيع (تدقيق 2026-11-18 — خارطة SAP):

0.1 إغلاق حلقة التكلفة متعددة المستويات — مخرجات أمر الابن تُحمل على WIP الأب
0.2 قفل سباق اللوطات (FOR UPDATE) + بوابة QC على صرف الإنتاج
0.4 بوابة وجهة النقدية في POS الصامتة → 409
0.5 خرائط حسابات التصنيع لكل شركة
0.6 مركز تكلفة الأمر يُختم على كل قيوده + بوث-برودكت residual متسق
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

from tests.test_fixes_2026_11_18 import _company_id, _account  # مساعدات مشتركة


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


def _product(c, sku: str, cost: str, qty: int, warehouse_id: int):
    return c.post("/products", json={
        "sku": sku, "name": f"Item {sku}", "sale_price": "20", "cost_price": cost,
        "quantity": qty, "warehouse_id": warehouse_id,
    }).json()


def _bom(c, product_id: int, items: list):
    return c.post("/boms", json={"product_id": product_id, "version": "v1", "items": items, "operations": []}).json()


def _create_mo(c, product_id: int, bom_id, qty: int, raw_wh: int, out_wh: int, cost_center_id=None):
    payload = {
        "product_id": product_id, "bom_id": bom_id, "qty_planned": qty,
        "raw_warehouse_id": raw_wh, "output_warehouse_id": out_wh,
    }
    if cost_center_id:
        payload["cost_center_id"] = cost_center_id
    return c.post("/production-orders", json=payload).json()


def _issue_and_produce(c, mo_id: int, qty: int):
    assert c.post(f"/production-orders/{mo_id}/issue", json={}).status_code == 200
    r = c.post(f"/production-orders/{mo_id}/produce", json={"qty": qty, "operator_name": "tester"})
    assert r.status_code == 200, r.text


# ---------------------------------------------------------------- 0.1: حلقة التكلفة متعددة المستويات
def test_child_mo_output_loads_parent_wip(api):
    """مجموعة فرعية: مكون له BOM يُنشأ له أمر ابن — مخرجات الابن تُحمل على WIP الأب
    بتكلفة الابن الفعلية، فتكون تكلفة المنتج المركب شاملة المجموعة بدل سقوطها في العلاف."""
    c, factory = api
    company_id = _company_id(factory)
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    # المكوّن الفرعي B له BOM خاصته: خامة خام C (تكلفة 2) → وحدة B
    c_raw = _product(c, "SUB-RAW", "2", 20, w["id"])
    sub = _product(c, "SUB-B", "0", 0, w["id"])  # التكلفة ستُبنى من إنتاج الابن
    # المنتج النهائي A: مكوّنه الوحيد B (له BOM → أمر ابن)
    parent = _product(c, "PARENT-A", "0", 0, w["id"])
    _bom(c, sub["id"], [{"component_id": c_raw["id"], "qty_per_output": 1}])
    _bom(c, parent["id"], [{"component_id": sub["id"], "qty_per_output": 1}])

    mo = _create_mo(c, parent["id"], None, 4, w["id"], w["id"])
    assert mo["status"] == "draft"
    # الصرف يُنشئ أمر الابن آليًا ويصرف خامات الأب غير ذات BOM فقط
    r = c.post(f"/production-orders/{mo['id']}/issue", json={})
    assert r.status_code == 200, r.text
    children = [x for x in c.get("/production-orders").json() if x.get("parent_order_id") == mo["id"]]
    assert len(children) == 1, "أمر ابن آلي مفقود"
    child = children[0]

    # تشغيل الابن: صرف + إنتاج 4 وحدات (تكلفة الابن الفعلية 4×2=8)
    _issue_and_produce(c, child["id"], 4)

    # الآن: WIP الأب يحمل تكلفة المجموعة عبر سطر استهلاك، والقيد Dr WIP-أب / Cr المخزون مسجل
    db = factory()
    try:
        parent_po = db.get(models.ProductionOrder, mo["id"])
        sub_cons = [x for x in parent_po.consumptions if x.component_id == sub["id"]]
        assert sub_cons and sub_cons[0].qty == 4, "استهلاك المجموعة الفرعية على الأب مفقود"
        assert Decimal(str(sub_cons[0].unit_cost)) == Decimal("2.00"), "تكلفة الابن الفعلية غير محمّلة"
        # قيد التحميل موجود بمرجع الأب
        je = db.query(models.JournalEntry).filter(
            models.JournalEntry.company_id == company_id,
            models.JournalEntry.description.like(f"استهلاك مجموعة فرعية%{parent_po.code}%"),
        ).first()
        assert je is not None
    finally:
        db.close()

    # إنتاج الأب 4 وحدات → تكلفة الوحدة تشمل المجموعة (4×2=8 من الابن)
    r = c.post(f"/production-orders/{mo['id']}/produce", json={"qty": 4})
    assert r.status_code == 200, r.text
    # تحقق مباشر: تكلفة وحدة الأب ≈ 2 (تكلفة المجموعة) — لا سقوط في علاف 5600
    db = factory()
    try:
        variance_total = sum(
            (Decimal(str(i.debit or 0)) - Decimal(str(i.credit or 0)))
            for e in db.query(models.JournalEntry).filter(
                models.JournalEntry.company_id == company_id,
                models.JournalEntry.reference == mo["id"],
            ).all()
            for i in e.items
            if _account(factory, company_id, "5600") and i.account_id == _account(factory, company_id, "5600").id
        )
        assert variance_total == 0, f"انحراف غير مبرر في 5600: {variance_total} — تكلفة المجموعة سقطت في العلاف"
    finally:
        db.close()


# ---------------------------------------------------------------- 0.2: بوابة QC + قفل اللوطات
def test_pending_qc_lot_blocks_production_issue(api):
    """لوط شراء معلّق QC لا يدخل الإنتاج (كان يتخطى صمتًا خلافًا لسياسة البيع)."""
    c, factory = api
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    raw = _product(c, "RAW-QC", "3", 0, w["id"])
    finished = _product(c, "FIN-QC", "0", 0, w["id"])
    _bom(c, finished["id"], [{"component_id": raw["id"], "qty_per_output": 1}])
    # لوط الخامة بكمية كافية لكنه معلّق QC (قيد استلام لوط)
    lot = c.post("/lots", json={"product_id": raw["id"], "warehouse_id": w["id"], "lot_code": "L-QC", "qty": "10"}).json()
    db = factory()
    try:
        db.query(models.StockLot).filter(models.StockLot.id == lot["id"]).update({"qc_status": "pending"})
        db.commit()
    finally:
        db.close()
    mo = _create_mo(c, finished["id"], None, 5, w["id"], w["id"])
    r = c.post(f"/production-orders/{mo['id']}/issue", json={})
    assert r.status_code == 409, r.text
    assert "فحص" in r.text or "QC" in r.text


# ---------------------------------------------------------------- 0.5: خرائط حسابات التصنيع
def test_company_scrap_code_mapping(api):
    """شركة تغيّر حساب الهالك إلى 5295 → قيد السكراب يستخدم حسابها لا الثابت 5600."""
    c, factory = api
    company_id = _company_id(factory)
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    raw = _product(c, "SCR-RAW", "3", 20, w["id"])
    finished = _product(c, "SCR-1", "0", 0, w["id"])
    _bom(c, finished["id"], [{"component_id": raw["id"], "qty_per_output": 1}])
    # غيّر خريطة الهالك لشجرة هذه الشركة
    db = factory()
    try:
        db.query(models.Company).filter(models.Company.id == company_id).update({"mfg_scrap_code": "5295"})
        db.commit()
    finally:
        db.close()
    mo = _create_mo(c, finished["id"], None, 10, w["id"], w["id"])
    assert c.post(f"/production-orders/{mo['id']}/issue", json={}).status_code == 200
    r = c.post(f"/production-orders/{mo['id']}/scrape", json={"qty": 2})
    assert r.status_code == 200, r.text
    db = factory()
    try:
        acc5295 = _account(factory, company_id, "5295")
        acc5600 = _account(factory, company_id, "5600")
        scrap_item = (
            db.query(models.JournalItem)
            .join(models.JournalEntry, models.JournalItem.entry_id == models.JournalEntry.id)
            .filter(models.JournalEntry.reference == mo["code"], models.JournalItem.account_id == acc5295.id)
            .first()
        )
        assert scrap_item is not None and Decimal(str(scrap_item.debit)) == Decimal("6.00")  # 2 × 3
        assert not any(
            i.account_id == acc5600.id
            for e in db.query(models.JournalEntry).filter(models.JournalEntry.reference == mo["code"]).all()
            for i in e.items
        ), "قيد الهالك ما زال على 5600 رغم الخريطة"
    finally:
        db.close()


# ---------------------------------------------------------------- 0.6: مركز تكلفة الأمر يُختم على قيوده
def test_production_order_cost_center_stamped(api):
    c, factory = api
    company_id = _company_id(factory)
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    cc = c.post("/cost-centers", json={"code": "CC-L2", "name": "خط 2"}).json()
    raw = _product(c, "CC-RAW", "5", 20, w["id"])
    finished = _product(c, "CC-P", "0", 0, w["id"])
    _bom(c, finished["id"], [{"component_id": raw["id"], "qty_per_output": 1}])
    mo = _create_mo(c, finished["id"], None, 10, w["id"], w["id"], cost_center_id=cc["id"])
    assert c.post(f"/production-orders/{mo['id']}/issue", json={}).status_code == 200
    db = factory()
    try:
        je = db.query(models.JournalEntry).filter(
            models.JournalEntry.company_id == company_id, models.JournalEntry.reference == mo["code"]
        ).first()
        assert je is not None and je.items
        assert all(i.cost_center_id == cc["id"] for i in je.items), "قيد الصرف بلا مركز تكلفة الأمر"
    finally:
        db.close()


# ---------------------------------------------------------------- 0.6: بوث-برودكت residual متسق
def test_byproduct_overvalue_residual_consistent(api):
    """بوث-برودكت قيمته أكبر من تكلفة الدفعة: القيد يخصم min(...) والـresidual
    يحسب نفس القيمة المطبقة — WIP يُقفل صفرًا بلا انحراف مضاعف."""
    c, factory = api
    company_id = _company_id(factory)
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    raw = _product(c, "BP-RAW", "3", 20, w["id"])
    finished = _product(c, "BP-1", "0", 0, w["id"])
    byprod = _product(c, "BP-SIDE", "0", 0, w["id"])
    _bom(c, finished["id"], [{"component_id": raw["id"], "qty_per_output": 1}])
    mo = _create_mo(c, finished["id"], None, 2, w["id"], w["id"])
    assert c.post(f"/production-orders/{mo['id']}/issue", json={}).status_code == 200
    # دفعة أولى: الثانوي بتكلفة 0 → applied 0
    r = c.post(f"/production-orders/{mo['id']}/produce", json={
        "qty": 1,
        "byproducts": [{"product_id": byprod["id"], "qty": 1}],
    })
    assert r.status_code == 200, r.text
    # اضبط تكلفة الثانوي 990 ثم دفعة ثانية: bp_value 990 > تكلفة الدفعة 3 → applied = 3
    db = factory()
    try:
        db.query(models.Product).filter(models.Product.id == byprod["id"]).update({"cost_price": "990"})
        db.commit()
    finally:
        db.close()
    r = c.post(f"/production-orders/{mo['id']}/produce", json={
        "qty": 1,
        "byproducts": [{"product_id": byprod["id"], "qty": 1}],
    })
    assert r.status_code == 200, r.text
    # اكتمال تلقائي عند بلوغ المخطط: residual يطرح المطبق لا القيمة الكاملة — WIP يقفل صفرًا
    assert r.json()["status"] == "completed", r.text
    db = factory()
    try:
        wip = _account(factory, company_id, "1130")
        assert wip.balance == 0, f"WIP لم يقفل صفرًا: {wip.balance}"
    finally:
        db.close()
