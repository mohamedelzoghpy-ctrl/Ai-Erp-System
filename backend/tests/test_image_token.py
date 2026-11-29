"""اختبارات توكن الصور قصير العمر (ملاحظة مراجعة 2026-11-29):

توكن الجلسة الكامل كان يُمرر في سترينغ الاستعلام لمسارات الصور ويُسجَّل في سجلات
البروكسي. الآن: POST /auth/image-token يصدر توكن typ=image قصير العمر يُقبل من
itok لطلبات GET على مسارات الصور فقط — ولا يصلح مصادقة عادية بالترويسة.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.security import create_image_token
from app.permissions import seed_permission_catalog


@pytest.fixture()
def client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    db = factory()
    seed_permission_catalog(db)
    db.close()
    c = TestClient(app)
    yield c
    app.dependency_overrides.pop(get_db, None)
    engine.dispose()


def _login(client):
    r = client.post("/auth/setup", json={"username": "imgadmin", "password": "strong-password-123"})
    assert r.status_code in (201, 409), r.text
    login = client.post("/auth/login", data={"username": "imgadmin", "password": "strong-password-123"})
    assert login.status_code == 200, login.text
    return login.json()["access_token"]


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_image_token_flow_allows_img_and_logs_no_session_token(client):
    token = _login(client)
    # إصدار توكن صور
    r = client.post("/auth/image-token", headers=_auth(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["image_token"] and body["expires_minutes"] >= 1

    # توكن الجلسة في الاستعلام مرفوض الآن (كان الثغرة: يظهر كاملاً في سجلات البروكسي) —
    # بلا ترويسة: الـ query token وحده لا يصادق إطلاقاً
    r = client.get("/products/1/image?token=" + token)
    assert r.status_code == 401

    # توكن الصور في itok مقبول لمسار الصورة
    r = client.get("/products/1/image?itok=" + body["image_token"], headers=_auth(token))
    assert r.status_code in (200, 404)  # 404 = لا صورة للصنف، المصادقة نفسها نجحت

    # توكن الصور لا يصلح جلصة كاملة بالترويسة — حتى على مسارات الصور نفسها
    r = client.get("/products/1/image", headers={"Authorization": f"Bearer {body['image_token']}"})
    assert r.status_code == 401
    # ولا على أي مسار آخر
    r = client.get("/auth/me", headers={"Authorization": f"Bearer {body['image_token']}"})
    assert r.status_code == 401


def test_image_token_query_without_header_authorizes_image_only(client):
    """السيناريو الواقعي: وسم <img> بلا ترويسات — itok وحده كافٍ لمسار الصورة."""
    token = _login(client)
    itok = client.post("/auth/image-token", headers=_auth(token)).json()["image_token"]

    # بلا أي ترويسة — itok فقط (هكذا يرسل <img>)
    r = client.get("/products/1/image?itok=" + itok)
    assert r.status_code in (200, 404)

    # itok لا يفكّ مساراً آخر محمياً
    r = client.get("/products?itok=" + itok)
    assert r.status_code == 401


def test_image_token_rejected_on_wrong_version_and_garbage(client):
    token = _login(client)
    itok = client.post("/auth/image-token", headers=_auth(token)).json()["image_token"]

    # توكن مشوه / من نوع آخر → 401 لا 500
    assert client.get("/products/1/image?itok=garbage").status_code == 401
    assert client.get("/products/1/image?itok=" + token).status_code == 401  # توكن وصول ليس توكن صور

    # رفع إصدار الجلسة (logout-all) يبطل توكنات الصور القديمة أيضاً
    assert client.post("/auth/logout-all", headers=_auth(token)).status_code == 204
    r = client.get("/products/1/image?itok=" + itok)
    assert r.status_code == 401

    # إصدار جديد بعد رفع الإصدار يعمل
    fresh = client.post("/auth/image-token", headers=_auth(client.post(
        "/auth/login", data={"username": "imgadmin", "password": "strong-password-123"}
    ).json()["access_token"])).json()["image_token"]
    assert client.get("/products/1/image?itok=" + fresh).status_code in (200, 404)


def test_expired_image_token_rejected(client, monkeypatch):
    token = _login(client)
    # توكن منتهي الصلاحية أصلاً (دقيقة سالبة)
    expired = create_image_token(1, token_version=1, minutes=-1)
    assert client.get("/products/1/image?itok=" + expired).status_code == 401
    # والترويسة ترفضه أيضاً
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401
