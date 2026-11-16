"""اختبارات صندوق الإشعارات + دفع تنبيهات المجدول للإدارة + مؤشر الموازنة باللوحة."""
from decimal import Decimal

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


def test_notifications_box_and_manual_run_notifies():
    """التشغيل اليدوي للتنبيهات يُشعر الإدارة · الصندوق: قراءة/تعليم/تعليم الكل · بلا تكرار مُزعج."""
    c, engine, _ = _client()
    try:
        # عميل تجاوز حد الائتماني
        cust = ok(c.post("/customers", json={"name": "عميل إشعار", "credit_limit": "500"}), 201)
        wh = ok(c.post("/warehouses", json={"name": "مخزن إشعارات", "branch_id": 1}), 201)
        p = ok(c.post("/products", json={"sku": "NTF1", "name": "صنف إشعار", "sale_price": "100",
                                         "cost_price": "40", "quantity": 100}), 201)
        so = ok(c.post("/sales-orders", json={
            "customer_id": cust["id"], "warehouse_id": wh["id"],
            "items": [{"product_id": p["id"], "quantity": 9, "unit_price": "100"}],
        }), 201)
        ok(c.post(f"/sales-orders/{so['id']}/confirm"))
        ok(c.post("/reports/alerts/rules", json={"name": "ائتمان إشعارات", "kind": "credit_limit", "config": {}}), 201)

        # الصندوق فارغ قبل التشغيل
        assert ok(c.get("/notifications"))["unread"] == 0

        # تشغيل يدوي → إشعار للإدارة (المستخدم الحالي admin)
        run = ok(c.post("/reports/alerts/run"))
        assert run["total_triggered"] == 1

        box = ok(c.get("/notifications"))
        assert box["unread"] == 1
        item = box["items"][0]
        assert item["kind"] == "alert" and "ائتمان إشعارات" in item["title"]
        assert item["link"] == "/reports/exec?tab=alerts"  # ربط الإشعار بصفحه
        assert "عميل إشعار" in item["body"]

        # تشغيل ثانٍ بنفس البنود → لا إشعار مكرر
        ok(c.post("/reports/alerts/run"))
        assert ok(c.get("/notifications"))["unread"] == 1

        # تعليم مقروء → يختفي من غير المقروء
        ok(c.post(f"/notifications/{item['id']}/read"))
        assert ok(c.get("/notifications"))["unread"] == 0
        assert ok(c.get("/notifications", params={"unread": 0}))["unread"] == 0

        # تعليم الكل على دفعة جديدة
        cust2 = ok(c.post("/customers", json={"name": "عميل إشعار 2", "credit_limit": "100"}), 201)
        so2 = ok(c.post("/sales-orders", json={
            "customer_id": cust2["id"], "warehouse_id": wh["id"],
            "items": [{"product_id": p["id"], "quantity": 5, "unit_price": "100"}],
        }), 201)
        ok(c.post(f"/sales-orders/{so2['id']}/confirm"))
        ok(c.post("/reports/alerts/run"))  # بنود جديدة (عميل 2) → إشعار جديد
        assert ok(c.get("/notifications"))["unread"] >= 1
        marked = ok(c.post("/notifications/read-all"))
        assert marked["marked"] >= 1
        assert ok(c.get("/notifications"))["unread"] == 0

        # إشعار مستخدم آخر غير مرئي (عزل): أنشئ مستخدمًا وأتحقق من فراغ صندوقه
        other = ok(c.post("/auth/users", json={
            "username": "manager2", "password": "other-pass99", "full_name": "مدير ثانٍ", "role": "manager",
        }), 201)
        token2 = c.post("/auth/login", data={"username": "manager2", "password": "other-pass99"}).json()["access_token"]
        c.headers["Authorization"] = f"Bearer {token2}"
        assert ok(c.get("/notifications"))["unread"] == 0
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_exec_budget_snapshot_indicator():
    """اللوحة التنفيذية تعرض مؤشر تحقق موازنة السنة الحالية لهذا الشهر."""
    c, engine, _ = _client()
    try:
        accs = {a["code"]: a for a in ok(c.get("/chart-of-accounts"))}
        rev, exp = accs["4101"], accs["5100"]

        # بلا موازنة → مؤشر None
        assert ok(c.get("/reports/exec"))["budget"] is None

        # موازنة السنة الحالية: شهر الحالي ميزانية 1000
        from datetime import date
        today = date.today()
        b = ok(c.post("/budgets", json={"year": today.year, "lines": [
            {"account_id": rev["id"], "month": today.month, "amount": "1000"},
            {"account_id": exp["id"], "month": today.month, "amount": "200"},
        ]}), 201)
        assert b["lines_count"] == 2

        # فعلي هذا الشهر: إيراد 600 (قيود مُرحّلة عبر بيع نقطي… أبسط: قيد مباشر بمحرك)
        from app.accounting import AccountingEngine
        from app import models as _models
        db = None
        from sqlalchemy.orm import sessionmaker as sm
        db = (sm(bind=engine))()
        company_id = db.query(_models.Company.id).first()[0]  # type: ignore[attr-defined]
        cash = db.query(_models.ChartAccount).filter(_models.ChartAccount.code == "1111").first()
        AccountingEngine.create_entry(db=db, company_id=company_id, user_id=1, description="إيراد الشهر",
                                      items=[{"account_id": cash.id, "debit": "600", "credit": "0"},
                                             {"account_id": rev["id"], "debit": "0", "credit": "600"}])
        db.commit()
        db.close()

        d = ok(c.get("/reports/exec"))
        snap = d["budget"]
        assert Decimal(str(snap["month_budget"])) == Decimal("1200")  # 1000 إيراد + 200 مصروف
        assert Decimal(str(snap["month_actual"])) == Decimal("600")  # إيراد 600 + مصروف صفر
        assert snap["utilization_pct"] is not None
        assert 0 < snap["utilization_pct"] < 200
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_ops_digest_daily_with_items_and_links(monkeypatch):
    """الملخص التشغيلي اليومي: أوامر شراء مسودة + قيود معلقة + رخصة قريبة —
    يُرسل مرة واحدة يوميًا (بلا تكرار) ويرتبط بصفحة أول بند."""
    c, engine, factory = _client()
    import app.scheduler as _scheduler_mod
    monkeypatch.setattr(_scheduler_mod, "_get_session_factory", lambda: factory)
    import app.scheduler as scheduler
    from app import models as _models
    try:
        # بند 1: أمر شراء مسودة (لا استلام تلقائي)
        sup = ok(c.post("/suppliers", json={"name": "مورد الملخص"}), 201)
        wh = ok(c.post("/warehouses", json={"name": "مخزن الملخص", "branch_id": 1}), 201)
        p = ok(c.post("/products", json={"sku": "OPS1", "name": "صنف ملخص", "sale_price": "50",
                                         "cost_price": "20", "quantity": 0}), 201)
        po = ok(c.post("/purchase-orders", json={
            "supplier_id": sup["id"], "warehouse_id": wh["id"], "auto_receive": False,
            "items": [{"product_id": p["id"], "quantity": 5, "unit_cost": "20"}],
        }), 201)

        # بند 2: قيد محاسبي بانتظار الاعتماد
        from app.accounting import AccountingEngine
        db = factory()
        company_id = db.query(_models.Company.id).first()[0]  # type: ignore[attr-defined]
        cash = db.query(_models.ChartAccount).filter(_models.ChartAccount.code == "1111").first()
        AccountingEngine.create_entry(
            db=db, company_id=company_id, user_id=1, description="قيد بانتظار الاعتماد",
            status="pending_approval",
            items=[{"account_id": cash.id, "debit": "100", "credit": "0"},
                   {"account_id": cash.id, "debit": "0", "credit": "100"}],
        )
        # بند 3: رخصة تنتهي خلال 10 أيام
        from datetime import date, timedelta
        comp = db.query(_models.Company).first()  # type: ignore[attr-defined]
        comp.license_until = date.today() + timedelta(days=10)  # type: ignore[union-attr]
        db.commit()
        db.close()

        # بلا قواعد تنبيه نشطة — الملخص يعمل وحده
        result = scheduler.run_scheduled_alerts()
        assert result.get("ops_digests") == 1
        box = ok(c.get("/notifications"))
        digest = next(n for n in box["items"] if n["kind"] == "ops_digest")
        assert "أوامر شراء بانتظار الاستلام: 1" in digest["body"]
        assert "بانتظار الاعتماد: 1" in digest["body"]
        assert "تنتهي خلال 10 يوم" in digest["body"]
        assert digest["link"] == "/purchase-orders"  # أول بند يحدد الرابط

        # مضاد للسبام: الدورة الثانية بنفس اليوم لا تكرر
        scheduler.run_scheduled_alerts()
        digests = [n for n in ok(c.get("/notifications"))["items"] if n["kind"] == "ops_digest"]
        assert len(digests) == 1
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_ops_digest_silent_when_nothing_pending(monkeypatch):
    """بلا بنود مستحقة (لا مسودات · لا قيود معلقة · رخصة بعيدة) → لا ملخص أصلًا."""
    c, engine, factory = _client()
    import app.scheduler as _scheduler_mod
    monkeypatch.setattr(_scheduler_mod, "_get_session_factory", lambda: factory)
    import app.scheduler as scheduler
    from app import models as _models
    try:
        from datetime import date, timedelta
        db = factory()
        comp = db.query(_models.Company).first()  # type: ignore[attr-defined]
        comp.license_until = date.today() + timedelta(days=365)  # type: ignore[union-attr]
        db.commit()
        db.close()
        result = scheduler.run_scheduled_alerts()
        assert "ops_digests" not in result
        assert all(n["kind"] != "ops_digest" for n in ok(c.get("/notifications"))["items"])
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_delete_notification_and_clear_read():
    """حذف إشعار فردي · مسح المقروءة فقط · عزل الحذف (إشعار مستخدم آخر 404)."""
    c, engine, _ = _client()
    try:
        # إشعاران من تشغيلين ببنود مختلفة
        cust = ok(c.post("/customers", json={"name": "عميل حذف", "credit_limit": "100"}), 201)
        wh = ok(c.post("/warehouses", json={"name": "مخزن حذف", "branch_id": 1}), 201)
        p = ok(c.post("/products", json={"sku": "DEL1", "name": "صنف حذف", "sale_price": "100",
                                         "cost_price": "40", "quantity": 100}), 201)
        so = ok(c.post("/sales-orders", json={
            "customer_id": cust["id"], "warehouse_id": wh["id"],
            "items": [{"product_id": p["id"], "quantity": 5, "unit_price": "100"}],
        }), 201)
        ok(c.post(f"/sales-orders/{so['id']}/confirm"))
        ok(c.post("/reports/alerts/rules", json={"name": "قاعدة الحذف", "kind": "credit_limit", "config": {}}), 201)
        ok(c.post("/reports/alerts/run"))
        items = ok(c.get("/notifications"))["items"]
        nid = items[0]["id"]

        # حذف فردي
        ok(c.delete(f"/notifications/{nid}"))
        assert all(n["id"] != nid for n in ok(c.get("/notifications"))["items"])
        assert c.delete(f"/notifications/{nid}").status_code == 404  # محذوف مسبقًا

        # حذف إشعار مستخدم آخر → 404 (عزل) — بند جديد أولًا (مضاد التكرار يمنع نفس البنود)
        cust2 = ok(c.post("/customers", json={"name": "عميل حذف 2", "credit_limit": "60"}), 201)
        so2 = ok(c.post("/sales-orders", json={
            "customer_id": cust2["id"], "warehouse_id": wh["id"],
            "items": [{"product_id": p["id"], "quantity": 2, "unit_price": "100"}],
        }), 201)
        ok(c.post(f"/sales-orders/{so2['id']}/confirm"))
        ok(c.post("/auth/users", json={"username": "mgr3", "password": "other-pass99",
                                       "full_name": "مدير ثالث", "role": "manager"}), 201)
        ok(c.post("/reports/alerts/run"))  # إشعار جديد للمستخدم الحالي
        others = ok(c.get("/notifications"))["items"]
        assert others  # لديه إشعارات
        token2 = c.post("/auth/login", data={"username": "mgr3", "password": "other-pass99"}).json()["access_token"]
        c.headers["Authorization"] = f"Bearer {token2}"
        # حذف إشعار غيره → 404 — ولكل مستخدم نسخته الخاصة بمعرف مستقل (نفس البند للإدارة كلها)
        assert c.delete(f"/notifications/{others[0]['id']}").status_code == 404
        assert ok(c.get("/notifications"))["unread"] == 1  # نسخته الخاصة وصلت
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_mute_prefs_stop_notifications():
    """تفضيلات الإسكات: نوع مُسكت لا يصل منه إشعار — والبقية تعمل."""
    c, engine, _ = _client()
    try:
        assert ok(c.get("/notifications/prefs"))["muted_kinds"] == []

        ok(c.put("/notifications/prefs", json={"muted_kinds": ["alert"]}))
        assert ok(c.get("/notifications/prefs"))["muted_kinds"] == ["alert"]

        # تجاوز حد ائتماني → تنبيه alert مُسكت لا يُنشأ
        cust = ok(c.post("/customers", json={"name": "عميل مُسكت", "credit_limit": "100"}), 201)
        wh = ok(c.post("/warehouses", json={"name": "مخزن مُسكت", "branch_id": 1}), 201)
        p = ok(c.post("/products", json={"sku": "MUT1", "name": "صنف مُسكت", "sale_price": "100",
                                         "cost_price": "40", "quantity": 100}), 201)
        so = ok(c.post("/sales-orders", json={
            "customer_id": cust["id"], "warehouse_id": wh["id"],
            "items": [{"product_id": p["id"], "quantity": 5, "unit_price": "100"}],
        }), 201)
        ok(c.post(f"/sales-orders/{so['id']}/confirm"))
        ok(c.post("/reports/alerts/rules", json={"name": "قاعدة مُسكَتة", "kind": "credit_limit", "config": {}}), 201)
        ok(c.post("/reports/alerts/run"))
        assert all(n["kind"] != "alert" for n in ok(c.get("/notifications"))["items"])

        # رفض قيمة خاطئة → 422
        assert c.put("/notifications/prefs", json={"muted_kinds": ["bogus"]}).status_code == 422

        # إلغاء الإسكات → بند جديد = إشعار جديد
        ok(c.put("/notifications/prefs", json={"muted_kinds": []}))
        cust2 = ok(c.post("/customers", json={"name": "عميل مُسكت 2", "credit_limit": "50"}), 201)
        so2 = ok(c.post("/sales-orders", json={
            "customer_id": cust2["id"], "warehouse_id": wh["id"],
            "items": [{"product_id": p["id"], "quantity": 3, "unit_price": "100"}],
        }), 201)
        ok(c.post(f"/sales-orders/{so2['id']}/confirm"))
        ok(c.post("/reports/alerts/run"))
        assert any(n["kind"] == "alert" for n in ok(c.get("/notifications"))["items"])
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_event_notifications_journal_and_po_receive():
    """إشعارات فورية وقت الحدث: اعتماد/رفض قيد → للمنشئ · استلام أمر شراء → للإدارة."""
    c, engine, factory = _client()
    from app import models as _models
    try:
        # مستخدم منشئ (مدير ثانٍ) ليصل إشعار الاعتماد له دون للمعتمد نفسه
        ok(c.post("/auth/users", json={"username": "maker", "password": "maker-pass99",
                                       "full_name": "صانع القيود", "role": "manager"}), 201)
        from app.accounting import AccountingEngine
        db = factory()
        company_id = db.query(_models.Company.id).first()[0]  # type: ignore[attr-defined]
        cash = db.query(_models.ChartAccount).filter(_models.ChartAccount.code == "1111").first()
        maker_id = db.query(_models.User.id).filter(_models.User.username == "maker").scalar()  # type: ignore[attr-defined]
        AccountingEngine.create_entry(
            db=db, company_id=company_id, user_id=maker_id, description="قيد يجري اعتماده",
            status="pending_approval",
            items=[{"account_id": cash.id, "debit": "50", "credit": "0"},
                   {"account_id": cash.id, "debit": "0", "credit": "50"}],
        )
        je = db.query(_models.JournalEntry).filter(_models.JournalEntry.status == "pending_approval").first()  # type: ignore[attr-defined]
        assert je is not None and je.created_by == maker_id
        je_id = je.id
        db.commit()
        db.close()

        # اعتماد من boss (لا يساوي المنشئ) → إشعار فوري للمنشئ
        ok(c.post(f"/journal-entries/{je_id}/approve"))
        token2 = c.post("/auth/login", data={"username": "maker", "password": "maker-pass99"}).json()["access_token"]
        c.headers["Authorization"] = f"Bearer {token2}"
        box = ok(c.get("/notifications"))
        ev = next((n for n in box["items"] if n["kind"] == "event"), None)
        assert ev is not None and "اعتُمد قيدك" in ev["title"] and ev["link"] == "/accounting"

        # رفض قيد آخر → إشعار رفض للمنشئ
        _boss = c.post("/auth/login", data={"username": "boss", "password": "long-password2"}).json()["access_token"]
        c.headers["Authorization"] = f"Bearer {_boss}"
        db = factory()
        company_id = db.query(_models.Company.id).first()[0]  # type: ignore[attr-defined]
        cash = db.query(_models.ChartAccount).filter(_models.ChartAccount.code == "1111").first()
        AccountingEngine.create_entry(
            db=db, company_id=company_id, user_id=maker_id, description="قيد يجري رفضه",
            status="pending_approval",
            items=[{"account_id": cash.id, "debit": "30", "credit": "0"},
                   {"account_id": cash.id, "debit": "0", "credit": "30"}],
        )
        je2 = db.query(_models.JournalEntry).filter(_models.JournalEntry.status == "pending_approval").first()  # type: ignore[attr-defined]
        je2_id = je2.id
        db.commit()
        db.close()
        _r1 = c.post(f"/journal-entries/{je2_id}/reject")
        ok(_r1)

        # استلام أمر شراء كلي → إشعار event للإدارة (المستخدم الحالي مدير)
        sup = ok(c.post("/suppliers", json={"name": "مورد الأحداث"}), 201)
        wh = ok(c.post("/warehouses", json={"name": "مخزن الأحداث", "branch_id": 1}), 201)
        p = ok(c.post("/products", json={"sku": "EVT1", "name": "صنف أحداث", "sale_price": "60",
                                         "cost_price": "25", "quantity": 0}), 201)
        po = ok(c.post("/purchase-orders", json={
            "supplier_id": sup["id"], "warehouse_id": wh["id"], "auto_receive": False,
            "items": [{"product_id": p["id"], "quantity": 4, "unit_cost": "25"}],
        }), 201)
        ok(c.post(f"/purchase-orders/{po['id']}/receive"))
        box = ok(c.get("/notifications"))
        po_ev = next(n for n in box["items"] if n["kind"] == "event" and "PO-" in n["title"])
        assert "استلام" in po_ev["title"] and po_ev["link"] == "/purchase-orders"
        assert "مورد الأحداث" in po_ev["body"]

        # إشعار رفض القيد وصل للمنشئ (maker) وليس لمعتمد boss
        token2 = c.post("/auth/login", data={"username": "maker", "password": "maker-pass99"}).json()["access_token"]
        c.headers["Authorization"] = f"Bearer {token2}"
        assert any("رُفض قيدك" in n["title"] for n in ok(c.get("/notifications"))["items"])
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()
