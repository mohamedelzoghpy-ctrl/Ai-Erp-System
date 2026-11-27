"""قواعد الإجبار في استيراد الموردين الكامل (طلب 2026-11-20):

الإجباري الأربعة: الكود · الاسم · الرصيد الافتتاحي · النشط — وأي عمود آخر اختياري
لا يمنع الرفع عند تركه فاضيًا. العلامة المميزة للقالب الكامل = وجود عمود «نشط»؛
قالب رفع الأرصدة الخفيف (بلا عمود نشط) يبقى متسامحًا: كود تلقائي وتخطي صامت.
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app

FULL = "الكود,الاسم,جهة الاتصال,الهاتف,البريد الإلكتروني,العنوان,الرصيد الافتتاحي,نشط\n"

# تخطيط القالب المولّد فعليًا: عنوان + سطر تعليمات يذكر أسماء الأعمدة + صف فاضي ثم العناوين
TEMPLATE_LIKE = (
    "اسم شركتك — نموذج استيراد الموردون\n"
    "املأ الصفوف تحت العناوين ثم استوردها — غيّر الأسماء أو احذف صفوف الأمثلة"
    " — إجباري: الكود · الاسم · الرصيد الافتتاحي · النشط، والباقي اختياري\n"
    "\n"
    + FULL +
    "SUP-9,مورد من القالب,,,,,0,نعم\n"
)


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


def ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


def test_template_instruction_row_is_not_header(api):
    """سطر تعليمات القالب يذكر الكود/الاسم/الرصيد في خلية واحدة — يجب ألا يُؤخذ كصف عناوين.

    الخطأ 2026-11-21: كانت عناوين الأعمدة تُقرأ من سطر التعليمات فيتطابق كل عمود
    مع العمود الأول فيفشل الاستيراد برصيد افتتاحي غير صالح «الكود».
    """
    c = api
    out = ok(c.post("/data-io/parties/import/xlsx?kind=supplier",
                    files={"file": ("template.csv", TEMPLATE_LIKE.encode("utf-8"), "text/csv")}))
    assert out["errors"] == [], out["errors"]
    assert out["created"] == 1
    sup = ok(c.get("/suppliers"))[0]
    assert sup["name"] == "مورد من القالب" and sup["code"] == "SUP-9"
    assert int(float(sup["opening_balance"])) == 0


def test_supplier_full_import_required_columns(api):
    """الأربعة إجبارية في القالب الكامل للموردين — الباقي اختياري ولا يمنع الرفع."""
    c = api
    rows = (
        ",مورد بلا كود,مسؤول,0100,,القاهرة,500,نعم\n"       # بلا كود
        "SUP-2,,مسؤول,0100,,القاهرة,500,نعم\n"              # بلا اسم (الصف به بيانات)
        "SUP-3,مورد ثلاث,,0100,,القاهرة,,نعم\n"             # بلا رصيد افتتاحي
        "SUP-4,مورد أربعة,,0100,,القاهرة,500,\n"            # بلا نشط
        "SUP-5,مورد خمسة,,,,,0,نعم\n"                       # سليم — الاختياري كله فاضي
        ",,,,,,,\n"                                          # صف فارغ تمامًا = تخطي صامت
    )
    out = ok(c.post("/data-io/parties/import/xlsx?kind=supplier",
                    files={"file": ("sup.csv", (FULL + rows).encode("utf-8"), "text/csv")}))
    errors = {e["error"] for e in out["errors"]}
    assert any("الكود مطلوب" in e for e in errors), errors
    assert any("الاسم مطلوب" in e for e in errors), errors
    assert any("الرصيد الافتتاحي مطلوب" in e for e in errors), errors
    assert any("حالة النشط مطلوبة" in e for e in errors), errors
    assert out["created"] == 1  # المورد الخامس فقط نجح — الاختياري الفاضي لم يمنعه
    # الصف الفارغ تمامًا لا يصل أصلاً (قارئ الملف يصفّيه upstream) ولا يولّد خطأً
    assert all("فارغ" not in e for e in errors)
    sups = ok(c.get("/suppliers"))
    assert len(sups) == 1
    assert sups[0]["code"] == "SUP-5"
    assert int(float(sups[0]["opening_balance"])) == 0


def test_supplier_full_import_all_optional_empty_still_imports(api):
    """مورد بملء الإجباري فقط: جهة الاتصال/الهاتف/البريد/العنوان فارغة = رفع سليم."""
    c = api
    rows = "SUP-10,مورد إجباري فقط,,,,,0,نعم\n"
    out = ok(c.post("/data-io/parties/import/xlsx?kind=supplier",
                    files={"file": ("sup.csv", (FULL + rows).encode("utf-8"), "text/csv")}))
    assert out["created"] == 1 and out["errors"] == []
    sup = ok(c.get("/suppliers"))[0]
    assert sup["name"] == "مورد إجباري فقط" and sup["is_active"] is True


def test_customer_full_template_stays_lenient(api):
    """العملاء على القالب الكامل يبقون كما هم: كود تلقائي ورصيد/نشط اختياري."""
    c = api
    rows = (
        ",عميل بلا كود,,,,,,\n"            # كود يتولد تلقائيًا
        ",عميل بلا رصيد ولا نشط,,,,,,\n"   # لا خطأ إجباري للعملاء
    )
    out = ok(c.post("/data-io/parties/import/xlsx?kind=customer",
                    files={"file": ("cust.csv", (FULL + rows).encode("utf-8"), "text/csv")}))
    assert out["created"] == 2 and out["errors"] == []


def test_supplier_minimal_template_stays_lenient(api):
    """قالب رفع الأرصدة الخفيف (بلا عمود نشط): الكود يتولد تلقائيًا — سلوكه محفوظ."""
    c = api
    rows = "الكود,الاسم,هاتف المورد,الرصيد\n,مورد أرصدة,0100,250\n"
    out = ok(c.post("/data-io/parties/import/xlsx?kind=supplier",
                    files={"file": ("bal.csv", rows.encode("utf-8"), "text/csv")}))
    assert out["created"] == 1, out
    sup = ok(c.get("/suppliers"))[0]
    assert sup["code"] and sup["code"] != ""  # كود تلقائي
    assert int(float(sup["opening_balance"])) == 250
