"""اختبارات إصلاحات تدقيق 2026-11-18:

G1 — تسويات المخزون (تسوية يدوية/جرد/إعدام لوط) ترحّل قيمتها على الدفاتر
     (1101 مقابل فروقات الجرد 5295) بدل أن تغيّر الفعلي بلا قيد.
G2 — إلغاء سند POS يعكس قيد الصندوق الخاص به (كان يترك العميل والنقد قائمين).
G3 — صرف مسير الرواتب المُرحَّل نقديًا: سند يُقفل رواتب مستحقة 2140 مقابل خزينة/بنك،
     وإلغاء السند يجعل المسير قابلاً للصرف مجددًا (الحالة مشتقة لا مخزنة).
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
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False, "uri": False}, poolclass=StaticPool)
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


def _company_id(factory) -> int:
    db = factory()
    try:
        return db.query(models.Company.id).first()[0]
    finally:
        db.close()


def _entries(factory, company_id: int, ref: str):
    """قيود بمرجع معين — التحميل المسبق للأسطر (الجلسة تُغلق قبل الوصول للخصائص)."""
    from sqlalchemy.orm import joinedload

    db = factory()
    try:
        return (
            db.query(models.JournalEntry)
            .options(joinedload(models.JournalEntry.items))
            .filter(models.JournalEntry.company_id == company_id, models.JournalEntry.reference == ref)
            .order_by(models.JournalEntry.id)
            .all()
        )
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


def _branch_safe(api, name: str):
    """خزينة بفرع — يعيد (safe_json, chart_account_id من القاعدة)."""
    client, factory = api
    branch = client.post("/company/branches", json={"name": "فرع رئيسي"}).json()
    safe = client.post("/safes", json={"name": name, "branch_id": branch["id"]}).json()
    db = factory()
    try:
        row = db.get(models.Safe, safe["id"])
        return safe, row.chart_account_id
    finally:
        db.close()


def _product(client, sku: str, cost: str, qty: int, warehouse_id: int):
    return client.post("/products", json={
        "sku": sku, "name": f"Item {sku}", "sale_price": "10", "cost_price": cost,
        "quantity": qty, "warehouse_id": warehouse_id,
    }).json()


# ---------------------------------------------------------------- G1: تسويات المخزون → دفاتر
def test_adjust_stock_shortage_posts_variance_journal(api):
    c, factory = api
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    product = _product(c, "ADJ-1", "5", 10, w["id"])
    reason = c.post("/products/adjustment-reasons", json={"name": "تالف"}).json()
    r = c.post(f"/products/{product['id']}/adjust-stock", json={"change": -4, "reason_id": reason["id"]})
    assert r.status_code == 200, r.text

    company_id = _company_id(factory)
    entries = _entries(factory, company_id, f"ADJ-{product['id']}")
    assert len(entries) == 1, "تسوية المخزون يجب أن ترحّل قيد فروقات"
    items = {i.account_id: (i.debit, i.credit) for i in entries[0].items}
    inv = _account(factory, company_id, "1101")
    var = _account(factory, company_id, "5295")
    # العجز: مدين 5295 / دائن 1101 بقيمة 4 × 5 = 20
    assert items[var.id] == (Decimal("20.00"), Decimal("0"))
    assert items[inv.id] == (Decimal("0"), Decimal("20.00"))
    # رصيد المخزون: افتتاحي +50 (10×5) − عجز 20 = 30 — الدفاتر تطابق التقييم الفعلي
    assert _account(factory, company_id, "1101").balance == Decimal("30")


def test_adjust_stock_surplus_posts_variance_journal(api):
    c, factory = api
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    product = _product(c, "ADJ-2", "5", 10, w["id"])
    reason = c.post("/products/adjustment-reasons", json={"name": "زيادة"}).json()
    r = c.post(f"/products/{product['id']}/adjust-stock", json={"change": 3, "reason_id": reason["id"]})
    assert r.status_code == 200, r.text

    company_id = _company_id(factory)
    entries = _entries(factory, company_id, f"ADJ-{product['id']}")
    assert len(entries) == 1
    items = {i.account_id: (i.debit, i.credit) for i in entries[0].items}
    inv = _account(factory, company_id, "1101")
    var = _account(factory, company_id, "5295")
    # الفائض: مدين 1101 / دائن 5295
    assert items[inv.id] == (Decimal("15.00"), Decimal("0"))
    assert items[var.id] == (Decimal("0"), Decimal("15.00"))


def test_adjust_stock_zero_cost_skips_journal(api):
    """صنف بلا تكلفة: حركة كمية بلا قيمة محاسبية — بلا قيد."""
    c, factory = api
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    product = _product(c, "ADJ-ZERO", "0", 10, w["id"])
    reason = c.post("/products/adjustment-reasons", json={"name": "تالف"}).json()
    r = c.post(f"/products/{product['id']}/adjust-stock", json={"change": -1, "reason_id": reason["id"]})
    assert r.status_code == 200, r.text
    company_id = _company_id(factory)
    assert _entries(factory, company_id, f"ADJ-{product['id']}") == []


def test_stocktake_apply_posts_surplus_and_shortage(api):
    c, factory = api
    company_id = _company_id(factory)
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    p1 = _product(c, "ST-1", "6", 10, w["id"])
    p2 = _product(c, "ST-2", "6", 10, w["id"])
    st = c.post("/stocktakes", json={"name": "جرد", "warehouse_id": w["id"]}).json()
    r = c.put(f"/stocktakes/{st['id']}/counts", json={"counts": [
        {"product_id": p1["id"], "counted_qty": 12},  # فائض 2 × 6 = 12
        {"product_id": p2["id"], "counted_qty": 8},   # عجز 2 × 6 = 12
    ]})
    assert r.status_code == 200, r.text
    c.post(f"/stocktakes/{st['id']}/submit", json={})
    r = c.post(f"/stocktakes/{st['id']}/apply", json={})
    assert r.status_code == 200, r.text

    entries = _entries(factory, company_id, f"ST-GL-{st['id']}")
    assert len(entries) == 2, "قيد فائض وقيد عجز بمرجع الجرد"
    descs = [e.description for e in entries]
    assert any("فائض" in d for d in descs) and any("عجز" in d for d in descs)
    # المخزون: افتتاحي 120 (10×6 لكل صنف) + فائض 12 − عجز 12 = 120 — صافي الفروقات صفر
    assert _account(factory, company_id, "1101").balance == Decimal("120")


def test_lot_write_off_posts_variance_journal(api):
    c, factory = api
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    product = _product(c, "LOT-1", "5", 10, w["id"])
    lot = c.post("/lots", json={"product_id": product["id"], "warehouse_id": w["id"], "lot_code": "L1", "qty": "5"}).json()
    r = c.post(f"/lots/{lot['id']}/write-off", json={"qty": "2", "reason": "تلف"})
    assert r.status_code == 200, r.text

    company_id = _company_id(factory)
    entries = _entries(factory, company_id, f"LOT-WO-{lot['id']}")
    assert len(entries) == 1
    items = {i.account_id: (i.debit, i.credit) for i in entries[0].items}
    inv = _account(factory, company_id, "1101")
    var = _account(factory, company_id, "5295")
    assert items[var.id] == (Decimal("10.00"), Decimal("0"))   # 2 × 5
    assert items[inv.id] == (Decimal("0"), Decimal("10.00"))


def test_stock_import_posts_opening_journal(api):
    """رفع أرصدة بداية المدة: قيمة المخزون تقابل حقوق الأرصدة الافتتاحية لا الأرباح."""
    c, factory = api
    company_id = _company_id(factory)
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    _product(c, "IMP-1", "4", 0, w["id"])

    # استيراد CSV: عمودا SKU والكمية الجديدة
    csv_content = "SKU,الكمية الجديدة\nIMP-1,10\n"
    r = c.post(
        f"/data-io/warehouses/stock/xlsx?warehouse_id={w['id']}",
        files={"file": ("stock.csv", csv_content.encode("utf-8"), "text/csv")},
    )
    assert r.status_code == 200, r.text
    batch = r.json()["batch"]

    entries = _entries(factory, company_id, batch[:100])
    assert len(entries) == 1, "الاستيراد يجب أن يرحّل قيمة الرفع"
    items = {i.account_id: (i.debit, i.credit) for i in entries[0].items}
    inv = _account(factory, company_id, "1101")
    opening = _account(factory, company_id, "3900")
    variance = _account(factory, company_id, "5295")
    assert items[inv.id] == (Decimal("40.00"), Decimal("0"))    # 10 × 4
    assert items[opening.id] == (Decimal("0"), Decimal("40.00"))
    assert variance.id not in items

    undone = c.post(f"/data-io/warehouses/stock/undo?warehouse_id={w['id']}")
    assert undone.status_code == 200, undone.text
    db = factory()
    try:
        undo_entry = db.query(models.JournalEntry).filter(
            models.JournalEntry.company_id == company_id,
            models.JournalEntry.reference.like("stock-undo:%"),
        ).one()
        undo_items = {i.account_id: (i.debit, i.credit) for i in undo_entry.items}
        assert undo_items[inv.id] == (Decimal("0"), Decimal("40.00"))
        assert undo_items[opening.id] == (Decimal("40.00"), Decimal("0"))
    finally:
        db.close()


# ---------------------------------------------------------------- القيد الافتتاحي للمخزون (إغلاق G1 بالكامل)
def test_product_opening_stock_posts_opening_journal(api):
    """إنشاء صنف برصيد افتتاحي: مدين المخزون 1101 / دائن أرصدة افتتاحية 3900 (حقوق ملكية) —
    حساب المخزون يطابق التقييم الفعلي من أول لحظة بدل رصيد صامت خارج الدفاتر."""
    c, factory = api
    company_id = _company_id(factory)
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    product = _product(c, "OPEN-1", "5", 10, w["id"])  # افتتاحي 10 × تكلفة 5 = 50

    entries = _entries(factory, company_id, f"OPEN-{product['id']}")
    assert len(entries) == 1, "الرصيد الافتتاحي يجب أن يُرحَّل قيد افتتاحي"
    assert entries[0].status == "posted"
    items = {i.account_id: (i.debit, i.credit) for i in entries[0].items}
    inv = _account(factory, company_id, "1101")
    opening = _account(factory, company_id, "3900")
    assert items[inv.id] == (Decimal("50.00"), Decimal("0"))
    assert items[opening.id] == (Decimal("0"), Decimal("50.00"))
    # المخزون والفتحة: الدفاتر تطابق الفعلي حرفيًا
    assert _account(factory, company_id, "1101").balance == Decimal("50")
    assert _account(factory, company_id, "3900").balance == Decimal("50")
    # الميزان متوازن بعد القيد الافتتاحي
    db = factory()
    try:
        total_d = sum((i.debit or 0) for i in db.query(models.JournalItem).all())
        total_c = sum((i.credit or 0) for i in db.query(models.JournalItem).all())
        assert total_d == total_c
    finally:
        db.close()


def test_product_zero_cost_opening_skips_journal(api):
    """صنف افتتاحي بلا تكلفة: كمية بلا قيمة محاسبية — بلا قيد افتتاحي."""
    c, factory = api
    company_id = _company_id(factory)
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    product = _product(c, "OPEN-ZERO", "0", 10, w["id"])
    assert _entries(factory, company_id, f"OPEN-{product['id']}") == []


# ---------------------------------------------------------------- G2: إلغاء سند POS يعكس قيده
def _pos_checkout(c, w_id: int, product_id: int, qty: int, safe_id: int, price: str = "20"):
    return c.post("/pos/checkout", json={
        "warehouse_id": w_id,
        "items": [{"product_id": product_id, "quantity": qty}],
        "safe_id": safe_id,
        "method": "cash",
    })


def test_pos_payment_void_reverses_pos_receipt_je(api):
    c, factory = api
    company_id = _company_id(factory)
    safe, safe_acc_id = _branch_safe(api, "خزينة POS")
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    p = _product(c, "POS-1", "8", 10, w["id"])

    r = _pos_checkout(c, w["id"], p["id"], 2, safe["id"])
    assert r.status_code == 201, r.text
    receipt = r.json()
    order_id, payment_id = receipt["order_id"], receipt["payment_id"]

    # قيد الصندوق موجود بمرجع الفاتورة ووصف POS Receipt
    cash_je = _entries(factory, company_id, f"SO-{order_id}")
    assert len(cash_je) >= 3, "إيراد + COGS + صندوق"
    assert any("POS Receipt" in e.description for e in cash_je)

    assert safe_acc_id is not None
    sale_total = Decimal("20.00")  # 2 × سعر البيع 10

    # إلغاء السند — كان يترك قيد الصندوق قائمًا قبل الإصلاح
    v = c.post(f"/payments/{payment_id}/void", json={})
    assert v.status_code == 200, v.text

    void_je = _entries(factory, company_id, f"VOID-{payment_id}")
    assert len(void_je) == 1, "قيد عكس الصندوق لم يُنشأ — bug G2 لم يُصلح"
    flipped = {i.account_id: (i.debit, i.credit) for i in void_je[0].items}
    original = {i.account_id: (i.debit, i.credit) for i in
                [e for e in cash_je if "POS Receipt" in e.description][0].items}
    for acc_id, (d, cr) in original.items():
        assert flipped[acc_id] == (cr, d), "عكس حرفي لأسطر القيد الأصلي"

    # بعد الإلغاء: قيد الإيراد باقٍ (البيع حدث) وسند التحصيل عُكس —
    # ذمم العميل تعود بقيمة الفاتورة (مستحقة مجددًا) بدل بقاء التحصيل مرحّلًا كذبًا
    assert _account(factory, company_id, "1120").balance == sale_total


def test_pos_split_payment_void_reverses_correct_leg(api):
    c, factory = api
    company_id = _company_id(factory)
    branch = c.post("/company/branches", json={"name": "فرع"}).json()
    s1 = c.post("/safes", json={"name": "خزنة 1", "branch_id": branch["id"]}).json()
    s2 = c.post("/safes", json={"name": "خزنة 2", "branch_id": branch["id"]}).json()
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    p = _product(c, "POS-2", "2", 10, w["id"])

    r = c.post("/pos/checkout", json={
        "warehouse_id": w["id"],
        "items": [{"product_id": p["id"], "quantity": 1}],
        "payments": [
            {"method": "cash", "amount": "5", "safe_id": s1["id"]},
            {"method": "cash", "amount": "5", "safe_id": s2["id"]},
        ],
    })
    assert r.status_code == 201, r.text
    receipt = r.json()
    order_id = receipt["order_id"]
    payment_id = receipt["payment_id"]  # أول سند من الدفع المقسّم

    # قيد السطر الأول بمرجع SO-{id}-1 — الإلغاء يعكس هذا السطر فقط
    leg1 = _entries(factory, company_id, f"SO-{order_id}-1")
    assert len(leg1) == 1
    v = c.post(f"/payments/{payment_id}/void", json={})
    assert v.status_code == 200, v.text
    assert len(_entries(factory, company_id, f"VOID-{payment_id}")) == 1
    # قيد السطر الثاني لم يُمس
    assert len(_entries(factory, company_id, f"SO-{order_id}-2")) == 1


# ---------------------------------------------------------------- مسارات الصمت في عكس القيود (تدقيق 2026-11-18 مساءً)
def test_void_legacy_payment_with_null_reference_reverses(api):
    """سند قديم قيده بمرجع NULL ووصف «Payment {id}: …» — كان حارس ~LIKE يستبعه صمتًا
    (NOT LIKE على NULL = NULL) ويُلغي السند بلا عكس؛ الآن يُعكس."""
    c, factory = api
    company_id = _company_id(factory)
    safe, _acc = _branch_safe(api, "خزنة NULL-ref")
    r = c.post("/payments", json={
        "amount": "70", "method": "cash", "safe_id": safe["id"],
        "category_id": _receipt_category(c)["id"],
    })
    assert r.status_code == 201, r.text
    payment_id = r.json()["id"]
    # تلف المرجع لمحاكاة سند قديم قبل المرجع الحتمي — الوصف يبقى مرساة fallback 2
    db = factory()
    try:
        je = db.query(models.JournalEntry).filter(
            models.JournalEntry.company_id == company_id, models.JournalEntry.reference == f"PAY-{payment_id}"
        ).first()
        assert je is not None
        je.reference = None
        db.commit()
    finally:
        db.close()
    v = c.post(f"/payments/{payment_id}/void", json={})
    assert v.status_code == 200, v.text
    assert len(_entries(factory, company_id, f"VOID-{payment_id}")) == 1, "قيد بمرجع NULL كان يُتخطى صمتًا"


def _receipt_category(c):
    cat = c.post("/payment-categories", json={"name": "قبض عام", "kind": "receipt", "requires_party": False}).json()
    return cat


def test_void_party_balance_only_payment_succeeds_without_reversal(api):
    """سند طرف-بالرصيد بلا وجهة نقدية (لا قيد له عند الإنشاء) — الإلغاء ينجح بلا قيد عكس."""
    c, factory = api
    company_id = _company_id(factory)
    customer = c.post("/customers", json={"name": "عميل رصيد"}).json()
    r = c.post("/payments", json={"customer_id": customer["id"], "amount": "40", "method": "cash"})
    assert r.status_code == 201, r.text  # بلا safe/bank — سند رصيد بلا قيد
    payment_id = r.json()["id"]
    assert _entries(factory, company_id, f"PAY-{payment_id}") == []
    v = c.post(f"/payments/{payment_id}/void", json={})
    assert v.status_code == 200, v.text
    assert _entries(factory, company_id, f"VOID-{payment_id}") == []


def test_void_cash_location_payment_without_je_fails_loud(api):
    """سند بوجهة نقدية قيده غير قابل للتتبع (محاكاة بيانات قديمة فاسدة) — الإلغاء يُرفض 409
    بدل أن يعود رصيد النقدية دون قيد عكس (دفاتر كاذبة)، ولا يُلغى السند."""
    c, factory = api
    company_id = _company_id(factory)
    safe, _acc = _branch_safe(api, "خزنة يتيمة")
    customer = c.post("/customers", json={"name": "عميل يتيم"}).json()
    r = c.post("/payments", json={"customer_id": customer["id"], "amount": "25", "method": "cash", "safe_id": safe["id"]})
    assert r.status_code == 201, r.text
    payment_id = r.json()["id"]
    # اجعل القيد غير قابل للتتبع: بلا مرجع وبلا وصف مطابق
    db = factory()
    try:
        je = db.query(models.JournalEntry).filter(
            models.JournalEntry.company_id == company_id, models.JournalEntry.reference == f"PAY-{payment_id}"
        ).first()
        assert je is not None
        je.reference = None
        je.description = "قيد قديم ضائع المصدر"
        db.commit()
    finally:
        db.close()
    v = c.post(f"/payments/{payment_id}/void", json={})
    assert v.status_code == 409, v.text
    # السند لم يُلغَ (التراجع الذري) ولا قيد عكس وُجد
    db = factory()
    try:
        assert db.get(models.Payment, payment_id).status == "posted"
    finally:
        db.close()
    assert _entries(factory, company_id, f"VOID-{payment_id}") == []


# ---------------------------------------------------------------- المرحلة 4: مراكز التكلفة في الترحيل الآلي
def test_requires_cost_center_auto_defaults_to_general(api):
    """حساب يتطلب مركز تكلفة: الترحيل الآلي (POS) يستخدم مركز الشركة العام تلقائيًا
    بدل 422 يكسر العمليات اليومية — وكل سطور القيد تحمل المركز."""
    c, factory = api
    company_id = _company_id(factory)
    safe, _acc = _branch_safe(api, "خزنة CC")
    w = c.post("/warehouses", json={"name": "Main", "code": "W1"}).json()
    p = _product(c, "CC-1", "8", 10, w["id"])
    # ضع علامة requires_cost_center على حساب COGS مباشرة في القاعدة
    db = factory()
    try:
        cogs = db.query(models.ChartAccount).filter(
            models.ChartAccount.company_id == company_id, models.ChartAccount.code == "5100"
        ).first()
        cogs.requires_cost_center = True
        db.commit()
    finally:
        db.close()
    r = _pos_checkout(c, w["id"], p["id"], 1, safe["id"])
    assert r.status_code == 201, r.text  # كان 422 قبل الإصلاح
    db = factory()
    try:
        cc_ids = {cc.id for cc in db.query(models.CostCenter).filter(models.CostCenter.company_id == company_id).all()}
        assert cc_ids, "مركز عام مفقود — البذرة لم تعمل"
        cogs_items = (
            db.query(models.JournalItem)
            .join(models.ChartAccount, models.JournalItem.account_id == models.ChartAccount.id)
            .filter(models.ChartAccount.code == "5100")
            .all()
        )
        assert cogs_items and all(i.cost_center_id in cc_ids for i in cogs_items), "سطر COGS بلا مركز تكلفة"
    finally:
        db.close()


def test_payment_and_pos_thread_explicit_cost_center(api):
    """cost_center_id صريح في السند وPOS يُختم على كل سطور قيودهما."""
    c, factory = api
    company_id = _company_id(factory)
    safe, _acc = _branch_safe(api, "خزنة CC2")
    cc = c.post("/cost-centers", json={"code": "CC-BR1", "name": "فرع 1"}).json()
    customer = c.post("/customers", json={"name": "عميل CC"}).json()
    r = c.post("/payments", json={
        "customer_id": customer["id"], "amount": "33", "method": "cash", "safe_id": safe["id"],
        "cost_center_id": cc["id"],
    })
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    db = factory()
    try:
        je = db.query(models.JournalEntry).filter(
            models.JournalEntry.company_id == company_id, models.JournalEntry.reference == f"PAY-{pid}"
        ).first()
        assert je is not None and je.items
        assert all(i.cost_center_id == cc["id"] for i in je.items), "سند تجاهل مركز التكلفة"
    finally:
        db.close()

    w = c.post("/warehouses", json={"name": "W", "code": "W2"}).json()
    p = _product(c, "CC-2", "2", 10, w["id"])
    r2 = c.post("/pos/checkout", json={
        "warehouse_id": w["id"], "items": [{"product_id": p["id"], "quantity": 1}],
        "safe_id": safe["id"], "cost_center_id": cc["id"],
    })
    assert r2.status_code == 201, r2.text
    order_id = r2.json()["order_id"]
    db = factory()
    try:
        je = db.query(models.JournalEntry).filter(
            models.JournalEntry.company_id == company_id, models.JournalEntry.reference == f"SO-{order_id}"
        ).all()
        assert len(je) >= 2
        items = [i for e in je for i in e.items]
        assert items and all(i.cost_center_id == cc["id"] for i in items), "POS تجاهل مركز التكلفة"
    finally:
        db.close()


# ---------------------------------------------------------------- المرحلة 5: تنفيذ الموازنة عند الترحيل
def _budget_setup(api, month: int):
    """موازنة للسنة الحالية: حساب COGS 5100 بمبلغ 100 للشهر المطلوب."""
    c, factory = api
    company_id = _company_id(factory)
    import datetime as _dt
    year = _dt.date.today().year
    acc = _account(factory, company_id, "5100")
    b = c.post("/budgets", json={"year": year, "name": "موازنة اختبار", "lines": [
        {"account_id": acc.id, "month": month, "amount": "100"},
    ]}).json()
    return c, factory, company_id, acc, b, year


def test_budget_hard_mode_blocks_exceeding_entry(api):
    c, factory, company_id, acc, b, year = _budget_setup(api, __import__("datetime").date.today().month)
    c.put("/budgets/settings", json={"mode": "hard"})
    # قيد 150 > ميزانية 100 → 409 ولا يُثبت شيء
    r = c.post("/journal-entries", json={"description": "تجاوز", "items": [
        {"account_id": acc.id, "debit": "150", "credit": "0"},
        {"account_id": _account(factory, company_id, "1101").id, "debit": "0", "credit": "150"},
    ]})
    assert r.status_code == 409, r.text
    assert "تجاوز الموازنة" in r.text
    db = factory()
    try:
        assert db.query(models.JournalEntry).filter(models.JournalEntry.description == "تجاوز").first() is None
    finally:
        db.close()
    # قيد داخل الموازنة (80) → يمر، والثاني (50) يجعل المتوقع 130 > 100 → 409
    r2 = c.post("/journal-entries", json={"description": "داخل", "items": [
        {"account_id": acc.id, "debit": "80", "credit": "0"},
        {"account_id": _account(factory, company_id, "1101").id, "debit": "0", "credit": "80"},
    ]})
    assert r2.status_code == 201, r2.text
    r3 = c.post("/journal-entries", json={"description": "يجاوز بعد تراكم", "items": [
        {"account_id": acc.id, "debit": "50", "credit": "0"},
        {"account_id": _account(factory, company_id, "1101").id, "debit": "0", "credit": "50"},
    ]})
    assert r3.status_code == 409, r3.text


def test_budget_warn_mode_allows_and_off_ignores(api):
    c, factory, company_id, acc, b, year = _budget_setup(api, __import__("datetime").date.today().month)
    # warn: تجاوز يمر (تحذير في السجل فقط)
    c.put("/budgets/settings", json={"mode": "warn"})
    r = c.post("/journal-entries", json={"description": "تحذير", "items": [
        {"account_id": acc.id, "debit": "500", "credit": "0"},
        {"account_id": _account(factory, company_id, "1101").id, "debit": "0", "credit": "500"},
    ]})
    assert r.status_code == 201, r.text
    # off (الافتراضي لشركة جديدة): تجاوز يمر بلا أي تقييم
    c.put("/budgets/settings", json={"mode": "off"})
    r2 = c.post("/journal-entries", json={"description": "وضع off", "items": [
        {"account_id": acc.id, "debit": "900", "credit": "0"},
        {"account_id": _account(factory, company_id, "1101").id, "debit": "0", "credit": "900"},
    ]})
    assert r2.status_code == 201, r2.text
    s = c.get("/budgets/settings").json()
    assert s["mode"] == "off"


def test_budget_checks_pending_entry_at_approval(api):
    """القيد المعلق (maker-checker: موظف فوق عتبة الشركة) لا يُفحص عند الإنشاء —
    يُفحص عند الاعتماد في hard فيُرفض 409 بدل تجاوز الموازنة."""
    c, factory, company_id, acc, b, year = _budget_setup(api, __import__("datetime").date.today().month)
    c.put("/budgets/settings", json={"mode": "hard"})
    # عتبة اعتماد للشركة: 100 — قيد الموظف فوقها يصبح معلقًا
    db = factory()
    try:
        db.query(models.Company).filter(models.Company.id == company_id).update({"je_approval_threshold": 100})
        db.commit()
    finally:
        db.close()
    # موظف staff بصلاحية إنشاء القيود (maker) — يحتاج فرعًا واحدًا على الأقل
    branch = c.post("/company/branches", json={"name": "فرع القيود"}).json()
    sec = c.post("/access-sections", json={"code": "je-staff", "name": "قيود"}).json()
    c.put(f"/access-sections/{sec['id']}/permissions", json={"permission_codes": ["accounting.journal.create", "accounting.journal.view"]})
    u = c.post("/auth/users", json={"username": "jemaker", "password": "long-password-123", "role": "staff", "branch_ids": [branch["id"]]})
    assert u.status_code == 201, u.text
    c.put(f"/auth/users/{u.json()['id']}/section", json={"section_id": sec["id"]})
    staff_token = c.post("/auth/login", data={"username": "jemaker", "password": "long-password-123"}).json()["access_token"]
    staff = TestClient(app)
    staff.headers["Authorization"] = f"Bearer {staff_token}"

    r = staff.post("/journal-entries", json={
        "description": "معلق متجاوز",
        "items": [
            {"account_id": acc.id, "debit": "300", "credit": "0"},
            {"account_id": _account(factory, company_id, "1101").id, "debit": "0", "credit": "300"},
        ],
    })
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "pending_approval"
    je_id = r.json()["id"]
    # اعتماد المدير يرفضه (300 > 100)
    v = c.post(f"/journal-entries/{je_id}/approve", json={})
    assert v.status_code == 409, v.text
    assert "تجاوز الموازنة" in v.text
    # القيد ما زال معلقًا (لم يُعتمد)
    db = factory()
    try:
        assert db.get(models.JournalEntry, je_id).status == "pending_approval"
    finally:
        db.close()


# ---------------------------------------------------------------- G3: صرف الرواتب نقديًا
def _posted_run(c, name: str, salary: str):
    emp = c.post("/hr/employees", json={"full_name": name, "basic_salary": salary}).json()
    c.post(f"/hr/employees/{emp['id']}/contracts", json={"start_date": "2026-01-01", "basic_salary": salary})
    import datetime as _dt
    now = _dt.datetime.now()
    run = c.post("/hr/payroll-runs", json={"year": now.year, "month": now.month}).json()
    if run.get("status") == "draft":
        run = c.post(f"/hr/payroll-runs/{run['id']}/recalculate", json={}).json()
    run = c.post(f"/hr/payroll-runs/{run['id']}/post", json={"note": None}).json()
    return run


def test_payroll_pay_posts_2140_vs_cash_and_void_reopens(api):
    c, factory = api
    company_id = _company_id(factory)
    safe, safe_acc_id = _branch_safe(api, "خزينة الرواتب")
    run = _posted_run(c, "موظف الصرف", "3000")
    assert run["status"] == "posted"
    net = Decimal(str(run["total_net"]))
    assert net > 0

    r = c.post(f"/hr/payroll-runs/{run['id']}/pay", json={"safe_id": safe["id"]})
    assert r.status_code == 200, r.text
    out = r.json()
    pid = out["paid_payment_id"]
    assert pid is not None

    # سند صرف مسجل + قيد يُقفل 2140 مقابل الخزنة
    db = factory()
    try:
        pay = db.get(models.Payment, pid)
        assert pay.kind == "payment" and pay.reference == f"HRPAY-{run['id']}"
        je = db.query(models.JournalEntry).filter(
            models.JournalEntry.company_id == company_id,
            models.JournalEntry.reference == f"PAY-{pid}",
        ).first()
        assert je is not None
        items = {i.account_id: (i.debit, i.credit) for i in je.items}
        payable = db.query(models.ChartAccount).filter(
            models.ChartAccount.company_id == company_id, models.ChartAccount.code == "2140"
        ).first()
        cash = db.get(models.ChartAccount, safe_acc_id)
        assert items[payable.id] == (net, Decimal("0"))
        assert items[cash.id] == (Decimal("0"), net)
        safe_balance = db.get(models.Safe, safe["id"]).balance
    finally:
        db.close()
    assert safe_balance == -net  # خزينة افتتاحية صفرية

    # قائمة المسيرات تعرض سند الصرف
    runs = c.get("/hr/payroll-runs").json()
    assert any(rr["id"] == run["id"] and rr["paid_payment_id"] == pid for rr in runs)

    # إلغاء السند → المسير يعود قابلاً للصرف والخزنة تُعاد
    v = c.post(f"/payments/{pid}/void", json={})
    assert v.status_code == 200, v.text
    runs = c.get("/hr/payroll-runs").json()
    assert any(rr["id"] == run["id"] and rr["paid_payment_id"] is None for rr in runs)
    db = factory()
    try:
        assert db.get(models.Safe, safe["id"]).balance == Decimal("0")
    finally:
        db.close()
    # إعادة الصرف بعد الإلغاء تعمل
    r2 = c.post(f"/hr/payroll-runs/{run['id']}/pay", json={"safe_id": safe["id"]})
    assert r2.status_code == 200, r2.text


def test_payroll_pay_requires_posted_run(api):
    c, _factory = api
    safe, _acc = _branch_safe(api, "خزينة صرف 2")
    emp = c.post("/hr/employees", json={"full_name": "موظف 2", "basic_salary": "2000"}).json()
    c.post(f"/hr/employees/{emp['id']}/contracts", json={"start_date": "2026-01-01", "basic_salary": "2000"})
    import datetime as _dt
    now = _dt.datetime.now()
    run = c.post("/hr/payroll-runs", json={"year": now.year, "month": now.month}).json()
    # الصرف قبل الترحيل مرفوض
    r = c.post(f"/hr/payroll-runs/{run['id']}/pay", json={"safe_id": safe["id"]})
    assert r.status_code == 409, r.text


def test_payroll_pay_twice_rejected(api):
    c, _factory = api
    safe, _acc = _branch_safe(api, "خزينة صرف 3")
    run = _posted_run(c, "موظف 3", "1500")
    pay1 = c.post(f"/hr/payroll-runs/{run['id']}/pay", json={"safe_id": safe["id"]})
    assert pay1.status_code == 200, pay1.text
    pay2 = c.post(f"/hr/payroll-runs/{run['id']}/pay", json={"safe_id": safe["id"]})
    assert pay2.status_code == 409, "الصرف المزدوج مرفوض"


def test_payroll_pay_without_cash_location_rejected(api):
    c, _factory = api
    run = _posted_run(c, "موظف 4", "1500")
    r = c.post(f"/hr/payroll-runs/{run['id']}/pay", json={})
    assert r.status_code == 422, "الصرف بلا خزينة/بنك مرفوض"
    r = c.post(f"/hr/payroll-runs/{run['id']}/pay", json={"safe_id": 999999})
    assert r.status_code == 422, "خزينة وهمية مرفوضة"
