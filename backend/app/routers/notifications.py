"""إشعارات المستخدم (جرس الواجهة) — مسارات ذات: لكل مستخدم صندوقه فقط."""
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from .. import models
from ..database import get_db
from ..deps import get_current_user

router = APIRouter(prefix="/notifications", tags=["Notifications"])


def _mine(db: Session, user: models.User):
    return db.query(models.UserNotification).filter(models.UserNotification.user_id == user.id)


@router.get("")
def list_notifications(unread: Optional[int] = None, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """صندوقي: آخر 50 إشعارًا + عدد غير المقروء — فِلتر unread=1 للمقروءة/غير المقروءة."""
    q = _mine(db, user)
    if unread is not None:
        q = q.filter(models.UserNotification.read_at.is_(None) if unread else models.UserNotification.read_at.isnot(None))
    rows = q.order_by(models.UserNotification.id.desc()).limit(50).all()
    unread_count = _mine(db, user).filter(models.UserNotification.read_at.is_(None)).count()
    return {
        "unread": unread_count,
        "items": [
            {"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "ref": n.ref, "link": n.link,
             "read_at": n.read_at.isoformat() if n.read_at else None,
             "created_at": n.created_at.isoformat() if n.created_at else None}
            for n in rows
        ],
    }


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
