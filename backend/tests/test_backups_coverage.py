"""تغطية مسارات النسخ الاحتياطي: حلقة الخلفية، التنزيل، الحذف، وحماية الاستعادة."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app


@pytest.fixture()
def env(tmp_path, monkeypatch):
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
    import app.database as adb
    monkeypatch.setattr(adb, "SessionLocal", factory)
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path))
    client = TestClient(app)
    client.post("/auth/setup", json={"username": "boss", "password": "long-password-123"})
    tok = client.post("/auth/login", data={"username": "boss", "password": "long-password-123"}).json()["access_token"]
    client.headers["Authorization"] = f"Bearer {tok}"
    yield client, tmp_path, monkeypatch
    app.dependency_overrides.pop(get_db, None)


def ok(resp, code=200):
    assert resp.status_code == code, (resp.status_code, resp.text)
    return resp.json() if resp.content else None


class _StopLoop(Exception):
    pass


def _run_loop_once(monkeypatch):
    """يشغل حلقة الخلفية مرة واحدة ثم يوقفها بخروج مُتحكَّم به."""
    import app.routers.backups as bk

    calls = {"n": 0}

    def fake_sleep(_):
        calls["n"] += 1
        if calls["n"] >= 2:  # بعد النوم الأول (التأخير) ونبضة واحدة من الحلقة
            raise _StopLoop()

    import time as _time

    monkeypatch.setenv("AUTO_JSON_BACKUP_SECONDS", "0")
    monkeypatch.setenv("AUTO_JSON_BACKUP_FIRST_DELAY", "0")
    monkeypatch.setattr(_time, "sleep", fake_sleep)
    with pytest.raises(_StopLoop):
        bk._auto_json_backup_loop()


def test_background_loop_runs_scheduled_backup(env, capsys):
    client, tmp_path, monkeypatch = env
    _run_loop_once(monkeypatch)
    rows = ok(client.get("/admin/backups"))
    assert any(r["type"] == "json_auto" for r in rows)
    assert "[auto-backup]" in capsys.readouterr().out


def test_background_loop_survives_a_failing_run(env, capsys):
    client, tmp_path, monkeypatch = env
    import app.routers.backups as bk

    def boom():
        raise RuntimeError("disk full")

    monkeypatch.setattr(bk, "run_scheduled_json_backup", boom)
    _run_loop_once(monkeypatch)
    assert "failed: disk full" in capsys.readouterr().out


def test_download_delete_and_restore_guards(env):
    client, tmp_path, monkeypatch = env
    created = ok(client.post("/admin/backups"), 201)
    name = created["name"]

    dl = client.get(f"/admin/backups/{name}/download")
    assert dl.status_code == 200 and dl.content
    assert "attachment" in dl.headers["content-disposition"]
    # التحميل صار يتحقق من الاسم مثل الحذف/الاستعادة (ملاحظة مراجعة 2026-11-29):
    # اسم خارج أنماط ملفات النسخ → 422، واسم صحيح الصيغة غير موجود → 404
    ok(client.get("/admin/backups/missing-file.json.gz/download"), 422)
    ok(client.get("/admin/backups/backup-20260101-120000.json.gz/download"), 404)

    ok(client.delete("/admin/backups/bad$name"), 422)
    ok(client.delete("/admin/backups/missing-file.json.gz"), 422)  # اسم غير صالح
    ok(client.delete(f"/admin/backups/{name}"), 204)
    ok(client.delete(f"/admin/backups/{name}"), 404)

    # الاستعادة: تأكيد خاطئ، واسم غير موجود
    fresh = ok(client.post("/admin/backups"), 201)["name"]
    ok(client.post(f"/admin/backups/{fresh}/restore", json={"confirm": "خطأ"}), 422)
    ok(client.post("/admin/backups/missing-file.json.gz/restore", json={"confirm": "استعادة"}), 422)  # اسم غير صالح
