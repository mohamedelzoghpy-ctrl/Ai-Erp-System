"""سجل الأخطاء: تصفح الأخطاء الملتقطة وتشخيصها (للمدراء) + نقطة استقبال أخطاء العميل."""
import datetime as dt
import os
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import func as safunc
from sqlalchemy.orm import Session

from .. import models
from ..database import get_db
from ..deps import get_current_user, require_manager
from ..errorlog import (
    MAX_BODY_CHARS,
    MAX_MESSAGE_CHARS,
    MAX_PATH_CHARS,
    MAX_TRACEBACK_CHARS,
    fingerprint,
    log_error,
    suggestion_for,
)
from .. import remediation
from ..pagination import paginate

router = APIRouter(prefix="/error-logs", tags=["errors"])


def _client_payload_guard(payload: dict) -> dict:
    """حدود صارمة لنقطة العميل العامة: أطوال مقطوعة ومصدر معلوم فقط."""
    message = str(payload.get("message") or "")[:MAX_MESSAGE_CHARS]
    stack = str(payload.get("stack") or "")[:MAX_TRACEBACK_CHARS]
    url = str(payload.get("url") or "")[:MAX_PATH_CHARS]
    source = payload.get("source") if payload.get("source") in ("frontend", "mobile") else None
    if not message and not stack:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "الرسالة أو الأثر مطلوب")
    if source is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "المصدر يجب أن يكون frontend أو mobile")
    return {"message": message, "stack": stack, "url": url, "source": source}


@router.post("/client", status_code=status.HTTP_201_CREATED)
def client_error_report(
    payload: dict,
    request: Request = None,  # type: ignore[assignment]
    db: Session = Depends(get_db),
):
    """نقطة استقبال عامة لأخطاء الواجهة والتطبيق (بلا مصادقة — الخطأ قد يقع قبل الدخول).

    حقول مقطوعة الطول ومصدر محدود القيم — لا تخزن شيئًا غير الرسالة والأثر والمسار.
    """
    safe = _client_payload_guard(payload)
    ua = request.headers.get("user-agent", "") if request is not None else ""
    row = log_error(
        db,
        level="error",
        source=safe["source"],
        kind="client_js" if safe["source"] == "frontend" else "mobile_js",
        path=safe["url"] or None,
        message=safe["message"] or None,
        traceback_text=safe["stack"] or None,
        user_agent=ua,
    )
    return {"id": row.id if row else None, "logged": bool(row)}


@router.get("", response_model=None)
def list_error_logs(
    response: Response,
    _: models.User = Depends(require_manager),
    level: Optional[str] = Query(None, pattern="^(error|warning|info)$"),
    source: Optional[str] = Query(None, pattern="^(backend|frontend|mobile)$"),
    kind: Optional[str] = None,
    status_code: Optional[int] = None,
    fingerprint_param: Optional[str] = Query(None, alias="fingerprint"),
    path_contains: Optional[str] = None,
    company_id: Optional[int] = None,
    user_id: Optional[int] = None,
    date_from: Optional[dt.date] = None,
    date_to: Optional[dt.date] = None,
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
):
    """تصفح سجل الأخطاء (مدراء فقط) — فلاتر: المستوى/المصدر/النوع/الحالة/المسار/المستخدم/التاريخ."""
    q = db.query(models.ErrorLog)
    if level:
        q = q.filter(models.ErrorLog.level == level)
    if source:
        q = q.filter(models.ErrorLog.source == source)
    if kind:
        q = q.filter(models.ErrorLog.kind == kind)
    if status_code is not None:
        q = q.filter(models.ErrorLog.status_code == status_code)
    if fingerprint_param:
        q = q.filter(models.ErrorLog.fingerprint == fingerprint_param)
    if path_contains:
        q = q.filter(models.ErrorLog.path.ilike(f"%{path_contains}%"))
    if company_id is not None:
        q = q.filter(models.ErrorLog.company_id == company_id)
    if user_id is not None:
        q = q.filter(models.ErrorLog.user_id == user_id)
    if date_from:
        q = q.filter(models.ErrorLog.created_at >= dt.datetime.combine(date_from, dt.time.min))
    if date_to:
        q = q.filter(models.ErrorLog.created_at <= dt.datetime.combine(date_to + dt.timedelta(days=1), dt.time.min))
    rows = paginate(q, response, skip, limit, models.ErrorLog.created_at.desc(), models.ErrorLog.id.desc())
    return [_row_out(r) for r in rows]


@router.get("/summary")
def error_logs_summary(
    days: int = Query(7, ge=1, le=90),
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    """ملخص الأسباب: الأخطاء مجمعة بالبصمة (النوع+المسار) مع العدد وآخر ظهور."""
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    rows = (
        db.query(
            models.ErrorLog.fingerprint,
            models.ErrorLog.kind,
            models.ErrorLog.exception_type,
            safunc.min(models.ErrorLog.path).label("path"),
            safunc.count(models.ErrorLog.id).label("count"),
            safunc.max(models.ErrorLog.created_at).label("last_seen"),
            safunc.max(models.ErrorLog.status_code).label("status_code"),
        )
        .filter(models.ErrorLog.created_at >= cutoff)
        .group_by(models.ErrorLog.fingerprint, models.ErrorLog.kind, models.ErrorLog.exception_type)
        .order_by(safunc.count(models.ErrorLog.id).desc())
        .limit(50)
        .all()
    )
    return [
        {
            "fingerprint": r.fingerprint,
            "kind": r.kind,
            "exception_type": r.exception_type,
            "path": r.path,
            "count": r.count,
            "last_seen": r.last_seen,
            "status_code": r.status_code,
            "suggestion": suggestion_for(r.kind, r.exception_type),
        }
        for r in rows
    ]


@router.get("/remediate/catalog")
def remediation_catalog(
    _: models.User = Depends(require_manager),
):
    """الأفعال المتاحة للإصلاح الذاتي (label/description فقط — بلا منطق التنفيذ)."""
    return [
        {"key": k, "label": a["label"], "description": a["description"]}
        for k, a in remediation.REMEDIATION_ACTIONS.items()
    ]


@router.post("/remediate")
def remediate(
    payload: dict,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """تنفيذ فعل إصلاح ذاتي من القائمة البيضاء (مدراء فقط) — كل تنفيذ يُوثق في السجل."""
    action_key = str(payload.get("action") or "")
    if action_key not in remediation.REMEDIATION_ACTIONS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"فعل غير معلن: {action_key}")
    try:
        result = remediation.run_remediation(action_key, user)
    except TimeoutError as exc:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, str(exc))
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))
    return {"ok": True, "action": action_key, "result": result}


@router.get("/{error_id}")
def error_log_detail(
    error_id: int,
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    """تفاصيل خطأ واحد كاملة (بالأثر الكامل traceback وجسم الطلب المُعقّم)."""
    row = db.get(models.ErrorLog, error_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"ErrorLog {error_id} not found")
    return _row_out(row, full=True)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def clear_error_logs(
    before: Optional[dt.date] = Query(None, description="احذف ما أقدم من هذا التاريخ — بدونه الكل"),
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    """مسح السجل (مدراء فقط): كلًا أو ما أقدم من تاريخ."""
    q = db.query(models.ErrorLog)
    if before:
        q = q.filter(models.ErrorLog.created_at < dt.datetime.combine(before, dt.time.min))
    q.delete(synchronize_session=False)
    db.commit()
    return None


def _row_out(r: models.ErrorLog, full: bool = False) -> dict:
    out = {
        "id": r.id,
        "created_at": r.created_at,
        "level": r.level,
        "source": r.source,
        "kind": r.kind,
        "path": r.path,
        "method": r.method,
        "status_code": r.status_code,
        "company_id": r.company_id,
        "user_id": r.user_id,
        "username": r.username,
        "exception_type": r.exception_type,
        "message": r.message,
        "request_body": r.request_body if full else None,
        "user_agent": r.user_agent,
        "request_id": r.request_id,
        "fingerprint": r.fingerprint,
    }
    if full:
        out["traceback"] = r.traceback_text
    return out
