"""انحدار انحراف دفتر المخزون (2026-11-27): حذف أذون الاستلام/الصرف يجب أن يُبقي
مجموع دفتر الحركات = الرصيد المُخزَّن — كان الحذف يضاعف أثر المستند في الدفتر
(حذف الحركة الأصلية + حركة تعويض معًا) فتصبح التقارير المبنية على الدفتر منحرفة.

الاختبار black-box خالص: يقارن GET /products/{id}/movements مع GET /products/{id}/stock
— بلا وصول مباشر لقاعدة البيانات ولا استعلامات خام.
"""
import pytest
from fastapi.testclient import TestClient
from pathlib import PurePosixPath
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from urllib.parse import quote

from app.database import Base, get_db
from app.main import app

from tests.test_warehouse_stock import make_product, make_warehouses, ok, by_wh  # noqa: F401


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


def _api_path(prefix: str, *segments) -> str:
    """مسار API آمن: كل مقطع ديناميكي مُرمَّز ومُركَّب عبر مسار POSIX."""
    path = PurePosixPath(prefix)
    for seg in segments:
        path = path / quote(str(seg), safe="")
    return str(path)


def _ledger_by_warehouse(client, product_id: int) -> dict:
    rows = ok(client.get(_api_path("/products", product_id, "movements")))
    totals: dict = {}
    for m in rows:
        wid = m.get("warehouse_id")
        if wid is None:
            continue
        totals[wid] = totals.get(wid, 0.0) + float(m["change"])
    return totals


def _assert_no_drift(client, product_id: int, message: str) -> None:
    """دفتر الحركات يجب أن يساوي الرصيد المُخزَّن لكل مخزن — صفر انحراف."""
    ledger = _ledger_by_warehouse(client, product_id)
    cached = by_wh(client, product_id)
    for wid, qty in cached.items():
        assert ledger.get(wid, 0.0) == pytest.approx(qty), message
    for wid, qty in ledger.items():
        assert cached.get(wid, 0.0) == pytest.approx(qty), message


def test_incoming_and_outgoing_delete_keep_ledger_equal_to_cached_stock(api):
    client = api
    w1, w2 = make_warehouses(client)
    product = make_product(client, "LEDGER-01", 10, w1["id"])
    _assert_no_drift(client, product["id"], "الرصيد الافتتاحي متسق")

    incoming = ok(client.post("/incoming-stock", json={
        "branch_id": w1["branch_id"], "warehouse_id": w1["id"],
        "product_id": product["id"], "quantity": 3,
    }), 201)
    assert by_wh(client, product["id"])[w1["id"]] == 13
    _assert_no_drift(client, product["id"], "الإذن الوارد نفسه لا يجب أن يُحدث انحرافًا")

    assert client.delete(_api_path("/incoming-stock", incoming["reference"])).status_code == 204
    assert by_wh(client, product["id"])[w1["id"]] == 10
    _assert_no_drift(client, product["id"], "حذف الإذن الوارد: الدفتر = الرصيد بلا ازدواج")

    outgoing = ok(client.post("/outgoing-stock", json={
        "branch_id": w1["branch_id"], "warehouse_id": w1["id"],
        "product_id": product["id"], "quantity": 2,
    }), 201)
    assert by_wh(client, product["id"])[w1["id"]] == 8
    _assert_no_drift(client, product["id"], "الإذن الصادر نفسه لا يُحدث انحرافًا")

    assert client.delete(_api_path("/outgoing-stock", outgoing["reference"])).status_code == 204
    assert by_wh(client, product["id"])[w1["id"]] == 10
    _assert_no_drift(client, product["id"], "حذف الإذن الصادر: الدفتر = الرصيد المُخزَّن بلا ازدواج")
