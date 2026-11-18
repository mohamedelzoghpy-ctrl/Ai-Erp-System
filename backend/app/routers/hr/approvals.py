"""HR — سلاسل الاعتماد للإجازات (مقسّم من hr.py الأحادي — تدقيق 2026-11-18)."""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ... import models, schemas
from ...audit import audit
from ...database import get_db
from ...deps import get_current_user
from .common import *  # noqa: F401,F403 — المساعدات المشتركة

router = APIRouter(prefix="/hr", tags=["hr"])


@router.get("/approval-chains", response_model=schemas.HrApprovalChainPage)
def get_approval_chains(db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    """مسار الموافقات للإجازات + قائمة المدراء لاختيار الموافقين."""
    company_id = db.info["company_id"]
    levels = (
        db.query(models.HrApprovalChain, models.User)
        .join(models.User, models.User.id == models.HrApprovalChain.approver_user_id, isouter=True)
        .filter(models.HrApprovalChain.company_id == company_id, models.HrApprovalChain.entity_type == "leave")
        .order_by(models.HrApprovalChain.level)
        .all()
    )
    managers = (
        db.query(models.User)
        .filter(models.User.is_active.is_(True), models.User.role.in_(["admin", "manager"]))
        .order_by(models.User.username)
        .all()
    )
    return schemas.HrApprovalChainPage(
        entity_type="leave",
        levels=[
            schemas.HrApprovalChainLevelOut(
                level=c.level, approver_user_id=c.approver_user_id,
                approver_username=u.username if u else None, approver_role=c.approver_role,
            )
            for c, u in levels
        ],
        users=[schemas.HrApprovalLimitUserRow(id=u.id, username=u.username) for u in managers],
    )


@router.put("/approval-chains/leave", response_model=schemas.HrApprovalChainPage)
def set_leave_approval_chain(payload: schemas.HrApprovalChainIn, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """ضبط مسار موافقات الإجازات: مستويات مرتبة — مسار فارغ يعني موافقة مفردة تقليدية."""
    company_id = db.info["company_id"]
    levels = sorted(payload.levels, key=lambda x: x.level)
    for i, lv in enumerate(levels, start=1):
        if lv.level != i:
            raise HTTPException(422, "المستويات يجب أن تكون متسلسلة من 1")
        if lv.approver_user_id is None and lv.approver_role is None:
            raise HTTPException(422, f"المستوى {lv.level} يحتاج موافقاً (مستخدم أو دور)")
        if lv.approver_user_id is not None:
            target = db.get(models.User, lv.approver_user_id)
            if target is None or not target.is_active:
                raise HTTPException(422, f"الموافق في المستوى {lv.level} غير موجود")
    db.query(models.HrApprovalChain).filter(
        models.HrApprovalChain.company_id == company_id, models.HrApprovalChain.entity_type == "leave"
    ).delete(synchronize_session=False)
    for lv in levels:
        db.add(models.HrApprovalChain(
            company_id=company_id, entity_type="leave", level=lv.level,
            approver_user_id=lv.approver_user_id, approver_role=lv.approver_role,
        ))
    audit(db, user, "update", "hr_approval_chain", None, f"مسار موافقات الإجازات: {len(levels)} مستوى")
    db.commit()
    return get_approval_chains(db=db, _=user)


@router.get("/leave-requests/{request_id}/steps", response_model=List[schemas.HrApprovalStepRow])
def leave_approval_steps(request_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    """تاريخ موافقات طلب الإجازة عبر مستويات المسار."""
    rows = (
        db.query(models.HrApprovalStep, models.User)
        .join(models.User, models.User.id == models.HrApprovalStep.approver_user_id, isouter=True)
        .filter(
            models.HrApprovalStep.company_id == db.info["company_id"],
            models.HrApprovalStep.entity_type == "leave",
            models.HrApprovalStep.entity_id == request_id,
        )
        .order_by(models.HrApprovalStep.level)
        .all()
    )
    return [
        schemas.HrApprovalStepRow(
            level=s.level, approver_username=u.username if u else None,
            decision=s.decision, notes=s.notes,
            created_at=s.created_at.isoformat() if s.created_at else None,
        )
        for s, u in rows
    ]
