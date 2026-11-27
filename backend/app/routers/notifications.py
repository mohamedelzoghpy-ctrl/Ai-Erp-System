"""إشعارات المستخدم (جرس الواجهة) — مسارات ذات: لكل مستخدم صندوقه فقط."""
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from .. import models
from ..database import get_db
from ..deps import get_current_user

router = APIRouter(prefix="/notifications", tags=["Notifications"])


def _mine(db: Session, user: models.User):
    return db.query(models.UserNotification).filter(models.UserNotification.user_id == user.id)


@router.get("")
def list_notifications(
    unread: Optional[int] = None,
    kind: Optional[str] = None,
    q: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """صندوقي: إشعارات بفلاتر اختيارية (unread=1/0 · kind · بحث في العنوان/التفاصيل)
    + ترقيم (limit حتى 200 · offset) + عدد غير المقروء + إجمالي المطابق للفلاتر."""
    q_base = _mine(db, user)
    if unread is not None:
        q_base = q_base.filter(models.UserNotification.read_at.is_(None) if unread else models.UserNotification.read_at.isnot(None))
    if kind:
        q_base = q_base.filter(models.UserNotification.kind == kind)
    if q and q.strip():
        like = f"%{q.strip()}%"
        q_base = q_base.filter(models.UserNotification.title.ilike(like) | models.UserNotification.body.ilike(like))
    total = q_base.count()
    rows = (
        q_base.order_by(models.UserNotification.id.desc())
        .limit(max(1, min(int(limit), 200)))
        .offset(max(0, int(offset)))
        .all()
    )
    unread_count = _mine(db, user).filter(models.UserNotification.read_at.is_(None)).count()
    return {
        "unread": unread_count,
        "total": total,
        "items": [
            {"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "ref": n.ref, "link": n.link,
             "read_at": n.read_at.isoformat() if n.read_at else None,
             "created_at": n.created_at.isoformat() if n.created_at else None}
            for n in rows
        ],
    }


@router.get("/export")
def export_box(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """تصدير سجل إشعاراتي (آخر 200) إلى Excel — مسار ذات بلا صلاحية إضافية."""
    from .. import exports

    rows = _mine(db, user).order_by(models.UserNotification.id.desc()).limit(200).all()
    tables = [(
        "الإشعارات",
        ["#", "النوع", "العنوان", "التفاصيل", "الحالة", "التاريخ"],
        [
            [
                ("text", n.id),
                ("text", n.kind),
                ("text", n.title),
                ("text", n.body),
                ("text", "مقروء" if n.read_at else "غير مقروء"),
                ("text", n.created_at.strftime("%Y-%m-%d %H:%M") if n.created_at else ""),
            ]
            for n in rows
        ],
    )]
    data = exports.build_tables_xlsx("سجل الإشعارات", f"المستخدم: {user.full_name or user.username}", tables)
    return Response(
        content=data,
        media_type=exports.XLSX_MIME,
        headers={"Content-Disposition": 'attachment; filename="notifications.xlsx"'},
    )


@router.post("/{notification_id}/read")
def mark_read(notification_id: int, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    row = db.get(models.UserNotification, notification_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الإشعار غير موجود")
    if row.read_at is None:
        row.read_at = datetime.now(timezone.utc)
        db.commit()
    return {"id": row.id, "read_at": row.read_at.isoformat()}


@router.post("/read-all")
def mark_all_read(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    now = datetime.now(timezone.utc)
    count = _mine(db, user).filter(models.UserNotification.read_at.is_(None)).update({"read_at": now}, synchronize_session=False)
    db.commit()
    return {"marked": int(count or 0)}


@router.delete("/{notification_id}")
def delete_notification(notification_id: int, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """حذف إشعار من صندوقي — إشعار مستخدم آخر غير مرئي (404)."""
    row = db.get(models.UserNotification, notification_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الإشعار غير موجود")
    db.delete(row)
    db.commit()
    return {"deleted": notification_id}


@router.post("/delete-read")
def delete_read(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """مسح كل الإشعارات المقروءة من صندوقي."""
    count = _mine(db, user).filter(models.UserNotification.read_at.isnot(None)).delete(synchronize_session=False)
    db.commit()
    return {"deleted": int(count or 0)}


@router.get("/prefs")
def get_prefs(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """الأنواع المُسكَتة لي (وجود النوع في القائمة = لا إشعارات منه)."""
    rows = db.query(models.UserNotificationPref.kind).filter(models.UserNotificationPref.user_id == user.id).all()
    return {"muted_kinds": sorted(r[0] for r in rows)}


@router.put("/prefs")
def set_prefs(payload: dict, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """استبدال قائمة الأنواع المُسكَتة — الأنواع المسموحة فقط: alert · ops_digest · event."""
    allowed = {"alert", "ops_digest", "event"}
    kinds = payload.get("muted_kinds")
    if not isinstance(kinds, list) or any(k not in allowed for k in kinds):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"muted_kinds يجب أن تكون قائمة من {sorted(allowed)}")
    db.query(models.UserNotificationPref).filter(models.UserNotificationPref.user_id == user.id).delete(synchronize_session=False)
    for k in sorted(set(kinds)):
        db.add(models.UserNotificationPref(user_id=user.id, kind=k))
    db.commit()
    return {"muted_kinds": sorted(set(kinds))}
