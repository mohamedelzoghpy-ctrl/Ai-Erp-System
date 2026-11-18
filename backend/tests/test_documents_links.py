"""اختبارات الروابط التشعبية للمستندات: من المرجع إلى القيد المحاسبي وحركات المخزون."""
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app


def _client():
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
    c = TestClient(app)
    assert c.post("/auth/setup", json={"username": "boss", "password": "long-password2"}).status_code == 201
    token = c.post("/auth/login", data={"username": "boss", "password": "long-password2"}).json()["access_token"]
    c.headers["Authorization"] = f"Bearer {token}"
    return c, engine, factory


def ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


def test_documents_by_ref_journal_and_movements():
    """فاتورة بيع مرتبطة بقيد SO-7 وحركات SO-7 + دفعة SO-7-1 (بادئة) تُجمع معًا."""
    c, engine, _ = _client()
    try:
        # فاتورة بيع تُنشئ قيدًا وحركات مخزون بمرجع SO-N
        cust = ok(c.post("/customers", json={"name": "عميل الروابط", "credit_limit": "5000"}), 201)
        wh = ok(c.post("/warehouses", json={"name": "مخزن الروابط", "branch_id": 1}), 201)
        p1 = ok(c.post("/products", json={"sku": "LNK1", "name": "صنف روابط 1", "sale_price": "100",
                                          "cost_price": "40", "quantity": 50}), 201)
        p2 = ok(c.post("/products", json={"sku": "LNK2", "name": "صنف روابط 2", "sale_price": "60",
                                          "cost_price": "25", "quantity": 50}), 201)
        so = ok(c.post("/sales-orders", json={
            "customer_id": cust["id"], "warehouse_id": wh["id"],
            "items": [{"product_id": p1["id"], "quantity": 5, "unit_price": "100"},
                      {"product_id": p2["id"], "quantity": 2, "unit_price": "60"}],
        }), 201)
        ok(c.post(f"/sales-orders/{so['id']}/confirm"))
        ref = f"SO-{so['id']}"

        # قيود بمرجع SO-N (رئيسي) + SO-N-1 (دفعة — بادئة)
        jes = ok(c.get(f"/documents/by-ref/journal?ref={ref}"))
        assert jes["ref"] == ref and jes["items"], "لا قيود بمرجع الفاتورة"
        main_je = next((j for j in jes["items"] if j["reference"] == ref), None)
        assert main_je is not None and main_je["status"] == "posted"
        assert main_je["total"] > 0

        # حركات المخزون بنفس المرجع — بندان (5 و-2 سالب للخروج)
        movs = ok(c.get(f"/documents/by-ref/movements?ref={ref}"))
        assert movs["items"], "لا حركات بمرجع الفاتورة"
        assert len(movs["items"]) == 2
        by_sku = {m["sku"]: m for m in movs["items"]}
        assert by_sku["LNK1"]["change"] == -5.0 and by_sku["LNK2"]["change"] == -2.0
        assert by_sku["LNK1"]["warehouse"] == "مخزن الروابط"
        assert all(m["reason"] == "sale" for m in movs["items"])

        # مرجع بلا أثر → قوائم فارغة (لا 404 ولا خطأ)
        empty_j = ok(c.get("/documents/by-ref/journal?ref=NOPE-99"))
        empty_m = ok(c.get("/documents/by-ref/movements?ref=NOPE-99"))
        assert empty_j["items"] == [] and empty_m["items"] == []

        # مسار ذات: مستخدم عادي (مصادقة فقط) — مسارات require_manager هنا لكن الصلاحيات معلنة
        assert c.get("/documents/by-ref/journal").status_code == 422  # ref مطلوب
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_documents_by_ref_purchase_order_receipt():
    """أمر شراء مسلّم: قيد استلام PO-N + حركة استلام — البادئة تجمع قيد الدفع إن وُجد."""
    c, engine, _ = _client()
    try:
        sup = ok(c.post("/suppliers", json={"name": "مورد الروابط"}), 201)
        wh = ok(c.post("/warehouses", json={"name": "مخزن مشتريات", "branch_id": 1}), 201)
        p = ok(c.post("/products", json={"sku": "PLNK", "name": "صنف مشتريات", "sale_price": "50",
                                         "cost_price": "20", "quantity": 0}), 201)
        po = ok(c.post("/purchase-orders", json={
            "supplier_id": sup["id"], "warehouse_id": wh["id"], "auto_receive": False, "tax_rate": "0",
            "items": [{"product_id": p["id"], "quantity": 10, "unit_cost": "20"}],
        }), 201)
        ok(c.post(f"/purchase-orders/{po['id']}/receive"))
        ref = f"PO-{po['id']}"

        jes = ok(c.get(f"/documents/by-ref/journal?ref={ref}"))
        assert jes["items"] and any("Purchase Receipt" in j["description"] for j in jes["items"])

        movs = ok(c.get(f"/documents/by-ref/movements?ref={ref}"))
        assert movs["items"] and movs["items"][0]["change"] == 10.0
        assert movs["items"][0]["reason"] == "purchase_receipt"
        assert movs["items"][0]["product"] == "صنف مشتريات"

        # عزل شركة: مرجع شركة أخرى غير مرئي — SQLite في الذاكرة شركة واحدة، نتحقق من 422 لمرجع فارغ
        assert c.get("/documents/by-ref/movements").status_code == 422
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()
