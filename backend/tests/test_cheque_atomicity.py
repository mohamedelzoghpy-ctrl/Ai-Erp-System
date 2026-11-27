"""ذرّية الشيكات (G6 — تدقيق 2026-11-18): كل فعل على الشيك يجب أن يحدث مرة واحدة بالضبط.

يغطي: منع التكرار (تحصيل/إيداع/صرف مرتين) · حراس الاتجاه والحالة · حركة الأرصدة
مرة واحدة بالضبط · توازن القيد (حافظة ↔ وجهة النقدية) · منع الارتجاع بعد التحقق ·
ارتجاع ثم تحصيل ممنوع.
"""
import pytest
from datetime import date
from decimal import Decimal
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app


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
    assert client.post("/auth/setup", json={"username": "boss", "password": "long-password-123"}).status_code == 201
    token = client.post("/auth/login", data={"username": "boss", "password": "long-password-123"}).json()["access_token"]
    client.headers["Authorization"] = f"Bearer {token}"
    yield client
    app.dependency_overrides.pop(get_db, None)


def _branch(api):
    return api.post("/company/branches", json={"name": "فرع الشيكات"}).json()


def _bank(api, name="بنك ذرّية"):
    r = api.post("/banks", json={"name": name, "branch_id": _branch(api)["id"]})
    assert r.status_code == 201, r.text
    return r.json()


def _safe(api, name="خزينة ذرّية"):
    r = api.post("/safes", json={"name": name, "branch_id": _branch(api)["id"]})
    assert r.status_code == 201, r.text
    return r.json()


def _customer(api, name="عميل ذرّية"):
    return api.post("/customers", json={"name": name}).json()


def _supplier(api, name="مورد ذرّية"):
    return api.post("/suppliers", json={"name": name}).json()


def _account_balance(api, code):
    return {a["code"]: a for a in api.get("/chart-of-accounts").json()}[code]


def _bal(api, code) -> Decimal:
    return Decimal(str(_account_balance(api, code)["balance"]))


def _received_cheque(api, bank, customer, amount="400", number="CHQ-001"):
    r = api.post("/cheques", json={
        "direction": "received", "number": number, "bank_id": bank["id"],
        "amount": amount, "customer_id": customer["id"], "cheque_date": str(date.today()),
    })
    assert r.status_code == 201, r.text
    return r.json()


def _issued_cheque(api, bank, supplier, amount="300", number="CHQ-OUT-001"):
    r = api.post("/cheques", json={
        "direction": "issued", "number": number, "bank_id": bank["id"],
        "amount": amount, "supplier_id": supplier["id"], "cheque_date": str(date.today()),
    })
    assert r.status_code == 201, r.text
    return r.json()


# ================================================== 1) التحصيل النقدي: مرة واحدة بالضبط
def test_collect_moves_safe_and_portfolio_exactly_once(api):
    bank, safe, customer = _bank(api), _safe(api), _customer(api)
    cheque = _received_cheque(api, bank, customer, amount="400")

    portfolio_before = _bal(api, "1115")
    safe_before = Decimal(str(api.get(f"/safes/{safe['id']}").json()["balance"]))
    r = api.post(f"/cheques/{cheque['id']}/collect", json={"safe_id": safe["id"]})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "collected"

    # الحركة مرة واحدة بالضبط: الخزينة +400 وحافظة المقبوضة −400
    assert Decimal(str(api.get(f"/safes/{safe['id']}").json()["balance"])) - safe_before == Decimal("400")
    assert portfolio_before - _bal(api, "1115") == Decimal("400")

    # التحصيل الثاني ممنوع: 409 بلا أي حركة جديدة
    r2 = api.post(f"/cheques/{cheque['id']}/collect", json={"safe_id": safe["id"]})
    assert r2.status_code == 409, r2.text
    assert Decimal(str(api.get(f"/safes/{safe['id']}").json()["balance"])) - safe_before == Decimal("400")
    assert portfolio_before - _bal(api, "1115") == Decimal("400")

    # الإيداع بعد التحصيل ممنوع (نفس الحالة النهائية "collected")
    assert api.post(f"/cheques/{cheque['id']}/deposit", json={"bank_id": bank["id"]}).status_code == 409


def test_deposit_moves_bank_and_portfolio_exactly_once(api):
    bank, customer = _bank(api), _customer(api)
    cheque = _received_cheque(api, bank, customer, amount="250", number="CHQ-002")

    portfolio_before = _bal(api, "1115")
    bank_before = Decimal(str(api.get(f"/banks/{bank['id']}").json()["balance"]))
    r = api.post(f"/cheques/{cheque['id']}/deposit", json={"bank_id": bank["id"]})
    assert r.status_code == 200, r.text

    assert Decimal(str(api.get(f"/banks/{bank['id']}").json()["balance"])) - bank_before == Decimal("250")
    assert portfolio_before - _bal(api, "1115") == Decimal("250")

    # إيداع ثانٍ ممنوع — والتحصيل النقدي بعد الإيداع ممنوع أيضًا
    assert api.post(f"/cheques/{cheque['id']}/deposit", json={"bank_id": bank["id"]}).status_code == 409
    assert api.post(f"/cheques/{cheque['id']}/collect", json={"safe_id": _safe(api)["id"]}).status_code == 409
    # الرصيد لم يتأثر بالمحاولات المرفوضة
    assert Decimal(str(api.get(f"/banks/{bank['id']}").json()["balance"])) - bank_before == Decimal("250")


# ================================================== 2) صرف شيك مصروف: مرة واحدة + حراس الاتجاه
def test_cash_out_moves_bank_once_and_rejects_repeats(api):
    bank, supplier = _bank(api), _supplier(api)
    cheque = _issued_cheque(api, bank, supplier, amount="300")

    portfolio_before = _bal(api, "2111")
    bank_before = Decimal(str(api.get(f"/banks/{bank['id']}").json()["balance"]))
    r = api.post(f"/cheques/{cheque['id']}/cash-out")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cashed"

    # بنك −300 (خرجت القيمة) وحافظة المصروفة عادت للصفر (الالتزام صار فعليًا على البنك)
    assert Decimal(str(api.get(f"/banks/{bank['id']}").json()["balance"])) - bank_before == Decimal("-300")
    assert _bal(api, "2111") == portfolio_before - Decimal("300")

    # صرف ثانٍ ممنوع — بلا أي حركة
    r2 = api.post(f"/cheques/{cheque['id']}/cash-out")
    assert r2.status_code == 409, r2.text
    assert Decimal(str(api.get(f"/banks/{bank['id']}").json()["balance"])) - bank_before == Decimal("-300")
    # الارتجاع بعد الصرف ممنوع (البنك دفع فعلًا)
    assert api.post(f"/cheques/{cheque['id']}/return").status_code == 409


def test_direction_guards_reject_cross_actions(api):
    bank, customer, supplier = _bank(api), _customer(api), _supplier(api)
    received = _received_cheque(api, bank, customer, number="CHQ-003")
    issued = _issued_cheque(api, bank, supplier, number="CHQ-004")

    # تحصيل/إيداع شيك مصروف ممنوع — وصرف شيك مقبوض ممنوع
    assert api.post(f"/cheques/{issued['id']}/collect", json={"safe_id": _safe(api)["id"]}).status_code == 409
    assert api.post(f"/cheques/{issued['id']}/deposit", json={"bank_id": bank["id"]}).status_code == 409
    assert api.post(f"/cheques/{received['id']}/cash-out").status_code == 409
    # لا شيء تغيّر في الحافظتين
    assert _bal(api, "1115") == Decimal("400")
    assert _bal(api, "2111") == Decimal("300")


# ================================================== 3) الارتجاع: الذرّية في الاتجاهين
def test_return_then_collect_is_blocked(api):
    bank, customer = _bank(api), _customer(api)
    cheque = _received_cheque(api, bank, customer, number="CHQ-005")

    assert api.post(f"/cheques/{cheque['id']}/return").status_code == 200
    assert api.post(f"/cheques/{cheque['id']}/return").status_code == 409  # ارتجاع مرتين ممنوع
    assert api.post(f"/cheques/{cheque['id']}/collect", json={"safe_id": _safe(api)["id"]}).status_code == 409
    assert api.post(f"/cheques/{cheque['id']}/deposit", json={"bank_id": bank["id"]}).status_code == 409
    # حافظة المقبوضة رجعت للصفر (السند أُبطل) — لا بقايا
    assert _bal(api, "1115") == Decimal("0")


def test_return_issued_cheque_restores_bank_and_portfolio(api):
    bank, supplier = _bank(api), _supplier(api)
    cheque = _issued_cheque(api, bank, supplier, amount="150", number="CHQ-006")

    assert api.post(f"/cheques/{cheque['id']}/return").status_code == 200
    # بطلان سند الإنشاء عكس قيد الحافظة: 2111 رجعت للصفر، والبنك لم يتحرك أصلًا
    assert _bal(api, "2111") == Decimal("0")
    assert api.post(f"/cheques/{cheque['id']}/cash-out").status_code == 409
    p = [x for x in api.get("/payments").json() if x["id"] == cheque["payment_id"]][0]
    assert p["status"] == "voided"


# ================================================== 4) توازن القيود المرجعية CHQ-*
def test_every_cheque_action_posts_a_balanced_entry(api):
    bank, safe, customer = _bank(api), _safe(api), _customer(api)
    cheque = _received_cheque(api, bank, customer, amount="90", number="CHQ-007")

    r = api.post(f"/cheques/{cheque['id']}/collect", json={"safe_id": safe["id"]})
    assert r.status_code == 200, r.text

    entries = api.get("/journal-entries").json()
    chq = [e for e in entries if e.get("reference") == f"CHQ-{cheque['id']}"]
    # سند الإنشاء لا يحمل مرجع CHQ — التحصيل فقط؛ قيد واحد متوازن
    assert len(chq) == 1, f"expected exactly 1 CHQ entry, got {len(chq)}"
    legs = chq[0].get("lines") or chq[0].get("items") or []
    total_d = sum(Decimal(str(l["debit"])) for l in legs)
    total_c = sum(Decimal(str(l["credit"])) for l in legs)
    assert total_d == total_c == Decimal("90"), (total_d, total_c)

    # فعل مرفوض لا يضيف قيدًا
    api.post(f"/cheques/{cheque['id']}/collect", json={"safe_id": safe["id"]})
    entries2 = api.get("/journal-entries").json()
    assert len([e for e in entries2 if e.get("reference") == f"CHQ-{cheque['id']}"]) == 1
