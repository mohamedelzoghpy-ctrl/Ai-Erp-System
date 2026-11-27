"""HR — المسميات الوظيفية والدرجات (مقسّم من hr.py الأحادي — تدقيق 2026-11-18)."""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from ... import models, schemas
from ...audit import audit
from ...database import get_db
from ...deps import get_current_user, require_manager

router = APIRouter(prefix="/hr", tags=["hr"])


# ------------------------------------------------------------------ job titles

@router.get("/job-titles", response_model=List[schemas.HrJobTitleOut])
def list_job_titles(
    active_only: bool = False,
    search: Optional[str] = None,
    response: Response = None,  # type: ignore[assignment]
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    q = db.query(models.HrJobTitle).filter(models.HrJobTitle.company_id == db.info["company_id"])
    if active_only:
        q = q.filter(models.HrJobTitle.is_active.is_(True))
    if search:
        s = f"%{search.strip()}%"
        q = q.filter(models.HrJobTitle.name.ilike(s))
    rows = q.order_by(models.HrJobTitle.name, models.HrJobTitle.id).all()
    response.headers["X-Total-Count"] = str(len(rows))
    return rows


@router.post("/job-titles", response_model=schemas.HrJobTitleOut, status_code=status.HTTP_201_CREATED)
def create_job_title(payload: schemas.HrJobTitleCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    company_id = db.info["company_id"]
    name = payload.name.strip()
    if db.query(models.HrJobTitle).filter(models.HrJobTitle.company_id == company_id, models.HrJobTitle.name == name).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "المسمى الوظيفي مستخدم بالفعل")
    if payload.min_salary is not None and payload.max_salary is not None and payload.max_salary < payload.min_salary:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "أقصى راتب يجب أن يكون أكبر من الحد الأدنى")
    row = models.HrJobTitle(
        company_id=company_id,
        name=name,
        description=payload.description,
        min_salary=payload.min_salary,
        max_salary=payload.max_salary,
        is_active=payload.is_active,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    audit(db, user, "create", "hr_job_title", row, row.name)
    return row


@router.patch("/job-titles/{job_title_id}", response_model=schemas.HrJobTitleOut)
def update_job_title(job_title_id: int, payload: schemas.HrJobTitleCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = (
        db.query(models.HrJobTitle)
        .filter(models.HrJobTitle.company_id == db.info["company_id"], models.HrJobTitle.id == job_title_id)
        .one_or_none()
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "المسمى الوظيفي غير موجود")
    data = payload.model_dump(exclude_unset=True)
    name = (data.get("name") or row.name).strip()
    dup = (
        db.query(models.HrJobTitle)
        .filter(models.HrJobTitle.company_id == db.info["company_id"], models.HrJobTitle.id != job_title_id, models.HrJobTitle.name == name)
        .first()
    )
    if dup:
        raise HTTPException(status.HTTP_409_CONFLICT, "المسمى الوظيفي مستخدم بالفعل")
    row.name = name
    row.description = data.get("description")
    row.min_salary = data.get("min_salary")
    row.max_salary = data.get("max_salary")
    row.is_active = data.get("is_active", row.is_active)
    audit(db, user, "update", "hr_job_title", row, row.name)
    db.commit()
    db.refresh(row)
    return row


@router.delete("/job-titles/{job_title_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_job_title(job_title_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = (
        db.query(models.HrJobTitle)
        .filter(models.HrJobTitle.company_id == db.info["company_id"], models.HrJobTitle.id == job_title_id)
        .one_or_none()
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "المسمى الوظيفي غير موجود")
    used = (db.query(models.HrEmployee).filter(models.HrEmployee.job_title_id == row.id).count()) + (
        db.query(models.HrEmployeeMove).filter(models.HrEmployeeMove.to_job_title_id == row.id).count()
    )
    if used:
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن الحذف: المسمى مرتبط بموظفين — أوقف تفعيله بدلًا من ذلك")
    audit(db, user, "delete", "hr_job_title", row.id, row.name)
    db.delete(row)
    db.commit()


# ------------------------------------------------------------------ grades

@router.get("/grades", response_model=List[schemas.HrGradeOut])
def list_grades(
    active_only: bool = False,
    response: Response = None,  # type: ignore[assignment]
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    q = db.query(models.HrGrade).filter(models.HrGrade.company_id == db.info["company_id"])
    if active_only:
        q = q.filter(models.HrGrade.is_active.is_(True))
    rows = q.order_by(models.HrGrade.name, models.HrGrade.id).all()
    response.headers["X-Total-Count"] = str(len(rows))
    return rows


@router.post("/grades", response_model=schemas.HrGradeOut, status_code=status.HTTP_201_CREATED)
def create_grade(payload: schemas.HrGradeCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    company_id = db.info["company_id"]
    name = payload.name.strip()
    if db.query(models.HrGrade).filter(models.HrGrade.company_id == company_id, models.HrGrade.name == name).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "الدرجة مستخدمة بالفعل")
    if payload.min_salary is not None and payload.max_salary is not None and payload.max_salary < payload.min_salary:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "أقصى راتب يجب أن يكون أكبر من الحد الأدنى")
    row = models.HrGrade(company_id=company_id, name=name, min_salary=payload.min_salary, max_salary=payload.max_salary, is_active=payload.is_active)
    db.add(row)
    db.commit()
    db.refresh(row)
    audit(db, user, "create", "hr_grade", row, row.name)
    return row


@router.patch("/grades/{grade_id}", response_model=schemas.HrGradeOut)
def update_grade(grade_id: int, payload: schemas.HrGradeCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = db.query(models.HrGrade).filter(models.HrGrade.company_id == db.info["company_id"], models.HrGrade.id == grade_id).one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الدرجة غير موجودة")
    data = payload.model_dump(exclude_unset=True)
    name = (data.get("name") or row.name).strip()
    dup = (
        db.query(models.HrGrade)
        .filter(models.HrGrade.company_id == db.info["company_id"], models.HrGrade.id != grade_id, models.HrGrade.name == name)
        .first()
    )
    if dup:
        raise HTTPException(status.HTTP_409_CONFLICT, "الدرجة مستخدمة بالفعل")
    row.name = name
    row.min_salary = data.get("min_salary")
    row.max_salary = data.get("max_salary")
    row.is_active = data.get("is_active", row.is_active)
    audit(db, user, "update", "hr_grade", row, row.name)
    db.commit()
    db.refresh(row)
    return row


@router.delete("/grades/{grade_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_grade(grade_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = db.query(models.HrGrade).filter(models.HrGrade.company_id == db.info["company_id"], models.HrGrade.id == grade_id).one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الدرجة غير موجودة")
    if db.query(models.HrEmployee).filter(models.HrEmployee.grade_id == row.id).count():
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن الحذف: الدرجة مرتبطة بموظفين — أوقف تفعيلها بدلًا من ذلك")
    audit(db, user, "delete", "hr_grade", row.id, row.name)
    db.delete(row)
    db.commit()
