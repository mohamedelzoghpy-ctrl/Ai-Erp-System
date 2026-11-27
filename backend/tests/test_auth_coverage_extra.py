"""تغطية مسارات المستخدمين في auth: مراقبة النشاط، التعديل، الحذف، وتسجيل الخروج."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app

PW = "long-password-123"


def _staff(api, username, password=PW):
    """موظف مرتبط بفرع (شرط الإنشاء)."""
    branch = api.post("/company/branches", json={"name": f"فرع {username}"}).json()
    r = api.post("/auth/users", json={"username": username, "password": password, "role": "staff", "branch_ids": [branch["id"]]})
    assert r.status_code == 201, r.text
    return r.json()["id"]


@pytest.fixture()
def api():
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
    assert client.post("/auth/setup", json={"username": "boss", "password": PW}).status_code == 201
    token = client.post("/auth/login", data={"username": "boss", "password": PW}).json()["access_token"]
    client.headers["Authorization"] = f"Bearer {token}"
    yield client
    app.dependency_overrides.pop(get_db, None)


def test_user_activity_unknown_and_recorded(api):
    assert api.get("/auth/users/999999/activity").status_code == 404
    uid = _staff(api, "ali")
    # the new user logs in twice; activity should count the logins
    for _ in range(2):
        assert api.post("/auth/login", data={"username": "ali", "password": PW}).status_code == 200
    act = api.get(f"/auth/users/{uid}/activity?limit=5")
    assert act.status_code == 200, act.text
    assert act.json()["login_count"] == 2


def test_update_and_delete_user_paths(api):
    assert api.patch("/auth/users/999999", json={"role": "staff"}).status_code == 404
    uid = _staff(api, "omar")
    boss_id = api.get("/auth/me").json()["id"]

    assert api.patch(f"/auth/users/{uid}", json={"role": "manager"}).status_code == 200
    assert api.patch(f"/auth/users/{uid}", json={"role": "staff", "password": "another-long-pass-1"}).status_code == 200

    # the platform admin (own account) and unknown users cannot be deleted
    assert api.delete(f"/auth/users/{boss_id}").status_code == 403
    assert api.delete("/auth/users/999999").status_code == 404
    assert api.delete(f"/auth/users/{uid}").status_code == 204
    assert api.delete(f"/auth/users/{uid}").status_code == 404


def test_logout_refresh_and_wrong_password_paths(api):
    tokens = api.post("/auth/login", data={"username": "boss", "password": PW}).json()
    assert api.post("/auth/change-password", json={"old_password": "wrong-password-1", "new_password": "another-long-pass-2"}).status_code in (400, 401, 403)
    bad = api.post("/auth/login", data={"username": "boss", "password": "not-the-password"})
    assert bad.status_code == 401
    assert api.post("/auth/refresh", json={"refresh_token": "invalid.token.value"}).status_code in (401, 422)
    assert api.post("/auth/switch-company", json={"company_id": 999999}).status_code in (403, 404)
    assert api.post("/auth/logout").status_code == 204
    assert api.post("/auth/logout-all").status_code == 204
    assert tokens["access_token"]
