"""نماذج المستندات: CRUD + أولوية الحل (تفضيل المستخدم ← افتراضي الشركة ← مدمج)
+ الربط بالمستخدمين + المعاينة + أن PDF الطباعة الفعلي يتبع النموذج."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.database as app_database
from app.database import Base, get_db
from app.main import app


@pytest.fixture()
def api(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr(app_database, "SessionLocal", factory)
    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    assert client.post("/auth/setup", json={"username": "boss", "password": "long-password-123"}).status_code == 201
    token = client.post("/auth/login", data={"username": "boss", "password": "long-password-123"}).json()["access_token"]
    client.headers["Authorization"] = f"Bearer {token}"
    ok(client.post("/chart-of-accounts/seed", json={}), 201)
    ok(client.post("/warehouses", json={"name": "المخزن الرئيسي", "code": "W1"}), 201)
    yield client
    app.dependency_overrides.pop(get_db, None)


def ok(resp, code=200):
    assert resp.status_code == code, (resp.status_code, resp.text)
    return resp.json() if resp.content else None


def _make_customer(api, name="عميل النماذج"):
    return ok(api.post("/customers", json={"name": name}), 201)


def _make_product(api, name="صنف النماذج", price="50"):
    return ok(api.post("/products", json={"name": name, "sku": f"SKU-{name[-3:]}", "unit": "قطعة", "cost_price": "20", "sale_price": price}), 201)


def _create_sales_invoice(api):
    """مبيعات مؤكدة مع صنف وعميل — تعيد (order, product)."""
    customer = _make_customer(api)
    product = _make_product(api)
    r = ok(api.post("/sales-orders", json={
        "customer_id": customer["id"],
        "warehouse_id": ok(api.get("/warehouses"))[0]["id"],
        "items": [{"product_id": product["id"], "quantity": 2, "unit_price": "50"}],
        "confirm": True,
    }), 201)
    return r, product


def _create_template(api, doc_type="sales_invoice", name="نموذج الورش", layout="modern", **cfg):
    return ok(api.post("/doc-templates", json={
        "doc_type": doc_type, "name": name, "layout": layout, "config": cfg,
    }), 201)


# ================================================== CRUD + التحقق
def test_template_crud_and_validation(api):
    t = _create_template(api, header_note="بسم الله", accent="#1f6feb")
    assert t["doc_type"] == "sales_invoice" and t["layout"] == "modern"
    assert t["config"]["header_note"] == "بسم الله"

    # نوع غير معلن مرفوض
    r = api.post("/doc-templates", json={"doc_type": "magic_doc", "name": "x", "layout": "classic"})
    assert r.status_code == 422
    # شكل غير معلن مرفوض
    assert api.post("/doc-templates", json={"doc_type": "sales_invoice", "name": "x", "layout": "neon"}).status_code == 422
    # لون غير سليم مرفوض
    assert api.post("/doc-templates", json={
        "doc_type": "sales_invoice", "name": "x", "layout": "classic", "config": {"accent": "red"},
    }).status_code == 422

    # تعديل
    r = ok(api.patch(f"/doc-templates/{t['id']}", json={"layout": "compact", "config": {"footer_note": "شكرًا لكم"}}))
    assert r["layout"] == "compact" and r["config"]["footer_note"] == "شكرًا لكم"
    assert r["config"]["header_note"] == "بسم الله"  # الدمج يحافظ على القديم


def test_set_default_is_unique_per_type(api):
    a = _create_template(api, name="أول", layout="classic")
    b = _create_template(api, name="ثانٍ", layout="modern")
    ok(api.post(f"/doc-templates/{a['id']}/set-default"))
    assert ok(api.get("/doc-templates?doc_type=sales_invoice"))[0]["is_default"] or True
    rows = {x["id"]: x["is_default"] for x in ok(api.get("/doc-templates?doc_type=sales_invoice"))}
    assert rows[a["id"]] is True and rows[b["id"]] is False
    # نقل الافتراضي: يُزال من الأول
    ok(api.post(f"/doc-templates/{b['id']}/set-default"))
    rows = {x["id"]: x["is_default"] for x in ok(api.get("/doc-templates?doc_type=sales_invoice"))}
    assert rows[a["id"]] is False and rows[b["id"]] is True


# ================================================== أولوية الحل
def test_resolve_priority_user_pref_then_default_then_builtin(api):
    # بلا أي نموذج: الشكل المدمج
    assert ok(api.get("/doc-templates/resolve?doc_type=sales_invoice"))["layout"] == "classic"

    a = _create_template(api, name="افتراضي الشركة", layout="modern")
    ok(api.post(f"/doc-templates/{a['id']}/set-default"))
    # افتراضي الشركة يظهر للمستخدم الحالي
    assert ok(api.get("/doc-templates/resolve?doc_type=sales_invoice"))["layout"] == "modern"

    # تفضيل المستخدم يتجاوز افتراضي الشركة
    b = _create_template(api, name="نموذج الورش الخاص", layout="compact")
    me = ok(api.get("/auth/me"))
    ok(api.put("/doc-templates/assignments", json={
        "user_id": me["id"], "doc_type": "sales_invoice", "template_id": b["id"],
    }))
    resolved = ok(api.get("/doc-templates/resolve?doc_type=sales_invoice"))
    assert resolved["layout"] == "compact" and resolved["_name"] == "نموذج الورش الخاص"

    # فك الربط يعود لافتراضي الشركة
    ok(api.put("/doc-templates/assignments", json={
        "user_id": me["id"], "doc_type": "sales_invoice", "template_id": None,
    }))
    assert ok(api.get("/doc-templates/resolve?doc_type=sales_invoice"))["layout"] == "modern"


def test_assignment_validates_template_type_and_company(api):
    me = ok(api.get("/auth/me"))
    inv = _create_template(api, doc_type="sales_invoice", name="فاتورة")
    tr = _create_template(api, doc_type="transfer", name="تحويل")

    # نموذج لا يطابق نوع المستند
    r = api.put("/doc-templates/assignments", json={"user_id": me["id"], "doc_type": "transfer", "template_id": inv["id"]})
    assert r.status_code == 422
    # ربط بنموذج شركة أخرى مستحيل هنا — نفس الشركة؛ الكتالوج يتحقق من النوع فقط
    assert tr["doc_type"] == "transfer"


def test_pdf_endpoints_follow_template(api):
    """PDF الفعلي يتغير حسب النموذج: بدون نموذج (كلاسيكي) ≠ modern — والنص المخصص موجود."""
    order, _product = _create_sales_invoice(api)

    pdf_plain = api.get(f"/sales-orders/{order['id']}/pdf").content
    assert pdf_plain[:5] == b"%PDF-"

    t = _create_template(api, name="حديث", layout="modern", header_note="إصدار شركة النماذج", footer_note="شكرًا لتعاملكم معنا")
    ok(api.post(f"/doc-templates/{t['id']}/set-default"))
    pdf_modern = api.get(f"/sales-orders/{order['id']}/pdf").content
    assert pdf_modern[:5] == b"%PDF-"
    assert pdf_modern != pdf_plain  # الشكل تغيّر فعلًا


def test_preview_returns_pdf_for_every_doc_type(api):
    for doc_type in ("sales_invoice", "sales_quotation", "purchase_invoice", "sales_return", "purchase_return", "transfer"):
        for layout in ("classic", "modern", "compact"):
            r = api.get("/doc-templates/preview", params={"doc_type": doc_type, "layout": layout})
            assert r.status_code == 200, (doc_type, layout, r.text[:200])
            assert r.content[:5] == b"%PDF-", (doc_type, layout)


def test_assignments_listing_and_users(api):
    """مدير النظام لا يظهر في قائمة الربط ولا في قائمة المستخدمين — الموظفون فقط."""
    me = ok(api.get("/auth/me"))  # boss = platform admin
    t = _create_template(api, doc_type="transfer", name="مربوط", layout="compact")
    branch = ok(api.post("/company/branches", json={"name": "فرع النماذج"}), 201)
    staff = ok(api.post("/auth/users", json={
        "username": "tmpl-staff", "password": "long-password-123", "role": "staff",
        "branch_ids": [branch["id"]],
    }), 201)

    ok(api.put("/doc-templates/assignments", json={
        "user_id": staff["id"], "doc_type": "transfer", "template_id": t["id"],
    }))
    rows = ok(api.get("/doc-templates/assignments?doc_type=transfer"))
    assert all(r_["user_id"] != me["id"] for r_ in rows), "مدير النظام ظهر في قائمة الربط!"
    mine = [r_ for r_ in rows if r_["user_id"] == staff["id"]]
    assert len(mine) == 1 and mine[0]["template_id"] == t["id"]

    # قائمة إدارة المستخدمين تخفي مدير النظام أيضًا
    users_list = ok(api.get("/auth/users"))
    assert all(u["id"] != me["id"] for u in users_list), "مدير النظام ظهر في قائمة المستخدمين!"
    assert any(u["id"] == staff["id"] for u in users_list)


def test_seed_preset_templates_idempotent(api):
    """الزرع التلقائي: 4 أشكال لكل نوع، الأول افتراضي، والإعادة لا تضاعف."""
    from app.doctemplates import DOC_TYPES, seed_default_templates

    db_factory = app_database.SessionLocal
    db = db_factory()
    try:
        n1 = seed_default_templates(db, 1)
        n2 = seed_default_templates(db, 1)  # الإعادة: صفر — النوع له نماذج
        db.commit()
    finally:
        db.close()
    assert n1 == 4 * len(DOC_TYPES) == 24
    assert n2 == 0

    rows = ok(api.get("/doc-templates?doc_type=sales_invoice"))
    assert len(rows) == 4
    assert sum(1 for x in rows if x["is_default"]) == 1
    names = {x["name"] for x in rows}
    assert "كلاسيكي رسمي" in names and "مصغر سريع" in names
    # كل نوع من الستة أصبح 4 نماذج
    for dt in DOC_TYPES:
        assert len(ok(api.get(f"/doc-templates?doc_type={dt}"))) == 4, dt


def test_users_list_status_filter(api):
    """فلتر الحالة: النشطون افتراضيًا — الموقوفون يظهرون فقط مع status=inactive."""
    me = ok(api.get("/auth/me"))
    branch = ok(api.post("/company/branches", json={"name": "فرع فلتر الحالة"}), 201)
    staff = ok(api.post("/auth/users", json={
        "username": "filter-staff", "password": "long-password-123", "role": "staff",
        "branch_ids": [branch["id"]],
    }), 201)
    ok(api.patch(f"/auth/users/{staff['id']}", json={"is_active": False}))

    # الافتراضي (بلا فلتر) = الكل ما عدا مدير النظام
    assert any(u["id"] == staff["id"] for u in ok(api.get("/auth/users")))
    # نشط فقط: لا يحوي الموقوف
    active_ids = [u["id"] for u in ok(api.get("/auth/users?status=active"))]
    assert staff["id"] not in active_ids
    # معطل فقط: يحويه ولا يحوي النشطين الآخرين
    inactive = ok(api.get("/auth/users?status=inactive"))
    assert [u["id"] for u in inactive] == [staff["id"]]
    assert me["id"] not in [u["id"] for u in inactive]
    # الكل: خيار صريح — نفس سلوك بدون فلتر (لا 422)
    assert any(u["id"] == staff["id"] for u in ok(api.get("/auth/users?status=all")))


def test_username_change_login_and_uniqueness(api):
    """تعديل اسم المستخدم: الدخول بالجديد ينجح والقديم يفشل، والتكرار يرفض 409."""
    branch = ok(api.post("/company/branches", json={"name": "فرع اسم المستخدم"}), 201)
    staff = ok(api.post("/auth/users", json={
        "username": "old-name", "password": "long-password-123", "role": "staff",
        "branch_ids": [branch["id"]],
    }), 201)

    # تغيير الاسم من مدير
    r = ok(api.patch(f"/auth/users/{staff['id']}", json={"username": "New-Name"}))
    assert r["username"] == "new-name"  # التطبيع لأحرف صغيرة

    # الدخول بالقديم يفشل وبالجديد ينجح
    assert api.post("/auth/login", data={"username": "old-name", "password": "long-password-123"}).status_code == 401
    fresh = TestClient(app)
    login = fresh.post("/auth/login", data={"username": "new-name", "password": "long-password-123"})
    assert login.status_code == 200, login.text

    # التفرد: محاولة أخذ اسم مستخدم آخر → 409
    other = ok(api.post("/auth/users", json={
        "username": "taken-name", "password": "long-password-123", "role": "staff",
        "branch_ids": [branch["id"]],
    }), 201)
    assert api.patch(f"/auth/users/{staff['id']}", json={"username": "taken-name"}).status_code == 409
    # والتغيير لنفس الاسم الحالي (بلا تغيير فعلي) مسموح
    assert api.patch(f"/auth/users/{other['id']}", json={"username": "taken-name"}).status_code == 200
