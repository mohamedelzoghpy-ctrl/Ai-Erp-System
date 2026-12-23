"""سجل الأخطاء الدائم: كل 4xx/422/500 يُسجل بسياقه · الأسرار تُقنَّع · نقطة العملاء
عامة ومحدودة · التصفية والملخص والمسح تعمل.
"""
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

    # معالجات الأخطاء تكتب بجلسة مستقلة من SessionLocal — نوجهها لقاعدة الاختبار
    monkeypatch.setattr(app_database, "SessionLocal", factory)
    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    assert client.post("/auth/setup", json={"username": "boss", "password": "long-password-123"}).status_code == 201
    token = client.post("/auth/login", data={"username": "boss", "password": "long-password-123"}).json()["access_token"]
    client.headers["Authorization"] = f"Bearer {token}"
    yield client
    app.dependency_overrides.pop(get_db, None)


def _logs(api, **params):
    return api.get("/error-logs", params=params).json()


def test_4xx_is_logged_with_user_context(api):
    # سند غير موجود → 404 يُسجل باسم المستخدم والمسار
    assert api.get("/payments/999999").status_code == 404
    rows = _logs(api, kind="http_4xx", status_code=404)
    assert len(rows) == 1, rows
    row = rows[0]
    assert row["path"] == "/payments/999999"
    assert row["method"] == "GET"
    assert row["level"] == "warning"
    assert row["username"] == "boss"
    assert row["fingerprint"]  # بصمة التجميع موجودة


def test_request_id_is_returned_and_logged(api):
    response = api.get("/payments/999999")
    request_id = response.headers["X-Request-ID"]
    assert len(request_id) == 32
    row = _logs(api, kind="http_4xx", status_code=404)[0]
    assert row["request_id"] == request_id


def test_validation_error_422_logged_with_reasons(api):
    # جسم سند ناقص الحقول المطلوبة → 422 مُسجل بأسباب pydantic
    r = api.post("/payments", json={"kind": "receipt"})
    assert r.status_code == 422
    rows = _logs(api, kind="validation")
    assert len(rows) == 1
    assert "amount" in rows[0]["message"] or "field required" in rows[0]["message"].lower() or "missing" in rows[0]["message"].lower()


def test_password_never_persisted(api):
    # دخول فاشل — مهما وصل للسجل من الجسم، السر لا يكون فيه أبدًا
    secret = "SuperSecret-9x!"
    assert api.post("/auth/login", data={"username": "boss", "password": secret}).status_code == 401
    rows = _logs(api, kind="http_4xx", status_code=401)
    assert len(rows) == 1
    body = rows[0]["request_body"] or ""
    assert secret not in body, "كلمة المرور تسرّبت للسجل!"


def test_sanitize_body_masks_secrets_json_and_form():
    """وحدة التعقيم نفسها: أسرار JSON ونماذج form تُقنَّع والباقي يبقى."""
    from app.errorlog import sanitize_body

    json_body = b'{"username": "boss", "password": "S3cret!", "access_token": "tok1", "amount": 100}'
    out = sanitize_body(json_body, "application/json")
    assert "S3cret!" not in out and "tok1" not in out
    assert "boss" in out and "100" in out  # غير الحساس يبقى

    form_body = b"username=boss&password=SuperSecret-9x!"
    out2 = sanitize_body(form_body, "application/x-www-form-urlencoded")
    assert "SuperSecret-9x!" not in out2

    binary = sanitize_body(b"\x00\x01stream", "multipart/form-data; boundary=x")
    assert "omitted" in binary


def test_unhandled_500_logged_with_traceback(api, monkeypatch):
    # مسار اختباري يرمي استثناء غير متوقع — معلن مؤقتًا للبوابة (فشل مغلق) ثم يُنظف
    def boom():
        raise RuntimeError("boom-for-test")

    from app.permissions import rules as perm_rules

    app.add_api_route("/__test_boom", boom, methods=["GET"])
    rule = perm_rules._rule("GET", "/__test_boom", "admin.audit.view")
    perm_rules.ROUTE_RULES.append(rule)
    perm_rules._RULES_BY_METHOD.setdefault("GET", []).append(rule)
    try:
        probe = TestClient(app, raise_server_exceptions=False)
        probe.headers["Authorization"] = api.headers["Authorization"]
        r = probe.get("/__test_boom")
        assert r.status_code == 500
        assert "boom-for-test" not in r.json()["detail"]  # المستخدم لا يرى التفاصيل
    finally:
        app.router.routes = [x for x in app.router.routes if getattr(x, "path", "") != "/__test_boom"]
        perm_rules.ROUTE_RULES.remove(rule)
        perm_rules._RULES_BY_METHOD["GET"].remove(rule)

    rows = _logs(api, kind="http_5xx")
    assert len(rows) == 1
    row = rows[0]
    assert row["exception_type"] == "RuntimeError"
    assert "boom-for-test" in row["message"]
    assert row["username"] == "boss"
    # الأثر الكامل في صفحة التفاصيل فقط — القائمة خفيفة عمدًا
    detail = api.get(f"/error-logs/{row['id']}").json()
    assert "Traceback" in detail["traceback"]
    assert "boom-for-test" in detail["traceback"]


def test_client_report_endpoint_public_and_capped(api):
    # بلا مصادقة إطلاقًا (خطأ قبل الدخول)
    anon = TestClient(app)
    r = anon.post("/error-logs/client", json={
        "message": "Cannot read properties of undefined",
        "stack": "TypeError: Cannot read...\n    at render",
        "url": "/sales",
        "source": "frontend",
    })
    assert r.status_code == 201, r.text
    rows = _logs(api, source="frontend")
    assert len(rows) == 1
    assert rows[0]["kind"] == "client_js"
    assert rows[0]["path"] == "/sales"

    # مصدر غير معروف يرفض
    assert anon.post("/error-logs/client", json={"message": "x", "source": "hacker"}).status_code == 422
    # جسم فارغ يرفض
    assert anon.post("/error-logs/client", json={"source": "mobile"}).status_code == 422


def test_summary_groups_repeated_errors(api):
    anon = TestClient(app)
    for i in range(3):
        anon.post("/error-logs/client", json={
            "message": f"same failure {i}", "stack": "at f", "url": "/pos", "source": "mobile",
        })
    summary = api.get("/error-logs/summary?days=7").json()
    mobile_rows = [s for s in summary if s["kind"] == "mobile_js"]
    assert len(mobile_rows) == 1  # نفس النوع+المسار → بصمة واحدة رغم اختلاف الرسائل
    assert mobile_rows[0]["count"] == 3
    # الطبقة 1: كل سبب معروف يحمل إجراءً مقترحًا مكتوبًا مسبقًا
    assert mobile_rows[0]["suggestion"], mobile_rows[0]
    assert "التطبيق" in mobile_rows[0]["suggestion"] or "إعادة التحميل" in mobile_rows[0]["suggestion"]


def test_managers_notified_once_per_fingerprint(api):
    """الإصلاح الذاتي — الطبقة 1: خطأ جدّي يُشعِر المدراء مرة واحدة (تخنيق بالبصمة)."""
    from app import errorlog

    errorlog._last_notify.clear()

    def boom():
        raise RuntimeError("notify-test-boom")

    from app.permissions import rules as perm_rules

    app.add_api_route("/__test_notify_boom", boom, methods=["GET"])
    rule = perm_rules._rule("GET", "/__test_notify_boom", "admin.audit.view")
    perm_rules.ROUTE_RULES.append(rule)
    perm_rules._RULES_BY_METHOD.setdefault("GET", []).append(rule)
    try:
        probe = TestClient(app, raise_server_exceptions=False)
        probe.headers["Authorization"] = api.headers["Authorization"]
        assert probe.get("/__test_notify_boom").status_code == 500
        assert probe.get("/__test_notify_boom").status_code == 500
        assert probe.get("/__test_notify_boom").status_code == 500
    finally:
        app.router.routes = [x for x in app.router.routes if getattr(x, "path", "") != "/__test_notify_boom"]
        perm_rules.ROUTE_RULES.remove(rule)
        perm_rules._RULES_BY_METHOD["GET"].remove(rule)

    # المدير (boss) أصبح لديه إشعار واحد فقط لنفس البصمة رغم 3 أخطاء
    notes = [n for n in api.get("/notifications").json()["items"] if n.get("kind") == "system.error"]
    assert len(notes) == 1, notes
    assert "notify-test-boom" in notes[0]["body"]
    assert notes[0]["link"] == "/error-logs"


def test_filters_and_clear(api):
    anon = TestClient(app)
    anon.post("/error-logs/client", json={"message": "f1", "source": "frontend"})
    assert api.get("/payments/999999").status_code == 404

    assert len(_logs(api, source="frontend")) == 1
    assert len(_logs(api, source="backend")) >= 1
    assert len(_logs(api, level="warning")) >= 1

    # مسح ما قبل اليوم القادم = حذف الكل
    import datetime as dt
    r = api.delete("/error-logs", params={"before": str(dt.date.today() + dt.timedelta(days=1))})
    assert r.status_code == 204
    assert _logs(api) == []


# ================================================== الإصلاح الذاتي (زر المدراء)
def test_remediation_runs_logs_and_throttles(api):
    from app import remediation as rem

    rem._last_run.clear()

    # فعل معلن: تنظيف السجل القديم — يعمل ويعيد رسالة ويثبت صف remediation
    r = api.post("/error-logs/remediate", json={"action": "purge_old_errors"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and "حُذف" in body["result"]
    rem_rows = _logs(api, kind="remediation")
    assert len(rem_rows) == 1
    assert rem_rows[0]["level"] == "info"
    assert "تنظيف سجل الأخطاء القديم" in rem_rows[0]["message"]

    # الخنق: الإعادة الفورية 429 — لا صف ثانٍ
    r2 = api.post("/error-logs/remediate", json={"action": "purge_old_errors"})
    assert r2.status_code == 429
    assert len(_logs(api, kind="remediation")) == 1

    # فعل غير معلن → 422
    assert api.post("/error-logs/remediate", json={"action": "hack_the_db"}).status_code == 422
    rem._last_run.clear()


def test_remediation_catalog_lists_safe_actions_only(api):
    cat = api.get("/error-logs/remediate/catalog").json()
    keys = {c["key"] for c in cat}
    assert keys <= {"reseed_permissions", "dispose_db_pool", "ensure_fiscal_year", "purge_old_errors"}
    assert all(c["label"] and c["description"] for c in cat)


def test_model_discovery_only_skips_unmatched_get(api):
    assert api.get("/v1/models").status_code == 404
    assert not _logs(api, status_code=404)
    assert api.post("/v1/models").status_code == 404
    assert len(_logs(api, status_code=404)) == 1


def test_validation_error_does_not_echo_input_or_persist_body(api):
    marker = "synthetic-private-value"
    response = api.post("/payments", json={"kind": "receipt", "password": marker,
                                            "nested": {"token": marker}})
    assert response.status_code == 422
    assert marker not in response.text
    details = response.json()["detail"]
    assert details and all(set(issue) <= {"type", "loc", "msg"} for issue in details)
    row = next(r for r in _logs(api, kind="validation") if r["request_id"] == response.headers["X-Request-ID"])
    assert marker not in str(row)
    assert row["request_body"] is None
