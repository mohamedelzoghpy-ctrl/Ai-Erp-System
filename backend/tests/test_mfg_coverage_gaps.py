"""اختبارات فجوات التغطية المكتشفة في تدقيق 2026-11-19 (كانت غير مختبرة إطلاقًا):

أنواع تكلفة overhead وsubcontract بقيود محاسبية مفحوصة بالأرقام · حذف تكلفة يعكس
القيد · تقارير الملخص وWIP بقيم · خرائط حساب المخزون لكل الشركة تعمل.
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
            db.rollback()  # جلسة القراءة بعد كل طلب — تزايد معرفات متسق
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    assert client.post("/auth/setup", json={"username": "boss", "password": "long-password-123"}).status_code == 201
    token = client.post("/auth/login", data={"username": "boss", "password": "long-password-123"}).json()["access_token"]
    client.headers["Authorization"] = f"Bearer {token}"
    yield client, factory
    app.dependency_overrides.pop(get_db, None)


def ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


def _company_id(factory) -> int:
    db = factory()
    try:
        return db.query(models.Company.id).first()[0]
    finally:
        db.close()


def _account(factory, company_id: int, code: str):
    db = factory()
    try:
        return db.query(models.ChartAccount).filter(
            models.ChartAccount.company_id == company_id, models.ChartAccount.code == code
        ).first()
    finally:
        db.close()


def _in_progress_mo(c, factory):
    """أمر تصنيع قيد التنفيذ بخامة مصروفة — أساس مشترك لاختبارات التكاليف والتقارير."""
    import uuid as _u
    suffix = _u.uuid4().hex[:6]
    w = ok(c.post("/warehouses", json={"name": f"مخزن {suffix}", "code": f"CG-{suffix}"}), 201)
    raw = ok(c.post("/products", json={"sku": f"CG-RAW-{suffix}", "name": "خامة", "cost_price": "2", "sale_price": "5", "quantity": 20, "warehouse_id": w["id"]}), 201)
    fin = ok(c.post("/products", json={"sku": f"CG-FIN-{suffix}", "name": "ناتج", "cost_price": "0", "sale_price": "10", "quantity": 0, "warehouse_id": w["id"]}), 201)
    ok(c.post("/boms", json={"product_id": fin["id"], "version": "v1", "output_qty": 1,
                             "items": [{"component_id": raw["id"], "qty_per_output": "1"}], "operations": []}), 201)
    mo = ok(c.post("/production-orders", json={"product_id": fin["id"], "qty_planned": 5,
                                               "raw_warehouse_id": w["id"], "output_warehouse_id": w["id"]}), 201)
    ok(c.post(f"/production-orders/{mo['id']}/issue"))
    return mo, w, fin


def _last_cost_id(order_out: dict) -> int:
    costs = order_out.get("costs") or []
    assert costs, "سطر التكلفة مفقود من رد الأمر"
    return costs[-1]["id"]


def test_overhead_cost_type_posts_credit_2120(api):
    """نوع تكلفة overhead: Dr WIP / Cr 2120 (مصاريف مستحقة) — لم يكن مختبرًا إطلاقًا."""
    c, factory = api
    company_id = _company_id(factory)
    mo, _w, _fin = _in_progress_mo(c, factory)
    out = ok(c.post(f"/production-orders/{mo['id']}/costs", json={
        "cost_type": "overhead", "amount": "300.50", "description": "إيجار المصنع", }))
    assert _last_cost_id(out)
    overhead_2120 = _account(factory, company_id, "2120")
    credit_row = factory().query(models.JournalItem).filter(
        models.JournalItem.company_id == company_id,
        models.JournalItem.account_id == overhead_2120.id,
        models.JournalItem.credit == Decimal("300.50"),
    ).first()
    assert credit_row is not None, "قيد الأعباء لم يُقيد على 2120"


def test_subcontract_cost_posts_credit_supplier_account(api):
    """تكلفة التصنيع الخارجي: دائن حساب المورد المربط بالشجرة — لم يكن مختبرًا إطلاقًا."""
    c, factory = api
    company_id = _company_id(factory)
    w = ok(c.post("/warehouses", json={"name": "مخزن رئيسي", "code": "W1"}), 201)
    sup = ok(c.post("/suppliers", json={"name": "مصنّع خارجي"}), 201)
    raw = ok(c.post("/products", json={"sku": "SC-RAW", "name": "خامة", "cost_price": "2", "sale_price": "5", "quantity": 20, "warehouse_id": w["id"]}), 201)
    fin = ok(c.post("/products", json={"sku": "SC-FIN", "name": "ناتج", "cost_price": "0", "sale_price": "10", "quantity": 0, "warehouse_id": w["id"]}), 201)
    ok(c.post("/boms", json={"product_id": fin["id"], "version": "v1", "output_qty": 1,
                             "items": [{"component_id": raw["id"], "qty_per_output": "1"}], "operations": []}), 201)
    mo = ok(c.post("/production-orders", json={"product_id": fin["id"], "qty_planned": 5,
                                               "raw_warehouse_id": w["id"], "output_warehouse_id": w["id"],
                                               "subcontractor_id": sup["id"]}), 201)
    ok(c.post(f"/production-orders/{mo['id']}/issue"))
    ok(c.post(f"/production-orders/{mo['id']}/costs", json={
        "cost_type": "subcontract", "amount": "150", "description": "تشغيلة خارجية", }))
    db = factory()
    try:
        supplier = db.get(models.Supplier, sup["id"])
        assert supplier.chart_account_id is not None, "المورد لم يُربط بالشجرة"
        credit_row = db.query(models.JournalItem).filter(
            models.JournalItem.company_id == company_id,
            models.JournalItem.account_id == supplier.chart_account_id,
            models.JournalItem.credit == Decimal("150.00"),
        ).first()
        assert credit_row is not None, "قيد الباطن لم يُدائن حساب المورد"
    finally:
        db.close()


def test_delete_cost_reverses_journal(api):
    """حذف تكلفة: القيد يُعكس (Dr الاستحقاق / Cr WIP) والرصيد يعود — لم يكن مختبرًا إطلاقًا."""
    c, factory = api
    company_id = _company_id(factory)
    mo, _w, _fin = _in_progress_mo(c, factory)
    cost_id = _last_cost_id(ok(c.post(f"/production-orders/{mo['id']}/costs", json={
        "cost_type": "labor", "amount": "200", })))
    wip_before = _account(factory, company_id, "1130").balance
    assert c.delete(f"/production-orders/{mo['id']}/costs/{cost_id}").status_code == 200
    wip_after = _account(factory, company_id, "1130").balance
    assert wip_after == wip_before - Decimal("200.00"), "حذف التكلفة لم يعكس قيد WIP"
    salaries_2140 = _account(factory, company_id, "2140")
    assert Decimal(str(salaries_2140.balance)) == Decimal("0.00") or salaries_2140.balance == 0


def test_reports_summary_and_wip(api):
    """تقرير ملخص التصنيع (المكتملة) وWIP (المفتوحة) — كانا نقاط عمياء إطلاقًا."""
    c, factory = api
    # أمر يُكمل بالكامل → يظهر في الملخص
    mo1, _w, _fin = _in_progress_mo(c, factory)
    ok(c.post(f"/production-orders/{mo1['id']}/costs", json={"cost_type": "labor", "amount": "100"}))
    ok(c.post(f"/production-orders/{mo1['id']}/produce", json={"qty": 5}))
    s = ok(c.get("/production-orders/reports/summary"))
    assert s["total_orders"] >= 1
    assert Decimal(str(s["total_qty_produced"])) == Decimal("5")
    # الخامات 5×2=10 + أجور 100
    assert Decimal(str(s["total_materials"])) == Decimal("10.00")
    assert Decimal(str(s["total_costs"])) == Decimal("100.00")
    # أمر آخر يُترك مفتوحًا → يظهر في WIP بمتبقيه
    mo2, _w2, _fin2 = _in_progress_mo(c, factory)
    ok(c.post(f"/production-orders/{mo2['id']}/produce", json={"qty": 1}))
    wip_rows = ok(c.get("/production-orders/reports/wip"))
    row = [r for r in wip_rows if r["id"] == mo2["id"]]
    assert row, "الأمر المفتوح مفقود من تقرير WIP"
    assert Decimal(str(row[0]["remaining"])) == Decimal("4")
    # دلالة الحقول الحالية: materials = إجمالي المدين (10) وwip_value = materials + costs —
    # الصافي بعد امتصاص الدفعات يظهر فقط في الفروق عند الإغلاق (_wip_residual)
    assert Decimal(str(row[0]["materials"])) == Decimal("10.00")
    assert Decimal(str(row[0]["wip_value"])) == Decimal("10.00")
    assert Decimal(str(row[0]["unit_cost"])) == Decimal("2.00")


def test_company_inventory_account_mapping(api):
    """خرائط mfg_inventory_code للشركة تسري على صرف التصنيع (migration mfg2026111917)."""
    c, factory = api
    db = factory()
    try:
        company = db.query(models.Company).first()
        company.mfg_inventory_code = "1199"  # حساب مخزون بديل للشركة
        db.add(models.ChartAccount(company_id=company.id, code="1199", name="مخزون بديل", type="asset"))
        db.commit()
        company_id = company.id
    finally:
        db.close()
    w = ok(c.post("/warehouses", json={"name": "مخزن رئيسي", "code": "W1"}), 201)
    raw = ok(c.post("/products", json={"sku": "MP-RAW", "name": "خامة", "cost_price": "3", "sale_price": "6", "quantity": 10, "warehouse_id": w["id"]}), 201)
    fin = ok(c.post("/products", json={"sku": "MP-FIN", "name": "ناتج", "cost_price": "0", "sale_price": "12", "quantity": 0, "warehouse_id": w["id"]}), 201)
    ok(c.post("/boms", json={"product_id": fin["id"], "version": "v1", "output_qty": 1,
                             "items": [{"component_id": raw["id"], "qty_per_output": "1"}], "operations": []}), 201)
    mo = ok(c.post("/production-orders", json={"product_id": fin["id"], "qty_planned": 2,
                                               "raw_warehouse_id": w["id"], "output_warehouse_id": w["id"]}), 201)
    ok(c.post(f"/production-orders/{mo['id']}/issue"))
    alt = _account(factory, company_id, "1199")
    assert Decimal(str(alt.balance)) == Decimal("-6.00"), "الصرف لم يقيد على حساب المخزون المُخّرط للشركة"
