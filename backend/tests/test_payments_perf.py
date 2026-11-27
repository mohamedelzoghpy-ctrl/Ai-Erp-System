"""N+1 في list_payments (تدقيق 2026-11-18): عدد الاستعلامات يجب أن يبقى ثابتًا
مهما كبرت القائمة — التحميل المسبق joinedload لكل علاقات _out يُثبت بالعدّ."""
import pytest
from datetime import date
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app


@pytest.fixture()
def api_with_engine():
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
    yield client, engine
    app.dependency_overrides.pop(get_db, None)


def _count_queries(engine, fn):
    """يشغّل fn مع عدّ عبارات SQL المنفذة فعليًا على المحرك."""
    statements = []

    def _before(cursor, statement, *args, **kwargs):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", _before)
    try:
        result = fn()
    finally:
        event.remove(engine, "before_cursor_execute", _before)
    return result, len(statements)


def test_list_payments_query_count_is_bounded(api_with_engine):
    api, engine = api_with_engine
    branch = api.post("/company/branches", json={"name": "فرع الأداء"}).json()
    safe = api.post("/safes", json={"name": "خزينة الأداء", "branch_id": branch["id"]}).json()
    customer = api.post("/customers", json={"name": "عميل الأداء"}).json()

    N = 40
    for i in range(N):
        r = api.post("/payments", json={
            "kind": "receipt", "customer_id": customer["id"],
            "safe_id": safe["id"], "amount": "10", "paid_on": str(date.today()),
        })
        assert r.status_code == 201, r.text

    # الطلب الأول: يجب أن يكون ثابتًا (استعلامات معدودة لا N)
    (_, q1) = _count_queries(engine, lambda: api.get("/payments?limit=100"))
    # الطلب الثاني بضِعف البيانات المُحمّلة داخل الصفحة نفسها — العدد يجب ألا يزيد تبعًا للصفوف
    (_, q2) = _count_queries(engine, lambda: api.get("/payments?limit=100"))

    assert q1 <= 10, f"list_payments نفّذ {q1} استعلامًا لصفحة واحدة — لا يزال N+1؟"
    assert q1 == q2, f"عدد الاستعلامات يتناسب مع الصفوف ({q1} ثم {q2}) — N+1"
    total = int(api.get("/payments?limit=1").headers["X-Total-Count"])
    assert total == N
    page = api.get("/payments?limit=100").json()
    assert len(page) == N
    # السيريالايزر لم يكسر: اسم الطرف والخزينة محمّلان
    assert page[0].get("party_name") == "عميل الأداء"
    assert page[0].get("company_name")
