"""مساعد الإشعارات: صندوق إشعارات المستخدمين داخل النظام (جرس الواجهة)."""
from sqlalchemy.orm import Session

from . import models


def _is_muted(db: Session, user_id: int, kind: str) -> bool:
    """النوع مُسكت لهذا المستخدم؟ (وجود صف التفضيل = مُسكت)."""
    return (
        db.query(models.UserNotificationPref.id)
        .filter(models.UserNotificationPref.user_id == user_id, models.UserNotificationPref.kind == kind)
        .first()
        is not None
    )


def notify_user(db: Session, user_id: int, *, kind: str, title: str, body: str, ref: str | None = None, link: str | None = None) -> None:
    """إشعار واحد لمستخدم واحد — لا يفشل الطلب أبدًا لو فشل الإشعار،
    ويحترم تفضيلات الإسكات (نوع مُسكت لا يُنشئ إشعارًا)."""
    try:
        if _is_muted(db, user_id, kind):
            return
        db.add(models.UserNotification(user_id=user_id, kind=kind, title=title, body=body[:500], ref=ref, link=link))
        db.flush()
    except Exception:  # noqa: BLE001 — الإشعار لا يُسقط العمل
        db.rollback()


def notify_managers(db: Session, *, kind: str, title: str, body: str, ref: str | None = None, link: str | None = None) -> int:
    """إشعار كل مستخدمي الإدارة النشطين (admin/manager) في الشركة الحالية — يعيد عددهم."""
    company_id = db.info.get("company_id")
    if company_id is None:
        return 0
    managers = (
        db.query(models.User)
        .filter(models.User.is_active.is_(True), models.User.role.in_(("admin", "manager")),
                models.User.active_company_id == company_id)
        .all()
    )
    for user in managers:
        notify_user(db, user.id, kind=kind, title=title, body=body, ref=ref, link=link)
    return len(managers)
