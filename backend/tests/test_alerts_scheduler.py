"""اختبارات حلقة التنبيهات المجدولة: تقييم القواعد النشطة لكل شركة تلقائيًا.

تستخدم قاعدة مؤقتة حقيقية (ملف SQLite) لأن الحلقة تفتح جلسة SessionLocal بنفسها."""
import os
import tempfile

import pytest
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


def test_scheduled_alerts_marks_rules(monkeypatch):
    """المجدول: يقيّم كل القواعد النشطة لكل شركة ويوسم النتيجة scheduled=true."""
    c, engine, factory = _client()
    import app.scheduler as scheduler
    monkeypatch.setattr(scheduler, "_get_session_factory", lambda: factory)
    try:
        # عميل بحد ائتماني 500 + مبيعات 900 → قاعدة الائتمان ستُطلق
        cust = c.post("/customers", json={"name": "عميل مجدول", "credit_limit": "500"},).json()
        wh = c.post("/warehouses", json={"name": "مخزن رئيسي", "branch_id": 1}).json()
        p = c.post("/products", json={"sku": "SCH1", "name": "صنف مجدول", "sale_price": "100",
                                      "cost_price": "40", "quantity": 100}).json()
        so = c.post("/sales-orders", json={
            "customer_id": cust["id"], "warehouse_id": wh["id"],
            "items": [{"product_id": p["id"], "quantity": 9, "unit_price": "100"}],
        }).json()
        c.post(f"/sales-orders/{so['id']}/confirm")

        c.post("/reports/alerts/rules", json={"name": "ائتمان مجدول", "kind": "credit_limit", "config": {}})

        result = scheduler.run_scheduled_alerts()
        assert result["companies"] == 1 and result["rules_evaluated"] == 1 and result["total_triggered"] == 1

        rules = c.get("/reports/alerts/rules").json()
        assert rules[0]["last_result"]["scheduled"] is True
        assert rules[0]["last_result"]["count"] == 1
        assert rules[0]["last_result"]["items"][0]["label"] == "عميل مجدول"
        assert rules[0]["last_fired_at"] is not None

        # إشعار الإدارة: أول إطلاق يُشعِر، والدورة الثانية بنفس البنود لا تُكرر
        from app import models as _models
        db = factory()
        notifs = db.query(_models.UserNotification).all()
        db.close()
        assert len(notifs) == 1
        assert "عميل مجدول" in notifs[0].body

        result2 = scheduler.run_scheduled_alerts()
        db = factory()
        assert db.query(_models.UserNotification).count() == 1  # بلا تكرار
        db.close()

        # قاعدة موقوفة لا تُقيَّم
        c.patch(f"/reports/alerts/rules/{rules[0]['id']}", json={"active": False})
        result2 = scheduler.run_scheduled_alerts()
        assert result2["companies"] == 1 and result2["rules_evaluated"] == 0
        assert "ops_digests" not in result2  # لا بنود تشغيلية → لا ملخص
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()
