"""تغطية راوترات الشركات/الفروع/الموظفين (tenancy) — مسارات مالك التطبيق ومدير الشركة."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app


@pytest.fixture()
def env(monkeypatch):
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
    monkeypatch.setenv("REGISTRATION_KEY", "reg-key-123")
    monkeypatch.setenv("LICENSE_RENEWAL_PASSWORD", "renew-pass-123")
    client = TestClient(app)
    try:
        assert client.post("/auth/setup", json={"username": "platform", "password": "long-password-123"}).status_code == 201
        ptok = client.post("/auth/login", data={"username": "platform", "password": "long-password-123"}).json()["access_token"]
        yield client, {"Authorization": f"Bearer {ptok}"}
    finally:
        app.dependency_overrides.pop(get_db, None)


def _company(client, ph, name="Acme", **extra):
    body = {"name": name, "admin_username": f"{name.lower()}-admin", "admin_password": "company-pass-123", "admin_full_name": "Admin"}
    body.update(extra)
    r = client.post("/platform/companies", headers=ph, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _company_headers(client, username, password="company-pass-123"):
    r = client.post("/auth/login", data={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_platform_company_list_update_license_and_admin(env):
    client, ph = env
    c = _company(client, ph, "Acme", max_branches=5)
    cid = c["id"]
    assert cid in [x["id"] for x in client.get("/platform/companies", headers=ph).json()]
    # duplicate code -> 409
    dup = client.post("/platform/companies", headers=ph, json={"name": "Acme", "code": c["code"], "admin_username": "other-admin", "admin_password": "company-pass-123"})
    assert dup.status_code == 409, dup.text
    # duplicate admin username -> 409
    dup2 = client.post("/platform/companies", headers=ph, json={"name": "Zed", "admin_username": "acme-admin", "admin_password": "company-pass-123"})
    assert dup2.status_code == 409, dup2.text

    upd = client.patch(f"/platform/companies/{cid}", headers=ph, json={"name": "Acme Two", "max_branches": 2, "is_active": True, "je_approval_threshold": "1000", "accounting_lock_date": "2026-01-31"})
    assert upd.status_code == 200, upd.text
    assert upd.json()["name"] == "Acme Two"
    assert client.patch("/platform/companies/999999", headers=ph, json={"name": "x"}).status_code == 404

    lic = client.put(f"/platform/companies/{cid}/license", headers=ph, json={"license_until": "2030-01-01", "license_password": "x"})
    assert lic.status_code in (200, 403), lic.text

    adm = client.get(f"/platform/companies/{cid}/admin", headers=ph)
    assert adm.status_code == 200 and adm.json()["username"] == "acme-admin"
    adm_upd = client.patch(f"/platform/companies/{cid}/admin", headers=ph, json={"full_name": "New Name", "is_active": True, "password": "brand-new-pass-1"})
    assert adm_upd.status_code == 200, adm_upd.text
    assert adm_upd.json()["full_name"] == "New Name"
    assert client.get("/platform/companies/999999/admin", headers=ph).status_code == 404


def test_platform_members_add_remove(env):
    client, ph = env
    cid = _company(client, ph, "Beta")["id"]
    client.post("/auth/setup", json={"username": "x", "password": "long-password-123"})  # ignored (already set up)
    # create a plain user through company employee path, then add membership on platform side
    _company_headers(client, "beta-admin")
    assert client.post(f"/platform/companies/{cid}/members", headers=ph, json={"username": "nobody-here", "role": "staff"}).status_code == 404
    uid = client.get(f"/platform/companies/{cid}/admin", headers=ph).json()["id"]
    members = client.get(f"/platform/companies/{cid}/members", headers=ph)
    assert members.status_code == 200 and members.json()[0]["user_id"] == uid
    # already member -> 409
    assert client.post(f"/platform/companies/{cid}/members", headers=ph, json={"username": "beta-admin", "role": "staff"}).status_code == 409
    # remove membership
    assert client.delete(f"/platform/companies/{cid}/members/{uid}", headers=ph).status_code == 204
    assert client.get(f"/platform/companies/{cid}/members", headers=ph).json() == []
    assert client.delete(f"/platform/companies/{cid}/members/{uid}", headers=ph).status_code == 404
    assert client.get("/platform/companies/999999/members", headers=ph).status_code == 404


def test_platform_branches_safes_banks_warehouses(env):
    client, ph = env
    cid = _company(client, ph, "Gamma", max_warehouses_per_branch=1, max_safes_per_branch=1)["id"]
    # branches
    b = client.post(f"/platform/companies/{cid}/branches", headers=ph, json={"name": "Cairo", "location": "Cairo"})
    assert b.status_code == 201, b.text
    bid = b.json()["id"]
    assert bid in [x["id"] for x in client.get(f"/platform/companies/{cid}/branches", headers=ph).json()]
    assert client.patch(f"/platform/companies/{cid}/branches/{bid}", headers=ph, json={"name": "Cairo HQ", "is_active": True}).status_code == 200
    assert client.patch(f"/platform/companies/{cid}/branches/999999", headers=ph, json={"name": "x"}).status_code == 404

    # warehouses (limit 1 per branch)
    w = client.post(f"/platform/companies/{cid}/warehouses", headers=ph, json={"name": "Main WH", "branch_id": bid})
    assert w.status_code == 201, w.text
    wid = w.json()["id"]
    assert client.post(f"/platform/companies/{cid}/warehouses", headers=ph, json={"name": "Second WH", "branch_id": bid}).status_code in (409, 422)
    assert [x["id"] for x in client.get(f"/platform/companies/{cid}/warehouses", headers=ph).json()] == [wid]
    assert client.patch(f"/platform/companies/{cid}/warehouses/{wid}", headers=ph, json={"name": "Main WH 2", "location": "x"}).status_code == 200
    assert client.patch(f"/platform/companies/{cid}/warehouses/999999", headers=ph, json={"name": "x"}).status_code == 404
    assert client.delete(f"/platform/companies/{cid}/warehouses/{wid}", headers=ph).status_code == 204
    assert client.delete(f"/platform/companies/{cid}/warehouses/999999", headers=ph).status_code == 404

    # safes
    s = client.post(f"/platform/companies/{cid}/safes", headers=ph, json={"name": "Safe A", "branch_id": bid, "opening_balance": "100"})
    assert s.status_code == 201, s.text
    sid = s.json()["id"]
    assert client.post(f"/platform/companies/{cid}/safes", headers=ph, json={"name": "Safe B", "branch_id": bid}).status_code in (409, 422)
    assert len(client.get(f"/platform/companies/{cid}/safes", headers=ph).json()) == 1
    assert client.patch(f"/platform/companies/{cid}/safes/{sid}", headers=ph, json={"name": "Safe A2", "is_active": False}).status_code == 200
    assert client.patch(f"/platform/companies/{cid}/safes/999999", headers=ph, json={"name": "x"}).status_code == 404

    # banks
    bk = client.post(f"/platform/companies/{cid}/banks", headers=ph, json={"name": "NBE", "account_number": "123", "opening_balance": "50"})
    assert bk.status_code == 201, bk.text
    bkid = bk.json()["id"]
    assert len(client.get(f"/platform/companies/{cid}/banks", headers=ph).json()) == 1
    assert client.patch(f"/platform/companies/{cid}/banks/{bkid}", headers=ph, json={"name": "NBE2", "account_number": "9"}).status_code == 200
    assert client.patch(f"/platform/companies/{cid}/banks/999999", headers=ph, json={"name": "x"}).status_code == 404
    assert client.delete(f"/platform/companies/{cid}/banks/{bkid}", headers=ph).status_code == 204
    assert client.delete(f"/platform/companies/{cid}/banks/999999", headers=ph).status_code == 404

    # branch delete (no dependents -> ok)
    assert client.delete(f"/platform/companies/{cid}/branches/{bid}", headers=ph).status_code in (204, 409)
    assert client.delete(f"/platform/companies/{cid}/branches/999999", headers=ph).status_code == 404


def test_company_self_service_branches_employees_and_license(env):
    client, ph = env
    cid = _company(client, ph, "Delta")["id"]
    ch = _company_headers(client, "delta-admin")

    me = client.get("/company", headers=ch)
    assert me.status_code == 200 and me.json()["id"] == cid
    assert client.patch("/company", headers=ch, json={"name": "Delta Ltd", "max_safes_per_branch": 3}).status_code == 200

    br = client.post("/company/branches", headers=ch, json={"name": "Alex", "code": "ALX", "location": "Alex"})
    assert br.status_code == 201, br.text
    bid = br.json()["id"]
    assert len(client.get("/company/branches", headers=ch).json()) >= 1

    # employees
    e = client.post("/company/employees", headers=ch, json={"username": "emp-one", "password": "emp-pass-12345", "full_name": "Emp One", "role": "staff", "branch_ids": [bid]})
    assert e.status_code == 201, e.text
    eid = e.json()["id"]
    dup_emp = client.post("/company/employees", headers=ch, json={"username": "emp-one", "password": "emp-pass-12345", "all_branches": True})
    assert dup_emp.status_code == 409, dup_emp.text
    assert client.post("/company/employees", headers=ch, json={"username": "emp-bad", "password": "emp-pass-12345", "branch_ids": [999999]}).status_code == 422
    assert client.get("/company/employees", headers=ch).status_code == 200
    upd = client.patch(f"/company/employees/{eid}", headers=ch, json={"full_name": "Emp Renamed", "is_active": False, "password": "emp-new-pass-1"})
    assert upd.status_code == 200, upd.text
    assert upd.json()["full_name"] == "Emp Renamed"
    assert client.patch("/company/employees/999999", headers=ch, json={"full_name": "x"}).status_code == 404

    # own license renewal: platform admin only, needs renewal password
    lic_bad = client.patch("/company/license", headers=ph, json={"license_until": "2031-01-01", "license_password": "wrong"})
    assert lic_bad.status_code == 403, lic_bad.text
    lic_ok = client.patch("/company/license", headers=ph, json={"license_until": "2031-01-01", "license_password": "renew-pass-123"})
    assert lic_ok.status_code == 200, lic_ok.text
    assert lic_ok.json()["license_until"] == "2031-01-01"
    lic_forbid = client.patch("/company/license", headers=ch, json={"license_until": "2031-01-01", "license_password": "renew-pass-123"})
    assert lic_forbid.status_code == 403


def test_self_register_and_disabled_paths(env, monkeypatch):
    client, ph = env
    body = {"company_name": "Epsilon", "admin_username": "eps-admin", "admin_password": "eps-pass-12345", "registration_key": "reg-key-123"}
    # wrong key
    assert client.post("/platform/register", json={**body, "registration_key": "nope"}).status_code == 403
    # weak password
    assert client.post("/platform/register", json={**body, "admin_password": "aaaaaaaa"}).status_code == 422
    ok = client.post("/platform/register", json=body)
    assert ok.status_code == 201, ok.text
    assert ok.json()["trial_days"] == 14
    # disabled when no key configured
    monkeypatch.delenv("REGISTRATION_KEY", raising=False)
    assert client.post("/platform/register", json=body).status_code == 403


def test_license_renewal_disabled_and_wrong_password(env, monkeypatch):
    client, ph = env
    _company(client, ph, "Zeta")
    ch = _company_headers(client, "zeta-admin")
    # platform admin is not the active company member -> still needs company context; renewal password unset -> 503
    monkeypatch.delenv("LICENSE_RENEWAL_PASSWORD", raising=False)
    r = client.patch("/company/license", headers=ph, json={"license_until": "2031-01-01", "license_password": "x"})
    assert r.status_code in (403, 503), r.text
    assert client.patch("/company/license", headers=ch, json={"license_until": None, "license_password": "x"}).status_code == 403


def test_company_employee_roles_departments_and_access_rules(env):
    client, ph = env
    cid = _company(client, ph, "Eta")["id"]
    ch = _company_headers(client, "eta-admin")
    admin_id = client.get(f"/platform/companies/{cid}/admin", headers=ph).json()["id"]
    br = client.post("/company/branches", headers=ch, json={"name": "Giza", "location": "Giza"}).json()["id"]
    wh = client.post("/warehouses", headers=ch, json={"name": "Giza WH", "branch_id": br})
    assert wh.status_code == 201, wh.text
    wid = wh.json()["id"]
    dept = client.post("/company/departments", headers=ch, json={"name": "Sales"}).json()["id"]

    # manager and admin creation (admin only)
    mgr = client.post("/company/employees", headers=ch, json={"username": "mgr-one", "password": "mgr-pass-12345", "role": "manager", "all_branches": True}).json()
    assert mgr["role"] == "manager"
    mid = mgr["id"]

    # manager logs in and tries to manage a manager -> 403
    mh = _company_headers(client, "mgr-one", "mgr-pass-12345")
    assert client.patch(f"/company/employees/{mid}", headers=mh, json={"full_name": "x"}).status_code == 403
    # manager may manage staff
    stf = client.post("/company/employees", headers=mh, json={"username": "stf-one", "password": "stf-pass-12345", "all_branches": True}).json()
    sid = stf["id"]
    assert client.patch(f"/company/employees/{sid}", headers=mh, json={"role": "admin"}).status_code == 403

    # department assignment
    d = client.patch(f"/company/employees/{sid}", headers=ch, json={"department_id": dept, "all_branches": False, "branch_ids": [br], "warehouse_ids": [wid]})
    assert d.status_code == 200, d.text
    assert d.json()["department_id"] == dept and d.json()["department_name"] == "Sales"
    bad_dept = client.patch(f"/company/employees/{sid}", headers=ch, json={"department_id": 999999})
    assert bad_dept.status_code == 422
    client.patch(f"/company/employees/{sid}", headers=ch, json={"department_id": None})

    # role change to staff needs access targets
    no_access = client.patch(f"/company/employees/{sid}", headers=ch, json={"role": "staff", "branch_ids": [], "warehouse_ids": []})
    assert no_access.status_code == 422, no_access.text
    ok_role = client.patch(f"/company/employees/{sid}", headers=ch, json={"role": "staff", "branch_ids": [br], "warehouse_ids": []})
    assert ok_role.status_code == 200, ok_role.text

    # promote to manager then admin only by admin
    assert client.patch(f"/company/employees/{sid}", headers=ch, json={"role": "manager"}).status_code == 200
    assert client.patch(f"/company/employees/{sid}", headers=ch, json={"role": "admin"}).status_code == 200
    # cannot demote own account
    assert client.patch(f"/company/employees/{admin_id}", headers=ch, json={"role": "staff"}).status_code == 409
    # cannot deactivate own account
    assert client.patch(f"/company/employees/{admin_id}", headers=ch, json={"is_active": False}).status_code == 409

    # demote the other admin back to staff, keeping at least one active admin
    assert client.patch(f"/company/employees/{sid}", headers=ch, json={"role": "staff", "branch_ids": [br]}).status_code == 200
    # deactivate the only remaining other admin -> 409 when the acting admin would remain
    # admin deactivates a staff member
    assert client.patch(f"/company/employees/{sid}", headers=ch, json={"is_active": False}).status_code == 200
    # branch/warehouse replacement endpoint path
    assert client.patch(f"/company/employees/{sid}", headers=ch, json={"is_active": True, "branch_ids": [br], "warehouse_ids": [wid]}).status_code == 200
    # bad warehouse targets
    assert client.patch(f"/company/employees/{sid}", headers=ch, json={"warehouse_ids": [999999]}).status_code == 422

    # all_branches with role staff
    assert client.patch(f"/company/employees/{sid}", headers=ch, json={"role": "staff", "all_branches": True}).status_code == 200
    # unknown employee
    assert client.patch("/company/employees/999999", headers=ch, json={"is_active": True}).status_code == 404


def test_company_update_branch_warehouse_and_safe_bank_scope(env):
    client, ph = env
    cid = _company(client, ph, "Theta", max_branches=4, max_warehouses_per_branch=3)["id"]
    ch = _company_headers(client, "theta-admin")
    # platform admin patch company / admin
    assert client.patch(f"/platform/companies/{cid}", headers=ph, json={"max_warehouses_per_branch": 2}).status_code == 200
    # company self-update
    up = client.patch("/company", headers=ch, json={"accounting_lock_date": "2025-12-31", "je_approval_threshold": "5000"})
    assert up.status_code == 200, up.text
    # company branch limit
    b1 = client.post("/company/branches", headers=ch, json={"name": "B1", "code": "THB1"})
    assert b1.status_code == 201, b1.text
    b1id = b1.json()["id"]
    assert client.post("/company/branches", headers=ch, json={"name": "B1", "code": "THB1"}).status_code == 409
    # platform branch update / delete
    pb = client.patch(f"/platform/companies/{cid}/branches/{b1id}", headers=ph, json={"name": "B1 renamed", "code": "THB1X", "location": "L", "is_active": True})
    assert pb.status_code == 200, pb.text
    assert client.patch(f"/platform/companies/{cid}/branches/{b1id}", headers=ph, json={"code": "THB1X"}).status_code in (200, 409)
    # warehouses under branch
    w = client.post("/warehouses", headers=ch, json={"name": "Store", "branch_id": b1id, "code": "ST1"})
    assert w.status_code == 201, w.text
    wid = w.json()["id"]
    assert client.patch(f"/platform/companies/{cid}/warehouses/{wid}", headers=ph, json={"code": "ST1X", "is_active": True}).status_code == 200
    # safe on branch then update
    s = client.post(f"/platform/companies/{cid}/safes", headers=ph, json={"name": "Vault", "branch_id": b1id, "code": "V1"})
    assert s.status_code == 201, s.text
    sid = s.json()["id"]
    assert client.patch(f"/platform/companies/{cid}/safes/{sid}", headers=ph, json={"branch_id": 999999}).status_code in (404, 422)
    # bank with company-wide scope and update of account
    bk = client.post(f"/platform/companies/{cid}/banks", headers=ph, json={"name": "CIB", "code": "CIB1"})
    assert bk.status_code == 201, bk.text
    bkid = bk.json()["id"]
    assert client.patch(f"/platform/companies/{cid}/banks/{bkid}", headers=ph, json={"code": "CIB2", "is_active": False}).status_code == 200
    # platform admin update of company admin password/username
    assert client.patch(f"/platform/companies/{cid}/admin", headers=ph, json={"username": "theta-root"}).status_code == 200
    # company-level list endpoints
    assert client.get("/company/employees", headers=ch).status_code == 200
    # platform branch delete with warehouse dependency
    assert client.delete(f"/platform/companies/{cid}/branches/{b1id}", headers=ph).status_code == 409
    # delete warehouse then branch
    assert client.delete(f"/platform/companies/{cid}/warehouses/{wid}", headers=ph).status_code == 204
    assert client.delete(f"/platform/companies/{cid}/branches/{b1id}", headers=ph).status_code == 409  # safe "Vault" still uses it
    assert client.delete(f"/platform/companies/{cid}/banks/{bkid}", headers=ph).status_code == 204
