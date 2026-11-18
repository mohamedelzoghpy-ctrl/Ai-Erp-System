"""اختبارات قنوات التنبيهات الخارجية: CRUD · تقنيع الأسرار · توقيع HMAC · تصفية الأحداث."""
import hashlib
import hmac
import json

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import channels, models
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


def _wh(c, **kw):
    payload = {"kind": "webhook", "name": "قناة ويبهوك", "url": "https://hooks.example.com/erp"}
    payload.update(kw)
    return c.post("/notification-channels", json=payload)


def test_channel_crud_and_secret_masking():
    """إضافة ويبهوك وبوت تيليجرام: التوكن والسر لا يعودان في أي رد، والتعديل المقنّع لا يمحوهما."""
    c, engine, _ = _client()
    try:
        tg = ok(_wh(c, kind="telegram", name="تيليجرام الإدارة", url="123456:AAH-secret-token", chat_id="-100987"), 201)
        assert tg["kind"] == "telegram" and tg["chat_id"] == "-100987"
        assert "AAH-secret" not in tg["url"] and tg["url"].endswith("oken")

        wh = ok(_wh(c, name="ويبهوك المالية", secret="s3cr3t-signing"), 201)
        assert wh["has_secret"] is True and wh["secret"] == "••••"
        assert "s3cr3t" not in json.dumps(wh, ensure_ascii=False)

        # إعادة إرسال القيم المقنّعة (كما تعيدها الواجهة) لا تمسح التوكن/السر
        ok(c.put(f"/notification-channels/{tg['id']}", json={"url": tg["url"], "name": "تيليجرام محدّث"}))
        ok(c.put(f"/notification-channels/{wh['id']}", json={"secret": "••••", "enabled": False}))
        rows = ok(c.get("/notification-channels"))["items"]
        assert len(rows) == 2
        row_tg = next(r for r in rows if r["id"] == tg["id"])
        row_wh = next(r for r in rows if r["id"] == wh["id"])
        assert row_tg["name"] == "تيليجرام محدّث" and row_tg["url"].endswith("oken")
        assert row_wh["has_secret"] is True and row_wh["enabled"] is False

        # تكرار الاسم 409 · رابط ويبهوك غير صحيح 422 · تيليجرام بلا chat_id 422
        assert _wh(c, name="ويبهوك المالية").status_code == 409
        assert _wh(c, url="ftp://bad").status_code == 422
        assert _wh(c, kind="telegram", name="بلا محادثة", url="123:abc").status_code == 422

        # عزل: غير موجود 404
        assert c.put("/notification-channels/9999", json={"name": "x"}).status_code == 404

        assert c.delete(f"/notification-channels/{wh['id']}").status_code == 204
        assert c.delete(f"/notification-channels/{tg['id']}").status_code == 204
        assert ok(c.get("/notification-channels"))["count"] == 0
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_test_send_logs_status_and_signs_payload(monkeypatch):
    """زر التجربة: يرسل فعليًا، يوقّع الحِمل بـHMAC عند وجود secret، ويسجّل النجاح/الفشل."""
    c, engine, _ = _client()
    sent: list[dict] = []
    try:
        ch = ok(_wh(c, secret="top-secret"), 201)

        def fake_post(url, body, headers=None):
            sent.append({"url": url, "body": body, "headers": headers or {}})

        monkeypatch.setattr(channels, "_post_json", fake_post)
        res = ok(c.post(f"/notification-channels/{ch['id']}/test"))
        assert res["ok"] is True and res["status"] == "ok" and res["error"] is None
        assert res["channel"]["last_status"] == "ok"
        assert sent and sent[0]["url"] == "https://hooks.example.com/erp"
        expected = "sha256=" + hmac.new(b"top-secret", sent[0]["body"], hashlib.sha256).hexdigest()
        assert sent[0]["headers"]["X-ERP-Signature"] == expected
        payload = json.loads(sent[0]["body"])
        assert payload["event"] == "test" and "MOZAD ERP" in payload["title"]

        def boom(url, body, headers=None):
            from urllib.error import URLError
            raise URLError("network down")

        monkeypatch.setattr(channels, "_post_json", boom)
        res = ok(c.post(f"/notification-channels/{ch['id']}/test"))
        assert res["ok"] is False and res["status"] == "fail" and "network down" in res["error"]
        rows = ok(c.get("/notification-channels"))["items"]
        assert rows[0]["last_status"] == "fail" and rows[0]["last_error"]
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_dispatch_filters_by_event_and_enabled(monkeypatch):
    """الملخص اليومي يذهب لقنوات on_digest فقط، والتنبيهات لقنوات on_alerts فقط، والمعطّلة لا تستقبل."""
    c, engine, factory = _client()
    sent: list[dict] = []
    try:
        ok(_wh(c, name="ملخص فقط", on_digest=True, on_alerts=False), 201)
        ok(_wh(c, name="تنبيهات فقط", on_digest=False, on_alerts=True), 201)
        ok(_wh(c, name="معطّلة", enabled=False), 201)
        monkeypatch.setattr(channels, "_post_json", lambda url, body, headers=None: sent.append(json.loads(body)))

        db = factory()
        try:
            cid = db.query(models.Company.id).scalar()
            db.info["company_id"] = cid
            assert channels.dispatch(db, "digest", "الملخص", "• بند") == 1
            assert [m["body"] for m in sent] == ["• بند"]
            assert channels.dispatch(db, "alert", "تنبيه", "خطر") == 1
            assert [m["title"] for m in sent] == ["الملخص", "تنبيه"]
            db.commit()
            assert channels.dispatch(db, "unknown", "x", "y") == 0
        finally:
            db.close()
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_channels_require_authentication():
    """بلا توكن: لا قائمة ولا إنشاء — مسارات ليست ذاتية."""
    c = TestClient(app)
    assert c.get("/notification-channels").status_code == 401
    assert c.post("/notification-channels", json={"kind": "webhook", "name": "x", "url": "https://x.test"}).status_code == 401


def test_failure_streak_alerts_admins_once_then_reports_recovery(monkeypatch):
    """3 إخفاقات متتالية = إنذار إداري واحد (بلا تكرار) · النجاح يصفّر ويُطمئن مرة واحدة."""
    c, engine, factory = _client()
    try:
        ch = ok(_wh(c, name="قناة حرجة"), 201)
        db = factory()
        try:
            cid = db.query(models.Company.id).scalar()
            db.info["company_id"] = cid
            row = db.get(models.NotificationChannel, ch["id"])

            def boom(url, body, headers=None):
                raise OSError("connection refused")

            def alerts():
                return db.query(models.UserNotification).filter(models.UserNotification.kind == "alert").all()

            monkeypatch.setattr(channels, "_post_json", boom)
            assert channels.deliver(db, row, "alert", "تنبيه", "خطر", cid)["ok"] is False
            assert channels.deliver(db, row, "alert", "تنبيه", "خطر", cid)["ok"] is False
            assert row.consecutive_failures == 2 and len(alerts()) == 0  # تعثّر عابر لا يُزعج

            assert channels.deliver(db, row, "alert", "تنبيه", "خطر", cid)["ok"] is False
            assert row.consecutive_failures == 3
            msgs = alerts()
            assert len(msgs) == 1 and "متعطلة" in msgs[0].title and "قناة حرجة" in msgs[0].title
            assert msgs[0].ref == f"channel:{row.id}" and msgs[0].link == "/notifications"

            channels.deliver(db, row, "alert", "تنبيه", "خطر", cid)  # الإخفاق الرابع
            assert row.consecutive_failures == 4 and len(alerts()) == 1  # لا إنذار مكرر

            monkeypatch.setattr(channels, "_post_json", lambda *a, **k: None)
            assert channels.deliver(db, row, "alert", "تنبيه", "خطر", cid)["ok"] is True
            assert row.consecutive_failures == 0 and row.last_status == "ok"
            assert len(alerts()) == 2 and "عادت" in alerts()[-1].title
            db.commit()
        finally:
            db.close()
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()

