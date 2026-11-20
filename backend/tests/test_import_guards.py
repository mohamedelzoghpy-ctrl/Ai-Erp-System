"""اختبارات حراس الاستيراد المضافة 2026-11-19:

كشوف البنوك: معاينة بلا كتابة · كشف التكرار داخل الملف وعند إعادة الرفع (نفس
التاريخ/المبلغ/الوصف) · الاستيراد الخلفي بعدّاد تقدم.
ETA الوارد: تقرير المكرر بدل التجاهل الصامت · معاينة · مهمة خلفية.
حضور HR: dry_run بلا كتابة · تبليلغ التكرار داخل الطلب.
شجرة الحسابات: تكرار الكود داخل الملف · تقرير الموجود مسبقًا · أنواع غير معروفة.
"""
import io
import time

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app


@pytest.fixture()
def api(tmp_path):
    # قاعدة ملف مؤقت (وليس StaticPool ذاكرية): خيوط الاستيراد الخلفية تفتح اتصالًا
    # منفصلًا لكل جلسة كالإنتاج — المشاركة على اتصال واحد تفسد المعاملات المتوازية.
    engine = create_engine(f"sqlite:///{tmp_path}/import_guards.db", connect_args={"check_same_thread": False})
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


def _bank(c) -> dict:
    r = c.post("/company/branches", json={"name": "فرع الاستيراد"})
    assert r.status_code in (200, 201), r.text
    branch = ok(c.get("/company/branches"))[0]
    return ok(c.post("/banks", json={"name": "بنك الاستيراد", "branch_id": branch["id"]}), 201)


CSV_OK = "date,description,amount\n2026-11-01,تحويل داخل,1000\n2026-11-02,شيك صادر,-500\n"
CSV_DUP_IN_FILE = "date,description,amount\n2026-11-01,تحويل داخل,1000\n2026-11-01,تحويل داخل,1000\n"
CSV_BAD = "date,description,amount\nbad-date,سطر تالف,10\n2026-11-02,شيك صادر,-500\n"


# ================================================== كشوف البنوك
def test_bank_statement_preview_writes_nothing(api):
    c = api
    bank = _bank(c)
    r = c.post(f"/banks/{bank['id']}/statements/import", files={"file": ("st.csv", CSV_OK, "text/csv")}, params={"preview": True})
    out = ok(r)
    assert out["preview"] is True
    assert out["will_create"] == 2
    assert out["duplicates"] == 0
    assert out["errors"] == []
    assert len(out["sample"]) == 2
    # المعاينة لا تكتب — السطور لسه فاضية
    assert ok(c.get(f"/banks/{bank['id']}/statements")) == []


def test_bank_statement_apply_then_reupload_reports_duplicates(api):
    c = api
    bank = _bank(c)
    out = ok(c.post(f"/banks/{bank['id']}/statements/import", files={"file": ("st.csv", CSV_OK, "text/csv")}))
    assert out["preview"] is False and out["created"] == 2
    # إعادة رفع نفس الكشف: كل السطور مكررة (نفس التاريخ/المبلغ/الوصف) — نجاح مع تقرير، لا يُكتب مرتين
    out2 = ok(c.post(f"/banks/{bank['id']}/statements/import", files={"file": ("st.csv", CSV_OK, "text/csv")}))
    assert out2["duplicates"] == 2
    assert out2["created"] == 0
    assert any("موجود مسبقًا" in n for n in out2["duplicate_notes"])
    lines = ok(c.get(f"/banks/{bank['id']}/statements"))
    assert len(lines) == 2


def test_bank_statement_in_file_duplicate_is_reported_and_skipped(api):
    c = api
    bank = _bank(c)
    out = ok(c.post(f"/banks/{bank['id']}/statements/import", files={"file": ("st.csv", CSV_DUP_IN_FILE, "text/csv")}))
    assert out["created"] == 1
    assert out["duplicates"] == 1
    assert any("مكرر داخل الملف" in n for n in out["duplicate_notes"])
    assert len(ok(c.get(f"/banks/{bank['id']}/statements"))) == 1


def test_bank_statement_bad_rows_are_listed(api):
    c = api
    bank = _bank(c)
    out = ok(c.post(f"/banks/{bank['id']}/statements/import", files={"file": ("st.csv", CSV_BAD, "text/csv")}))
    assert out["created"] == 1
    assert any("bad-date" in e for e in out["errors"])


def test_bank_statement_xlsx_import(api):
    c = api
    bank = _bank(c)
    wb = Workbook()
    ws = wb.active
    ws.append(["date", "description", "amount"])
    ws.append(["2026-11-05", "ايداع اكسل", 750])
    buf = io.BytesIO()
    wb.save(buf)
    out = ok(c.post(f"/banks/{bank['id']}/statements/import",
                    files={"file": ("st.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}))
    assert out["created"] == 1


def test_bank_statement_job_flow_with_progress(api):
    c = api
    bank = _bank(c)
    r = c.post(f"/banks/{bank['id']}/statements/import/jobs",
               files={"file": ("st.csv", CSV_OK, "text/csv")}, data={"preview": "1"})
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    snap = None
    for _ in range(100):
        snap = ok(c.get(f"/banks/{bank['id']}/statements/import/jobs/{job_id}"))
        if snap["status"] == "done":
            break
        time.sleep(0.05)
    assert snap is not None and snap["status"] == "done", snap
    assert snap["result"]["preview"] is True
    assert snap["result"]["will_create"] == 2
    assert 0 <= snap["pct"] <= 100


def test_bank_statement_job_apply_creates_lines(api):
    c = api
    bank = _bank(c)
    r = c.post(f"/banks/{bank['id']}/statements/import/jobs",
               files={"file": ("st.csv", CSV_OK, "text/csv")}, data={"preview": "0"})
    job_id = r.json()["job_id"]
    snap = None
    for _ in range(100):
        snap = ok(c.get(f"/banks/{bank['id']}/statements/import/jobs/{job_id}"))
        if snap["status"] == "done":
            break
        time.sleep(0.05)
    assert snap["status"] == "done", snap
    assert snap["result"]["created"] == 2
    assert len(ok(c.get(f"/banks/{bank['id']}/statements"))) == 2


# ================================================== ETA الوارد
def _eta_xlsx(rows: list[tuple]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(["issuerTin", "issuerName", "internalID", "internalCode", "quantity", "unitPrice"])
    for row in rows:
        ws.append(list(row))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_eta_incoming_preview_and_duplicate_reporting(api):
    c = api
    data = _eta_xlsx([("111", "مورد أ", "INV-1", "C1", "2", "50"),
                      ("222", "مورد ب", "INV-2", "C2", "1", "100")])
    out = ok(c.post("/eta/incoming/import", files={"file": ("in.xlsx", data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}, params={"preview": True}), 201)
    assert out["preview"] is True and out["will_create"] == 2
    assert ok(c.get("/eta/incoming")) == []  # المعاينة بلا كتابة

    out2 = ok(c.post("/eta/incoming/import", files={"file": ("in.xlsx", data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}), 201)
    assert out2["imported"] == 2 and out2["duplicates"] == 0

    # رفع الملف مرة تانية: الفاتورتان مكررتان — يُبلَّغ بدل التجاهل الصامت ولا تتكرر
    out3 = ok(c.post("/eta/incoming/import", files={"file": ("in.xlsx", data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}), 201)
    assert out3["imported"] == 0
    assert out3["duplicates"] == 2
    assert any("موجودة مسبقًا" in n for n in out3["duplicate_notes"])
    assert len(ok(c.get("/eta/incoming"))) == 2


def test_eta_incoming_job_flow(api):
    c = api
    data = _eta_xlsx([("333", "مورد ج", "INV-3", "C3", "5", "20")])
    r = c.post("/eta/incoming/import/jobs", files={"file": ("in.xlsx", data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}, data={"preview": "0"})
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    snap = None
    for _ in range(100):
        snap = ok(c.get(f"/eta/incoming/import/jobs/{job_id}"))
        if snap["status"] == "done":
            break
        time.sleep(0.05)
    assert snap is not None and snap["status"] == "done", snap
    assert snap["result"]["imported"] == 1
    assert len(ok(c.get("/eta/incoming"))) == 1


# ================================================== حضور HR
def test_attendance_dry_run_and_in_request_duplicates(api):
    c = api
    ok(c.post("/hr/employees", json={"full_name": "موظف حضور", "code": "EG-99", "hire_date": "2026-01-01", "base_salary": "5000"}), 201)
    rows = [
        {"employee_code": "EG-99", "work_date": "2026-11-10", "check_in": "08:00", "check_out": "16:00"},
        {"employee_code": "EG-99", "work_date": "2026-11-10", "check_in": "09:00", "check_out": "17:00"},  # مكرر
        {"employee_code": "XX-404", "work_date": "2026-11-10"},  # كود غير معروف
    ]
    out = ok(c.post("/hr/attendance/import", json={"rows": rows, "dry_run": True}))
    assert out["preview"] is True
    assert out["created"] == 1
    assert out["duplicates"] == 1
    assert any("EG-99" in e and "تكرار" in e for e in out["errors"])
    assert any("XX-404" in e for e in out["errors"])
    # dry_run لا يكتب شيئًا
    assert ok(c.get("/hr/attendance")) == []

    out2 = ok(c.post("/hr/attendance/import", json={"rows": rows, "dry_run": False}))
    assert out2["preview"] is False
    assert out2["created"] == 1 and out2["duplicates"] == 1
    items = ok(c.get("/hr/attendance"))
    assert len(items) == 1
    assert items[0]["check_in"] == "08:00"  # أول سطر يُطبَّق — لا كتابة فوقه بصمت


# ================================================== شجرة الحسابات
def test_coa_import_preview_and_guards(api):
    c = api
    csv_data = "code,name,type\n4101,مبيعات موجودة,expense\n4101,تكرار داخل الملف,revenue,\n9999,حساب جديد,asset\n8888,نوع غلط,whatever\n"
    out = ok(c.post("/chart-of-accounts/import", files={"file": ("coa.csv", csv_data, "text/csv")}, params={"preview": True}))
    assert out["preview"] is True
    assert out["duplicates"] == 1  # 4101 مرتين داخل الملف
    assert out["skipped_existing"] == 1  # 4101 موجود في الشجرة الافتراضية
    assert out["will_create"] == 1  # 9999 فقط
    assert any("نوع حساب غير معروف" in e for e in out["errors"])

    out2 = ok(c.post("/chart-of-accounts/import", files={"file": ("coa.csv", csv_data, "text/csv")}))
    assert out2["created"] == 1
    assert out2["skipped_existing"] == 1
    codes = {a["code"] for a in ok(c.get("/chart-of-accounts"))}
    assert "9999" in codes


def _coa_xlsx(rows: list[tuple]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(["code", "name", "type"])
    for row in rows:
        ws.append(list(row))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_coa_import_xlsx_job_flow_with_progress(api):
    c = api
    data = _coa_xlsx([("7101", "مصروف تدريب", "expense"), ("7102", "مصروف صيانة", "expense")])
    r = c.post("/chart-of-accounts/import/jobs",
               files={"file": ("coa.xlsx", data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
               data={"preview": "1"})
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    snap = None
    for _ in range(100):
        snap = ok(c.get(f"/chart-of-accounts/import/jobs/{job_id}"))
        if snap["status"] == "done":
            break
        time.sleep(0.05)
    assert snap is not None and snap["status"] == "done", snap
    assert snap["result"]["preview"] is True
    assert snap["result"]["will_create"] == 2
    before = len(ok(c.get("/chart-of-accounts")))

    r2 = c.post("/chart-of-accounts/import/jobs",
                files={"file": ("coa.xlsx", data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
                data={"preview": "0"})
    job_id2 = r2.json()["job_id"]
    snap2 = None
    for _ in range(100):
        snap2 = ok(c.get(f"/chart-of-accounts/import/jobs/{job_id2}"))
        if snap2["status"] == "done":
            break
        time.sleep(0.05)
    assert snap2 is not None and snap2["status"] == "done", snap2
    assert snap2["result"]["created"] == 2
    codes = {a["code"] for a in ok(c.get("/chart-of-accounts"))}
    assert {"7101", "7102"} <= codes
    # إعادة الرفع: الاثنان موجودان مسبقًا — لا تكرار
    r3 = c.post("/chart-of-accounts/import/jobs",
                files={"file": ("coa.xlsx", data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
                data={"preview": "1"})
    job_id3 = r3.json()["job_id"]
    snap3 = None
    for _ in range(100):
        snap3 = ok(c.get(f"/chart-of-accounts/import/jobs/{job_id3}"))
        if snap3["status"] == "done":
            break
        time.sleep(0.05)
    assert snap3["result"]["skipped_existing"] == 2
    assert snap3["result"]["duplicates"] == 0
    assert len(ok(c.get("/chart-of-accounts"))) == before + 2
