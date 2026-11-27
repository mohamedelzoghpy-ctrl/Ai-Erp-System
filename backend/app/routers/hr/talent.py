"""HR — التوظيف ATS (S6) + الأداء + التدريب + لوحة التحليلية (مقسّم من hr.py الأحادي — تدقيق 2026-11-18)."""

from datetime import date
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from ... import models, schemas
from ...audit import audit
from ...codegen import unique_code
from ...database import get_db
from ...deps import get_current_user, require_manager
from ...pagination import paginate
from .common import (
    _STAGE_ORDER,
    _applicant_or_404,
    _employee_or_404,
    _posting_or_404,
    _validate_fk,
)

router = APIRouter(prefix="/hr", tags=["hr"])


# ------------------------------------------------------------------ ATS: الإعلانات والمتقدمون

@router.post("/job-postings", response_model=schemas.HrJobPostingOut, status_code=status.HTTP_201_CREATED)
def create_job_posting(payload: schemas.HrJobPostingCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    company_id = db.info["company_id"]
    row = models.HrJobPosting(
        company_id=company_id,
        code=unique_code(db, models.HrJobPosting, company_id, payload.title, "JOB"),
        title=payload.title.strip(),
        department_id=_validate_fk(db, company_id, payload.department_id, models.Department, "الإدارة"),
        branch_id=_validate_fk(db, company_id, payload.branch_id, models.Branch, "الفرع"),
        openings=payload.openings,
        employment_type=payload.employment_type,
        description=payload.description,
        created_by=user.id,
    )
    db.add(row)
    audit(db, user, "create", "hr_job_posting", row, f"إعلان توظيف {row.title} · {row.openings} منصب")
    db.commit()
    db.refresh(row)
    return row


@router.get("/job-postings", response_model=List[schemas.HrJobPostingOut])
def list_job_postings(
    response: Response,
    posting_status: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    q = db.query(models.HrJobPosting).filter(models.HrJobPosting.company_id == db.info["company_id"])
    if posting_status:
        q = q.filter(models.HrJobPosting.status == posting_status)
    return paginate(q, response, skip, limit, models.HrJobPosting.id.desc())


@router.patch("/job-postings/{posting_id}", response_model=schemas.HrJobPostingOut)
def update_job_posting(posting_id: int, payload: schemas.HrJobPostingUpdate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = _posting_or_404(db, posting_id)
    data = payload.model_dump(exclude_unset=True)
    if "department_id" in data:
        data["department_id"] = _validate_fk(db, db.info["company_id"], data["department_id"], models.Department, "الإدارة")
    if "branch_id" in data:
        data["branch_id"] = _validate_fk(db, db.info["company_id"], data["branch_id"], models.Branch, "الفرع")
    if "status" in data and data["status"] != row.status:
        if row.status == "filled" and data["status"] != "closed":
            raise HTTPException(status.HTTP_409_CONFLICT, "إعلان اكتمل (filled) — يمكن إغلاقه فقط")
        if data["status"] in ("closed", "filled") and row.closed_at is None:
            row.closed_at = func.now()
        elif data["status"] in ("open", "on_hold"):
            row.closed_at = None
    for field, value in data.items():
        setattr(row, field, value)
    audit(db, user, "update", "hr_job_posting", row, f"تعديل إعلان {row.code} · الحالة {row.status} · المناصب {row.openings}")
    db.commit()
    db.refresh(row)
    return row


@router.post("/job-postings/{posting_id}/applicants", response_model=schemas.HrApplicantOut, status_code=status.HTTP_201_CREATED)
def create_applicant(posting_id: int, payload: schemas.HrApplicantCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    posting = _posting_or_404(db, posting_id)
    if posting.status not in ("open", "on_hold"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"الإعلان «{posting.status}» — لا يقبل متقدمين جدداً")
    dup = (
        db.query(models.HrJobApplicant)
        .filter(
            models.HrJobApplicant.company_id == db.info["company_id"],
            models.HrJobApplicant.posting_id == posting_id,
            func.lower(models.HrJobApplicant.email) == payload.email.strip().lower(),
        )
        .first()
    )
    if dup:
        raise HTTPException(status.HTTP_409_CONFLICT, "نفس البريد الإلكتروني متقدم لهذه الوظيفة بالفعل")
    row = models.HrJobApplicant(
        company_id=db.info["company_id"],
        posting_id=posting_id,
        full_name=payload.full_name.strip(),
        email=payload.email.strip(),
        phone=payload.phone,
        source=payload.source,
        resume_text=payload.resume_text,
        rating=payload.rating,
        created_by=user.id,
    )
    db.add(row)
    audit(db, user, "create", "hr_job_applicant", row, f"متقدم {row.full_name} على {posting.code}")
    db.commit()
    db.refresh(row)
    return row


@router.get("/applicants", response_model=List[schemas.HrApplicantOut])
def list_applicants(
    response: Response,
    posting_id: Optional[int] = None,
    stage: Optional[schemas.ApplicantStage] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    q = db.query(models.HrJobApplicant).filter(models.HrJobApplicant.company_id == db.info["company_id"])
    if posting_id:
        q = q.filter(models.HrJobApplicant.posting_id == posting_id)
    if stage:
        q = q.filter(models.HrJobApplicant.stage == stage)
    return paginate(q, response, skip, limit, models.HrJobApplicant.id.desc())


@router.patch("/applicants/{applicant_id}", response_model=schemas.HrApplicantOut)
def update_applicant(applicant_id: int, payload: schemas.HrApplicantUpdate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = _applicant_or_404(db, applicant_id)
    data = payload.model_dump(exclude_unset=True)
    if "email" in data:
        dup = (
            db.query(models.HrJobApplicant)
            .filter(
                models.HrJobApplicant.company_id == db.info["company_id"],
                models.HrJobApplicant.posting_id == row.posting_id,
                func.lower(models.HrJobApplicant.email) == str(data["email"]).strip().lower(),
                models.HrJobApplicant.id != applicant_id,
            )
            .first()
        )
        if dup:
            raise HTTPException(status.HTTP_409_CONFLICT, "نفس البريد متقدم لهذه الوظيفة بالفعل")
    for field, value in data.items():
        setattr(row, field, value)
    audit(db, user, "update", "hr_job_applicant", row, f"تعديل بيانات متقدم {row.full_name}")
    db.commit()
    db.refresh(row)
    return row


@router.post("/applicants/{applicant_id}/advance", response_model=schemas.HrApplicantOut)
def advance_applicant(applicant_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    """ترقية مرحلية: applied → screening → interview → offer (hired حصراً عبر hire، rejected عبر reject)."""
    row = _applicant_or_404(db, applicant_id)
    if row.stage == "rejected":
        raise HTTPException(status.HTTP_409_CONFLICT, "المتقدم مرفوض — لا يمكن دُركه مجدداً")
    if row.stage not in _STAGE_ORDER:
        raise HTTPException(status.HTTP_409_CONFLICT, f"المرحلة «{row.stage}» نهائية")
    posting = _posting_or_404(db, row.posting_id)  # type: ignore[arg-type]
    if posting.status not in ("open", "on_hold"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"الإعلان «{posting.status}» — لا تُدار مراحله")
    target = _STAGE_ORDER[_STAGE_ORDER.index(row.stage) + 1]  # type: ignore[arg-type]
    row.stage = target  # type: ignore[assignment]
    audit(db, user, "update", "hr_job_applicant", row, f"تدرّج {row.full_name} إلى المرحلة «{target}»")
    db.commit()
    db.refresh(row)
    return row


@router.post("/applicants/{applicant_id}/reject", response_model=schemas.HrApplicantOut)
def reject_applicant(applicant_id: int, payload: schemas.HrCorrectionDecision, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = _applicant_or_404(db, applicant_id)
    if row.stage in ("hired", "rejected"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"المرحلة «{row.stage}» نهائية")
    row.stage = "rejected"  # type: ignore[assignment]
    row.note = payload.decision_note  # type: ignore[assignment]
    row.decided_at = func.now()
    audit(db, user, "reject", "hr_job_applicant", row, f"رفض متقدم {row.full_name}")
    db.commit()
    db.refresh(row)
    return row


@router.post("/applicants/{applicant_id}/hire", response_model=schemas.HrApplicantOut)
def hire_applicant(applicant_id: int, payload: schemas.HrApplicantHire, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    """تحويل المتقدم (المرحلة offer) إلى ملف موظف كامل + إغلاق معلق الإعلان."""
    row = _applicant_or_404(db, applicant_id)
    if row.stage == "hired":
        raise HTTPException(status.HTTP_409_CONFLICT, "المتقدم تم تعيينه بالفعل")
    if row.stage != "offer":
        raise HTTPException(status.HTTP_409_CONFLICT, "التعيين متاح للمتقدم في مرحلة عرض العمل (offer) فقط")
    posting = _posting_or_404(db, row.posting_id)  # type: ignore[arg-type]
    if posting.status not in ("open", "on_hold"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"الإعلان «{posting.status}» — لا يقبل تعيينات")
    if posting.hired_count >= posting.openings:
        raise HTTPException(status.HTTP_409_CONFLICT, "اكتملت مناصب الإعلان — غيّر عدد المناصب أو أغلق الإعلان")

    existing_name = (
        db.query(models.HrEmployee)
        .filter(models.HrEmployee.company_id == db.info["company_id"], models.HrEmployee.full_name == row.full_name)
        .first()
    )
    if existing_name:
        raise HTTPException(status.HTTP_409_CONFLICT, "يوجد موظف بنفس الاسم بالفعل")
    emp = models.HrEmployee(
        company_id=db.info["company_id"],
        code=unique_code(db, models.HrEmployee, db.info["company_id"], row.full_name, "EMP"),
        full_name=row.full_name,
        email=row.email,
        phone=row.phone,
        department_id=posting.department_id,
        branch_id=posting.branch_id,
        hire_date=payload.hire_date or date.today(),
        basic_salary=payload.basic_salary,
        status="probation",
        notes=f"تعيين من التوظيف {posting.code} · المصدر: {row.source or 'غير محدد'}",
    )
    db.add(emp)
    db.flush()
    row.stage = "hired"  # type: ignore[assignment]
    row.hired_employee_id = emp.id  # type: ignore[assignment]
    row.decided_at = func.now()
    posting.hired_count = posting.hired_count + 1  # type: ignore[assignment]
    if posting.hired_count >= posting.openings:  # type: ignore[operator]
        posting.status = "filled"  # type: ignore[assignment]
        posting.closed_at = func.now()
    audit(db, user, "hire", "hr_job_applicant", row, f"تعيين {row.full_name} — employee #{emp.id}")
    db.commit()
    db.refresh(row)
    return row


# ------------------------------------------------------------------ الأداء: دورات تقييم + تقييمات

def _cycle_or_404(db: Session, cycle_id: int) -> models.HrReviewCycle:
    row = (
        db.query(models.HrReviewCycle)
        .filter(models.HrReviewCycle.company_id == db.info["company_id"], models.HrReviewCycle.id == cycle_id)
        .one_or_none()
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "دورة التقييم غير موجودة")
    return row


@router.post("/review-cycles", response_model=schemas.HrReviewCycleOut, status_code=status.HTTP_201_CREATED)
def create_review_cycle(payload: schemas.HrReviewCycleCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    if payload.period_end < payload.period_start:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "نهاية الفترة يجب أن تكون بعد بدايتها")
    row = models.HrReviewCycle(
        company_id=db.info["company_id"],
        name=payload.name.strip(),
        period_start=payload.period_start,
        period_end=payload.period_end,
        created_by=user.id,
    )
    db.add(row)
    audit(db, user, "create", "hr_review_cycle", row, f"دورة تقييم {row.name}")
    db.commit()
    db.refresh(row)
    return row


@router.get("/review-cycles", response_model=List[schemas.HrReviewCycleOut])
def list_review_cycles(db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    return (
        db.query(models.HrReviewCycle)
        .filter(models.HrReviewCycle.company_id == db.info["company_id"])
        .order_by(models.HrReviewCycle.id.desc())
        .all()
    )


@router.post("/review-cycles/{cycle_id}/close", response_model=schemas.HrReviewCycleOut)
def close_review_cycle(cycle_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = _cycle_or_404(db, cycle_id)
    if row.status == "closed":
        raise HTTPException(status.HTTP_409_CONFLICT, "الدورة مغلقة بالفعل")
    row.status = "closed"  # type: ignore[assignment]
    row.closed_at = func.now()
    audit(db, user, "close", "hr_review_cycle", row, f"إغلاق دورة تقييم {row.name}")
    db.commit()
    db.refresh(row)
    return row


@router.post("/review-cycles/{cycle_id}/reviews", response_model=schemas.HrReviewOut, status_code=status.HTTP_201_CREATED)
def create_performance_review(cycle_id: int, payload: schemas.HrReviewCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    cycle = _cycle_or_404(db, cycle_id)
    if cycle.status == "closed":
        raise HTTPException(status.HTTP_409_CONFLICT, "دورة التقييم مغلقة — لا تقييمات جديدة")
    emp = _employee_or_404(db, payload.employee_id)
    if emp.id and emp.status == "terminated":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "لا تقييم لموظف منتهي الخدمة")
    dup = (
        db.query(models.HrPerformanceReview)
        .filter(
            models.HrPerformanceReview.company_id == db.info["company_id"],
            models.HrPerformanceReview.cycle_id == cycle_id,
            models.HrPerformanceReview.employee_id == payload.employee_id,
        )
        .first()
    )
    if dup:
        raise HTTPException(status.HTTP_409_CONFLICT, "الموظف مقيَّم بالفعل في هذه الدورة — عدّل التقييم القائم")
    row = models.HrPerformanceReview(
        company_id=db.info["company_id"],
        cycle_id=cycle_id,
        employee_id=payload.employee_id,
        quality=payload.quality,
        commitment=payload.commitment,
        teamwork=payload.teamwork,
        initiative=payload.initiative,
        comment=payload.comment,
        reviewed_by=user.id,
    )
    db.add(row)
    audit(db, user, "create", "hr_performance_review", row, f"تقييم {emp.code} في دورة {cycle.name} · الدرجة {row.score}")
    db.commit()
    db.refresh(row)
    return row


@router.get("/review-cycles/{cycle_id}/reviews", response_model=List[schemas.HrReviewOut])
def list_cycle_reviews(cycle_id: int, db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    _cycle_or_404(db, cycle_id)
    return (
        db.query(models.HrPerformanceReview)
        .filter(models.HrPerformanceReview.company_id == db.info["company_id"], models.HrPerformanceReview.cycle_id == cycle_id)
        .order_by(models.HrPerformanceReview.id.desc())
        .all()
    )


@router.patch("/performance-reviews/{review_id}", response_model=schemas.HrReviewOut)
def update_performance_review(review_id: int, payload: schemas.HrReviewUpdate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = (
        db.query(models.HrPerformanceReview)
        .filter(models.HrPerformanceReview.company_id == db.info["company_id"], models.HrPerformanceReview.id == review_id)
        .one_or_none()
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "التقييم غير موجود")
    cycle = _cycle_or_404(db, int(row.cycle_id))  # type: ignore[arg-type]
    if cycle.status == "closed":
        raise HTTPException(status.HTTP_409_CONFLICT, "دورة التقييم مغلقة — لا تعديل")
    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        setattr(row, field, value)
    audit(db, user, "update", "hr_performance_review", row, f"تعديل تقييم · الدرجة الآن {row.score}")
    db.commit()
    db.refresh(row)
    return row


@router.get("/performance-reviews", response_model=List[schemas.HrReviewOut])
def list_performance_reviews(
    response: Response,
    employee_id: Optional[int] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    q = db.query(models.HrPerformanceReview).filter(models.HrPerformanceReview.company_id == db.info["company_id"])
    if employee_id:
        q = q.filter(models.HrPerformanceReview.employee_id == employee_id)
    return paginate(q, response, skip, limit, models.HrPerformanceReview.id.desc())


# ------------------------------------------------------------------ التدريب: دورات + تسجيل موظفين + إنجاز

def _training_or_404(db: Session, training_id: int) -> models.HrTraining:
    row = (
        db.query(models.HrTraining)
        .filter(models.HrTraining.company_id == db.info["company_id"], models.HrTraining.id == training_id)
        .one_or_none()
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الدورة التدريبية غير موجودة")
    return row


def _enrollment_or_404(db: Session, enrollment_id: int) -> models.HrTrainingEnrollment:
    row = (
        db.query(models.HrTrainingEnrollment)
        .filter(models.HrTrainingEnrollment.company_id == db.info["company_id"], models.HrTrainingEnrollment.id == enrollment_id)
        .one_or_none()
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "التسجيل غير موجود")
    return row


@router.post("/trainings", response_model=schemas.HrTrainingOut, status_code=status.HTTP_201_CREATED)
def create_training(payload: schemas.HrTrainingCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    if payload.to_date < payload.from_date:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "نهاية الدورة يجب أن تكون بعد بدايتها")
    row = models.HrTraining(
        company_id=db.info["company_id"],
        code=unique_code(db, models.HrTraining, db.info["company_id"], payload.title, "TRN"),
        title=payload.title.strip(),
        provider=payload.provider,
        location=payload.location,
        from_date=payload.from_date,
        to_date=payload.to_date,
        cost=payload.cost,
        notes=payload.notes,
        created_by=user.id,
    )
    db.add(row)
    audit(db, user, "create", "hr_training", row, f"دورة تدريب {row.title}")
    db.commit()
    db.refresh(row)
    return row


@router.get("/trainings", response_model=List[schemas.HrTrainingOut])
def list_trainings(response: Response, skip: int = 0, limit: int = 100, db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    q = db.query(models.HrTraining).filter(models.HrTraining.company_id == db.info["company_id"])
    rows = paginate(q, response, skip, limit, models.HrTraining.id.desc())
    counts = dict(
        db.query(models.HrTrainingEnrollment.training_id, func.count(models.HrTrainingEnrollment.id))
        .filter(models.HrTrainingEnrollment.company_id == db.info["company_id"], models.HrTrainingEnrollment.training_id.in_([t.id for t in rows] or [0]))
        .group_by(models.HrTrainingEnrollment.training_id)
        .all()
    )
    return [schemas.HrTrainingOut.model_validate(t, update={"enrollments_count": counts.get(t.id, 0)}) for t in rows]


@router.patch("/trainings/{training_id}", response_model=schemas.HrTrainingOut)
def update_training(training_id: int, payload: schemas.HrTrainingUpdate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = _training_or_404(db, training_id)
    data = payload.model_dump(exclude_unset=True)
    from_date = data.get("from_date", row.from_date)
    to_date = data.get("to_date", row.to_date)
    if from_date and to_date and to_date < from_date:  # type: ignore[operator]
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "نهاية الدورة يجب أن تكون بعد بدايتها")
    for field, value in data.items():
        setattr(row, field, value)
    audit(db, user, "update", "hr_training", row, f"تعديل دورة تدريب {row.code}")
    db.commit()
    db.refresh(row)
    return row


@router.post("/trainings/{training_id}/enrollments", response_model=schemas.HrEnrollmentOut, status_code=status.HTTP_201_CREATED)
def create_enrollment(training_id: int, payload: schemas.HrEnrollmentCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    training = _training_or_404(db, training_id)
    emp = _employee_or_404(db, payload.employee_id)
    if emp.status == "terminated":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "لا تسجيل لموظف منتهي الخدمة")
    dup = (
        db.query(models.HrTrainingEnrollment)
        .filter(
            models.HrTrainingEnrollment.company_id == db.info["company_id"],
            models.HrTrainingEnrollment.training_id == training_id,
            models.HrTrainingEnrollment.employee_id == payload.employee_id,
        )
        .first()
    )
    if dup:
        raise HTTPException(status.HTTP_409_CONFLICT, "الموظف مسجَّل في هذه الدورة بالفعل")
    row = models.HrTrainingEnrollment(
        company_id=db.info["company_id"],
        training_id=training_id,
        employee_id=payload.employee_id,
        created_by=user.id,
    )
    db.add(row)
    audit(db, user, "create", "hr_training_enrollment", row, f"تسجيل {emp.code} في {training.code}")
    db.commit()
    db.refresh(row)
    return row


@router.get("/trainings/{training_id}/enrollments", response_model=List[schemas.HrEnrollmentOut])
def list_enrollments(training_id: int, db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    _training_or_404(db, training_id)
    return (
        db.query(models.HrTrainingEnrollment)
        .filter(models.HrTrainingEnrollment.company_id == db.info["company_id"], models.HrTrainingEnrollment.training_id == training_id)
        .order_by(models.HrTrainingEnrollment.id.desc())
        .all()
    )


@router.post("/enrollments/{enrollment_id}/complete", response_model=schemas.HrEnrollmentOut)
def complete_enrollment(enrollment_id: int, payload: schemas.HrEnrollmentDecision, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = _enrollment_or_404(db, enrollment_id)
    if row.status != "enrolled":
        raise HTTPException(status.HTTP_409_CONFLICT, f"التسجيل في حالة «{row.status}» — القرارات متاحة للمسجَّلين فقط")
    row.status = "completed"  # type: ignore[assignment]
    row.completed_at = func.now()
    row.certificate_note = payload.certificate_note  # type: ignore[assignment]
    audit(db, user, "complete", "hr_training_enrollment", row, f"إتمام تدريب · {row.employee_code} · {row.training_title}")
    db.commit()
    db.refresh(row)
    return row


@router.post("/enrollments/{enrollment_id}/no-show", response_model=schemas.HrEnrollmentOut)
def no_show_enrollment(enrollment_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = _enrollment_or_404(db, enrollment_id)
    if row.status != "enrolled":
        raise HTTPException(status.HTTP_409_CONFLICT, f"التسجيل في حالة «{row.status}»")
    row.status = "no_show"  # type: ignore[assignment]
    audit(db, user, "update", "hr_training_enrollment", row, f"غياب عن التدريب · {row.employee_code}")
    db.commit()
    db.refresh(row)
    return row


@router.get("/enrollments", response_model=List[schemas.HrEnrollmentOut])
def list_enrollments_all(
    response: Response,
    employee_id: Optional[int] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    q = db.query(models.HrTrainingEnrollment).filter(models.HrTrainingEnrollment.company_id == db.info["company_id"])
    if employee_id:
        q = q.filter(models.HrTrainingEnrollment.employee_id == employee_id)
    return paginate(q, response, skip, limit, models.HrTrainingEnrollment.id.desc())


# ------------------------------------------------------------------ لوحة HR التحليلية

@router.get("/analytics", response_model=schemas.HrAnalytics)
def hr_analytics(db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    """نظرة مجمعة: حضور الشهر، الإجازات، الدوران، الرواتب، التوظيف، الأداء/التدريب."""
    company_id = db.info["company_id"]
    today = date.today()
    month_start = today.replace(day=1)

    att_rows = (
        db.query(models.HrAttendance.status, func.count(models.HrAttendance.id))
        .filter(models.HrAttendance.company_id == company_id, models.HrAttendance.work_date >= month_start)
        .group_by(models.HrAttendance.status)
        .all()
    )
    att_counts = {s: int(c) for s, c in att_rows}
    att_total = sum(att_counts.values())
    att_present = att_counts.get("present", 0) + att_counts.get("late", 0)
    late_rows = (
        db.query(func.count(models.HrAttendance.id))
        .filter(models.HrAttendance.company_id == company_id, models.HrAttendance.work_date >= month_start, models.HrAttendance.late_minutes > 0)
        .scalar()
    )

    year_start = date(today.year, 1, 1)
    leave_pending = (
        db.query(func.count(models.HrLeaveRequest.id))
        .filter(models.HrLeaveRequest.company_id == company_id, models.HrLeaveRequest.status == "pending")
        .scalar()
    )
    leave_taken = (
        db.query(func.coalesce(func.sum(models.HrLeaveRequest.days), 0))
        .filter(models.HrLeaveRequest.company_id == company_id, models.HrLeaveRequest.status == "approved", models.HrLeaveRequest.from_date >= year_start)
        .scalar()
    )

    headcount = (
        db.query(func.count(models.HrEmployee.id))
        .filter(models.HrEmployee.company_id == company_id, models.HrEmployee.status.in_(("active", "probation")))
        .scalar()
    )
    terminated_12m = (
        db.query(func.count(models.HrEmployee.id))
        .filter(models.HrEmployee.company_id == company_id, models.HrEmployee.status == "terminated")
        .scalar()
    )

    last_run = (
        db.query(models.HrPayrollRun)
        .filter(models.HrPayrollRun.company_id == company_id, models.HrPayrollRun.status == "posted")
        .order_by(models.HrPayrollRun.year.desc(), models.HrPayrollRun.month.desc(), models.HrPayrollRun.id.desc())
        .first()
    )
    payroll_total = Decimal("0")
    payroll_slips = 0
    if last_run:
        payroll_total = (
            db.query(func.coalesce(func.sum(models.HrPayslip.net_pay), 0))
            .filter(models.HrPayslip.company_id == company_id, models.HrPayslip.run_id == last_run.id)
            .scalar()
        )
        payroll_slips = (
            db.query(func.count(models.HrPayslip.id))
            .filter(models.HrPayslip.company_id == company_id, models.HrPayslip.run_id == last_run.id)
            .scalar()
        )
    advances_active = (
        db.query(func.count(models.HrAdvance.id))
        .filter(models.HrAdvance.company_id == company_id, models.HrAdvance.status == "active")
        .scalar()
    )
    advances_outstanding = Decimal("0")
    for adv in (
        db.query(models.HrAdvance)
        .filter(models.HrAdvance.company_id == company_id, models.HrAdvance.status == "active")
        .all()
    ):
        consumed = (
            db.query(func.coalesce(func.sum(models.HrPayslipLine.amount), 0))
            .filter(models.HrPayslipLine.company_id == company_id, models.HrPayslipLine.advance_id == adv.id)
            .scalar()
        )
        advances_outstanding += max(Decimal(str(adv.amount)) - Decimal(str(consumed)), Decimal("0"))

    open_postings = (
        db.query(func.count(models.HrJobPosting.id))
        .filter(models.HrJobPosting.company_id == company_id, models.HrJobPosting.status == "open")
        .scalar()
    )
    stage_counts = dict(
        db.query(models.HrJobApplicant.stage, func.count(models.HrJobApplicant.id))
        .filter(models.HrJobApplicant.company_id == company_id)
        .group_by(models.HrJobApplicant.stage)
        .all()
    )

    review_rows = (
        db.query(models.HrPerformanceReview.quality, models.HrPerformanceReview.commitment, models.HrPerformanceReview.teamwork, models.HrPerformanceReview.initiative)
        .filter(models.HrPerformanceReview.company_id == company_id)
        .all()
    )
    review_avg = (sum(q + c + t + i for q, c, t, i in review_rows) / (len(review_rows) * 4)) if review_rows else None
    trainings_count = (
        db.query(func.count(models.HrTraining.id)).filter(models.HrTraining.company_id == company_id).scalar()
    )
    enroll_counts = dict(
        db.query(models.HrTrainingEnrollment.status, func.count(models.HrTrainingEnrollment.id))
        .filter(models.HrTrainingEnrollment.company_id == company_id)
        .group_by(models.HrTrainingEnrollment.status)
        .all()
    )

    return schemas.HrAnalytics(
        attendance={
            "month": month_start.isoformat(),
            "records": att_total,
            "present": att_present,
            "late": att_counts.get("late", 0),
            "absent": att_counts.get("absent", 0),
            "excused": att_counts.get("excused", 0),
            "late_minutes_cases": int(late_rows or 0),
            "attendance_rate": round(att_present / att_total * 100, 1) if att_total else 0.0,
        },
        leaves={
            "pending_requests": int(leave_pending or 0),
            "approved_days_this_year": Decimal(str(leave_taken or 0)),
            "headcount": int(headcount or 0),
            "terminated_count": int(terminated_12m or 0),
        },
        turnover={
            "headcount": int(headcount or 0),
            "terminated": int(terminated_12m or 0),
            "rate": round(int(terminated_12m or 0) / int(headcount or 0) * 100, 1) if headcount else 0.0,
        },
        payroll={
            "last_run_id": last_run.id if last_run else None,
            "last_run_period": f"{last_run.year}-{int(last_run.month):02d}" if last_run else None,
            "slips": int(payroll_slips or 0),
            "net_total": payroll_total,
            "advances_active": int(advances_active or 0),
            "advances_outstanding": advances_outstanding,
        },
        recruiting={
            "open_postings": int(open_postings or 0),
            "applicants_by_stage": {s: int(c) for s, c in stage_counts.items()},
        },
        talent={
            "avg_score": round(float(review_avg), 2) if review_avg is not None else None,
            "trainings": int(trainings_count or 0),
            "enrollments_completed": int(enroll_counts.get("completed", 0) or 0),
            "enrollments_enrolled": int(enroll_counts.get("enrolled", 0) or 0),
        },
    )
