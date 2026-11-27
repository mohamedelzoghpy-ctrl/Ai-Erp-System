"""HR — الموظفون والملخص والعقود والمستندات والسجل الوظيفي (مقسّم من hr.py الأحادي — تدقيق 2026-11-18)."""

from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ... import models, schemas
from ...audit import audit
from ...codegen import unique_code
from ...database import get_db
from ...deps import get_current_user, require_manager
from ...pagination import paginate
from ...permissions import apply_field_masks
from .common import (
    _ALLOWED_DOC_MIMES,
    _MAX_FILE_BYTES,
    _auto_move,
    _detail_out,
    _document_out,
    _employee_or_404,
    _employee_out,
    _national_id_taken,
    _snapshot_move,
    _validate_fk,
    _validate_user_link,
)

router = APIRouter(prefix="/hr", tags=["hr"])


# ------------------------------------------------------------------ employees

@router.get("/employees", response_model=List[schemas.HrEmployeeOut])
def list_employees(
    response: Response,
    search: Optional[str] = None,
    employee_status: Optional[str] = None,
    department_id: Optional[int] = None,
    branch_id: Optional[int] = None,
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    q = db.query(models.HrEmployee).filter(models.HrEmployee.company_id == db.info["company_id"])
    if employee_status:
        q = q.filter(models.HrEmployee.status == employee_status)
    if department_id:
        q = q.filter(models.HrEmployee.department_id == department_id)
    if branch_id:
        q = q.filter(models.HrEmployee.branch_id == branch_id)
    if search:
        s = f"%{search.strip()}%"
        q = q.filter(
            (models.HrEmployee.full_name.ilike(s))
            | (models.HrEmployee.code.ilike(s))
            | (models.HrEmployee.phone.ilike(s))
            | (models.HrEmployee.email.ilike(s))
            | (models.HrEmployee.national_id.ilike(s))
        )
    rows = paginate(q, response, skip, limit, models.HrEmployee.status, models.HrEmployee.full_name)
    return [_employee_out(db, e) for e in rows]


@router.get("/summary")
def hr_summary(db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    company_id = db.info["company_id"]
    rows = db.query(models.HrEmployee.status, models.HrEmployee.id).filter(models.HrEmployee.company_id == company_id).all()
    counts = {"active": 0, "probation": 0, "suspended": 0, "terminated": 0}
    for st, _ in rows:
        if st in counts:
            counts[st] += 1
    expiring = (
        db.query(models.HrDocument)
        .filter(
            models.HrDocument.company_id == company_id,
            models.HrDocument.expiry_date.isnot(None),
            models.HrDocument.expiry_date <= date.today(),
        )
        .count()
    )
    return {"total": len(rows), **counts, "expiring_documents": expiring}


@router.get("/employees/{employee_id}", response_model=schemas.HrEmployeeDetailOut)
def get_employee(employee_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    emp = _employee_or_404(db, employee_id)
    return _detail_out(emp)


@router.post("/employees", response_model=schemas.HrEmployeeOut, status_code=status.HTTP_201_CREATED)
def create_employee(payload: schemas.HrEmployeeCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    company_id = db.info["company_id"]
    full_name = payload.full_name.strip()
    code = (payload.code or "").strip() or unique_code(db, models.HrEmployee, company_id, full_name, "EMP")
    existing = (
        db.query(models.HrEmployee)
        .filter(models.HrEmployee.company_id == company_id, (models.HrEmployee.code == code) | (models.HrEmployee.full_name == full_name))
        .first()
    )
    if existing:
        raise HTTPException(status.HTTP_409_CONFLICT, "اسم الموظف أو الكود مستخدم بالفعل")
    if _national_id_taken(db, company_id, payload.national_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "الرقم القومي/الهوية مسجل لموظف آخر في هذه الشركة")
    _validate_user_link(db, company_id, payload.user_id)
    department_id = _validate_fk(db, company_id, payload.department_id, models.Department, "الإدارة")
    job_title_id = _validate_fk(db, company_id, payload.job_title_id, models.HrJobTitle, "المسمى الوظيفي")
    grade_id = _validate_fk(db, company_id, payload.grade_id, models.HrGrade, "الدرجة")
    branch_id = _validate_fk(db, company_id, payload.branch_id, models.Branch, "الفرع")
    manager_id = _validate_fk(db, company_id, payload.manager_id, models.HrEmployee, "المدير المباشر")
    if payload.basic_salary is not None and job_title_id:
        jt = db.get(models.HrJobTitle, job_title_id)
        if jt is not None and jt.max_salary is not None and payload.basic_salary > jt.max_salary:  # type: ignore[union-attr]
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "الراتب يجاوز أقصى حد للمسمى الوظيفي")
    emp = models.HrEmployee(
        company_id=company_id,
        code=code,
        full_name=full_name,
        national_id=payload.national_id,
        gender=payload.gender,
        birth_date=payload.birth_date,
        nationality=payload.nationality,
        phone=payload.phone,
        email=payload.email,
        address=payload.address,
        department_id=department_id,
        job_title_id=job_title_id,
        grade_id=grade_id,
        branch_id=branch_id,
        manager_id=manager_id,
        user_id=payload.user_id,
        hire_date=payload.hire_date or date.today(),
        basic_salary=payload.basic_salary,
        bank_account=payload.bank_account,
        status=payload.status,
        is_active=payload.status != "terminated",
    )
    db.add(emp)
    db.flush()
    _snapshot_move(
        db,
        emp,
        schemas.HrEmployeeMoveCreate(
            move_type="hire",  # type: ignore[arg-type]
            effective_date=emp.hire_date,  # type: ignore[arg-type]
            to_department_id=department_id,
            to_job_title_id=job_title_id,
            to_salary=payload.basic_salary,
            new_status=payload.status,  # type: ignore[arg-type]
            reason="مباشرة العمل",
        ),
        user,
    )
    audit(db, user, "create", "hr_employee", emp, f"{emp.code} · {emp.full_name}")
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "بيانات الموظف مكررة (كود/رقم قومي) في هذه الشركة") from exc
    db.refresh(emp)
    return _employee_out(db, emp)


@router.patch("/employees/{employee_id}", response_model=schemas.HrEmployeeOut)
def update_employee(employee_id: int, payload: schemas.HrEmployeeUpdate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    emp = _employee_or_404(db, employee_id)
    data = payload.model_dump(exclude_unset=True)
    before = {f: getattr(emp, f) for f in ("department_id", "job_title_id", "basic_salary", "status")}
    if "full_name" in data:
        new_name = (data["full_name"] or "").strip()
        if new_name and new_name != emp.full_name and (
            db.query(models.HrEmployee).filter(models.HrEmployee.company_id == db.info["company_id"], models.HrEmployee.full_name == new_name, models.HrEmployee.id != employee_id).first()
        ):
            raise HTTPException(status.HTTP_409_CONFLICT, "اسم الموظف مستخدم بالفعل")
    if "national_id" in data and _national_id_taken(db, db.info["company_id"], data["national_id"], exclude_id=employee_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "الرقم القومي/الهوية مسجل لموظف آخر في هذه الشركة")
    for field, model, label in (
        ("department_id", models.Department, "الإدارة"),
        ("job_title_id", models.HrJobTitle, "المسمى الوظيفي"),
        ("grade_id", models.HrGrade, "الدرجة"),
        ("branch_id", models.Branch, "الفرع"),
        ("manager_id", models.HrEmployee, "المدير المباشر"),
    ):
        if field in data:
            data[field] = _validate_fk(db, db.info["company_id"], data[field], model, label)
    if "manager_id" in data and data["manager_id"] == employee_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "لا يمكن أن يكون الموظف مديرًا لنفسه")
    if "user_id" in data:
        _validate_user_link(db, db.info["company_id"], data["user_id"], exclude_id=employee_id)
    for key, value in data.items():
        setattr(emp, key, value)
    if emp.status == "terminated":  # type: ignore[union-attr]
        emp.is_active = False  # type: ignore[assignment]
        if emp.terminated_at is None:  # type: ignore[union-attr]
            emp.terminated_at = date.today()  # type: ignore[assignment]
    elif emp.status in ("active", "probation"):  # type: ignore[union-attr]
        emp.is_active = True  # type: ignore[assignment]
    _auto_move(db, emp, before, user)
    audit(db, user, "update", "hr_employee", emp, f"{emp.code} · " + "، ".join(data.keys()))
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "بيانات الموظف مكررة في هذه الشركة") from exc
    db.refresh(emp)
    return _employee_out(db, emp)


@router.delete("/employees/{employee_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_employee(employee_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    emp = _employee_or_404(db, employee_id)
    if db.query(models.HrEmployee).filter(models.HrEmployee.company_id == db.info["company_id"], models.HrEmployee.manager_id == employee_id).count():
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن الحذف: هو مدير مباشر لموظفين آخرين — حدّد لهم مديرًا بديلًا أولاً")
    audit(db, user, "delete", "hr_employee", employee_id, f"{emp.code} · {emp.full_name}")
    db.delete(emp)
    db.commit()


# ------------------------------------------------------------------ contracts

@router.get("/employees/{employee_id}/contracts", response_model=List[schemas.HrContractOut])
def list_contracts(employee_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    emp = _employee_or_404(db, employee_id)
    result = []
    for contract in emp.contracts:
        out = schemas.HrContractOut.model_validate(contract)
        apply_field_masks("HrContract", out)
        result.append(out)
    return result


@router.post("/employees/{employee_id}/contracts", response_model=schemas.HrContractOut, status_code=status.HTTP_201_CREATED)
def create_contract(employee_id: int, payload: schemas.HrContractCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    emp = _employee_or_404(db, employee_id)
    if payload.kind != "unlimited" and payload.end_date is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "عقد محدد المدة/الإضافي يتطلب تاريخ نهاية")
    company_id = db.info["company_id"]
    code_base = (payload.code if hasattr(payload, "code") else None) or unique_code(db, models.HrContract, company_id, f"{emp.code}-CTR", "CTR")

    # إتراح العقود السابقة النشطة إن كانت العقد الجديد نشطًا
    if payload.status == "active":
        db.query(models.HrContract).filter(
            models.HrContract.company_id == company_id,
            models.HrContract.employee_id == emp.id,
            models.HrContract.status == "active",
        ).update({"status": "terminated"}, synchronize_session=False)

    contract = models.HrContract(
        company_id=company_id,
        employee_id=emp.id,
        code=code_base,
        kind=payload.kind,
        start_date=payload.start_date or date.today(),
        end_date=payload.end_date,
        basic_salary=payload.basic_salary,
        status=payload.status,
        notes=payload.notes,
        created_by=user.id,
    )
    db.add(contract)
    audit(db, user, "create", "hr_contract", contract, f"{emp.code} · {contract.code} · {contract.kind}")
    db.commit()
    db.refresh(contract)
    out = schemas.HrContractOut.model_validate(contract)
    apply_field_masks("HrContract", out)
    return out


@router.patch("/contracts/{contract_id}", response_model=schemas.HrContractOut)
def update_contract(contract_id: int, payload: schemas.HrContractUpdate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    contract = (
        db.query(models.HrContract)
        .filter(models.HrContract.company_id == db.info["company_id"], models.HrContract.id == contract_id)
        .one_or_none()
    )
    if contract is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "العقد غير موجود")
    data = payload.model_dump(exclude_unset=True)
    start = data.get("start_date") or contract.start_date
    end = data.get("end_date") or contract.end_date
    kind = data.get("kind") or contract.kind
    if kind != "unlimited" and end is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "عقد محدد المدة يتطلب تاريخ نهاية")
    if end is not None and start and end < start:  # type: ignore[operator]
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "تاريخ النهاية يجب أن يكون بعد تاريخ البداية")
    for key, value in data.items():
        setattr(contract, key, value)
    audit(db, user, "update", "hr_contract", contract, f"{contract.code} · " + "، ".join(data.keys()))
    db.commit()
    db.refresh(contract)
    out = schemas.HrContractOut.model_validate(contract)
    apply_field_masks("HrContract", out)
    return out


@router.delete("/contracts/{contract_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_contract(contract_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    contract = (
        db.query(models.HrContract)
        .filter(models.HrContract.company_id == db.info["company_id"], models.HrContract.id == contract_id)
        .one_or_none()
    )
    if contract is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "العقد غير موجود")
    audit(db, user, "delete", "hr_contract", contract_id, contract.code)
    db.delete(contract)
    db.commit()


# ------------------------------------------------------------------ documents

@router.get("/employees/{employee_id}/documents", response_model=List[schemas.HrDocumentOut])
def list_documents(employee_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    emp = _employee_or_404(db, employee_id)
    return [_document_out(d) for d in emp.documents]


@router.post("/employees/{employee_id}/documents", response_model=schemas.HrDocumentOut, status_code=status.HTTP_201_CREATED)
async def upload_document(
    employee_id: int,
    title: str = Form(...),
    doc_type: str = Form("other"),
    issue_date: Optional[date] = Form(None),
    expiry_date: Optional[date] = Form(None),
    notes: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    emp = _employee_or_404(db, employee_id)
    if doc_type not in schemas._DOC_TYPES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "نوع المستند غير مدعوم")
    file_name = None
    file_blob = None
    file_mime = None
    if file is not None and await file.read(1):
        await file.seek(0)
        data = await file.read()
        if len(data) > _MAX_FILE_BYTES:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "حجم المستند يتجاوز 10 ميجابايت")
        mime = file.content_type or "application/octet-stream"
        if mime not in _ALLOWED_DOC_MIMES:
            raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "نوع الملف غير مدعوم (PDF أو صورة أو مستند مكتبي)")
        file_name = file.filename
        file_blob = data
        file_mime = mime
    doc = models.HrDocument(
        company_id=db.info["company_id"],
        employee_id=emp.id,
        doc_type=doc_type,
        title=title.strip(),
        issue_date=issue_date,
        expiry_date=expiry_date,
        file_name=file_name,
        file_blob=file_blob,
        file_mime=file_mime,
        notes=notes,
        created_by=user.id,
    )
    db.add(doc)
    audit(db, user, "create", "hr_document", doc, f"{emp.code} · {doc.title}")
    db.commit()
    db.refresh(doc)
    return _document_out(doc)


@router.get("/documents/{doc_id}/file")
def download_document(doc_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    doc = (
        db.query(models.HrDocument)
        .filter(models.HrDocument.company_id == db.info["company_id"], models.HrDocument.id == doc_id)
        .one_or_none()
    )
    if doc is None or doc.file_blob is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "ملف المستند غير موجود")
    media = doc.file_mime or "application/octet-stream"  # type: ignore[union-attr]
    return Response(content=doc.file_blob, media_type=media, headers={"Content-Disposition": f'attachment; filename="{doc.file_name or "document"}"'})


@router.delete("/documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(doc_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    doc = (
        db.query(models.HrDocument)
        .filter(models.HrDocument.company_id == db.info["company_id"], models.HrDocument.id == doc_id)
        .one_or_none()
    )
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "المستند غير موجود")
    audit(db, user, "delete", "hr_document", doc_id, doc.title)
    db.delete(doc)
    db.commit()


# ------------------------------------------------------------------ moves (السجل الوظيفي)

@router.get("/employees/{employee_id}/moves", response_model=List[schemas.HrEmployeeMoveOut])
def list_moves(employee_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    emp = _employee_or_404(db, employee_id)
    return list(emp.moves)


@router.post("/employees/{employee_id}/moves", response_model=schemas.HrEmployeeMoveOut, status_code=status.HTTP_201_CREATED)
def create_move(employee_id: int, payload: schemas.HrEmployeeMoveCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    emp = _employee_or_404(db, employee_id)
    move = _snapshot_move(db, emp, payload, user)
    audit(db, user, "update", "hr_employee", emp, f"{emp.code} · تطبيق {payload.move_type}")
    db.commit()
    db.refresh(move)
    db.refresh(emp)
    return move
