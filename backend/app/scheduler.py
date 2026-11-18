"""حلقة خلفية للتنبيهات الآلية: تقييم القواعد النشطة لكل شركة على فترة مجدولة.

- تعيد استخدام محرك تقييم التنبيهات نفسه المستخدم في التشغيل اليدوي (reports_analytics).
- تحفظ نتيجة التشغيل في `last_result` لكل قاعدة (بوسم scheduled=true) — تظهر في
  تبويب التنبيهات وفي اللوحة التنفيذية بلا تدخل بشري.
- الفترة: ALERTS_INTERVAL_SECONDS (افتراضي كل 6 ساعات) · أول تشغيل بعد
  ALERTS_FIRST_DELAY_SECONDS (افتراضي 5 دقائق من الإقلاع).
- لا تُسقط التطبيق أبدًا: أي خطأ يُطبع ويُستأنف في الدورة التالية.
"""
import os
import time
from datetime import datetime, timedelta, timezone


def _get_session_factory():
    """مصنع الجلسة — مستورد كسولًا لتفادي دورة الاستيراد، وقابل للاستبدال في الاختبارات."""
    from .database import SessionLocal
    return SessionLocal


def _notify_alert_firing(db, rule, items: list, prev_result) -> None:
    """إشعار الإدارة عند إطلاق تنبيه — بلا تكرار مزعج: يُرسل فقط عند «إطلاق جديد»
    (أول مرة، أو بعد صفر إطلاقات، أو تغيّرت أسماء البنود المُطلقة)."""
    from .notifications import notify_managers

    prev = prev_result if isinstance(prev_result, dict) else None
    prev_labels = {i.get("label") for i in (prev or {}).get("items", [])} if prev and prev.get("count", 0) > 0 else set()
    new_labels = {i.get("label") for i in items}
    if prev_labels and prev_labels == new_labels:
        return  # نفس البنود المعلقة من الدورة السابقة — لا إشعار مكرر
    top = "، ".join(str(i.get("label")) for i in items[:3]) + ("…" if len(items) > 3 else "")
    body = f"أُطلق {len(items)} بندًا — {top}"
    notify_managers(
        db, kind="alert",
        title=f"🔔 تنبيه: {rule.name}",
        body=body,
        ref=str(rule.id),
        link="/reports/exec?tab=alerts",
    )
    _dispatch_external(db, "alert", f"🔔 تنبيه: {rule.name}", body, rule.company_id)


def _dispatch_external(db, event: str, title: str, body: str, company_id: int) -> int:
    """تمرير الحدث لقنوات الشركة الخارجية (Webhook/Telegram) — خطأ القناة لا يوقف الدورة."""
    try:
        from .channels import dispatch
        return dispatch(db, event, title, body, company_id)
    except Exception as exc:  # noqa: BLE001 — القنوات إضافة، ليست مسارًا حرجًا
        print(f"[alerts-scheduler] external dispatch failed: {exc}")
        return 0


def _run_ops_digest(db, company_id: int) -> bool:
    """الملخص التشغيلي اليومي للإدارة: عدّادات بانتظار إجراء (مرة واحدة في اليوم).

    يُراجع: أوامر شراء مسودة بانتظار الاستلام · قيود محاسبية بانتظار الاعتماد ·
    رخصة الشركة المنتهية أو القريبة من الانتهاء (≤30 يومًا). يُشعِر فقط إن وُجد
    بند واحد على الأقل، ومرة يوميًا (يُفحص إشعار اليوم لنفس الشركة) — مضاد للسبام.
    """
    from datetime import date as _date

    from . import models
    from .exports import LOCAL_TZ
    from .notifications import notify_managers
    from sqlalchemy import func as _func

    today = _date.today()
    _now = datetime.now(timezone.utc)
    # مضاد للسبام: ملخص اليوم أُرسل بالفعل لهذه الشركة؟
    # المقارنة بالتاريخ المحلي للإشعار (created_at مخزن UTC — SQLite يعيده naive)
    # بدل تاريخ UTC — كان يسمح بتكرار الملخص بين 00:00 و02:00 محليًا (تدقيق 2026-11-18)
    last = (
        db.query(models.UserNotification.created_at)
        .filter(
            models.UserNotification.kind == "ops_digest",
            models.UserNotification.company_id == company_id,
        )
        .order_by(models.UserNotification.created_at.desc())
        .first()
    )

    def _local_date(dt):
        if dt is None:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(LOCAL_TZ).date()

    if last is not None and _local_date(last[0]) == today:
        return False

    lines: list[str] = []

    po_count = (
        db.query(_func.count(models.PurchaseOrder.id))
        .filter(models.PurchaseOrder.status == "draft")
        .scalar()
    )
    if po_count:
        lines.append(f"• أوامر شراء بانتظار الاستلام: {po_count}")

    je_count = (
        db.query(_func.count(models.JournalEntry.id))
        .filter(models.JournalEntry.status == "pending_approval")
        .scalar()
    )
    if je_count:
        lines.append(f"• قيود محاسبية بانتظار الاعتماد: {je_count}")

    # متابعات CRM متأخرة: موعد المتابعة تجاوز والقائد مفتوح
    fu_count = (
        db.query(_func.count(models.CrmLead.id))
        .filter(
            models.CrmLead.status.in_(("new", "contacted", "qualified")),
            models.CrmLead.next_follow_up_at.isnot(None),
            models.CrmLead.next_follow_up_at < _now,
        )
        .scalar()
    )
    if fu_count:
        lines.append(f"• متابعات عملاء محتملين متأخرة: {fu_count}")

    comp = db.get(models.Company, company_id)
    if comp is not None and comp.license_until is not None:
        days = (comp.license_until - today).days
        if days < 0:
            lines.append(f"⚠️ رخصة الشركة منتهية منذ {abs(days)} يومًا (حتى {comp.license_until})")
        elif days <= 30:
            lines.append(f"🔑 رخصة الشركة تنتهي خلال {days} يومًا (حتى {comp.license_until})")

    if not lines:
        return False
    body = "\n".join(lines)
    notify_managers(
        db, kind="ops_digest",
        title="📋 الملخص التشغيلي اليومي",
        body=body,
        link="/pending-actions",  # صفحة موحدة «بانتظار إجراء» تجمع كل العدّادات
    )
    _dispatch_external(db, "digest", "📋 الملخص التشغيلي اليومي", body, company_id)
    return True


def _cleanup_notifications(db) -> int:
    """تنظيف آلي للصندوق: حذف الإشعارات المقروءة الأقدم من مدة الاحتفاظ
    (NOTIF_RETENTION_DAYS — افتراضي 30 يومًا). غير المقروءة تبقى أصلًا
    حتى يقرأها المستخدم، وحذفها يدويًا متاح من الواجهة."""
    from . import models

    days = int(os.getenv("NOTIF_RETENTION_DAYS", "30"))
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    deleted = (
        db.query(models.UserNotification)
        .filter(models.UserNotification.read_at.isnot(None), models.UserNotification.created_at < cutoff)
        .delete(synchronize_session=False)
    )
    return int(deleted or 0)


def run_scheduled_alerts() -> dict:
    """دورة تقييم واحدة لكل الشركات — تُستدعى من حلقة الخلفية ومن الاختبارات."""
    from .models import AlertRule, Company
    from .routers.reports_analytics import _evaluate_alert

    SessionLocal = _get_session_factory()
    summary = {"companies": 0, "rules_evaluated": 0, "total_triggered": 0}
    db = SessionLocal()
    try:
        company_ids = [row[0] for row in db.query(Company.id).all()]
        for company_id in company_ids:
            db.info["company_id"] = company_id
            summary["companies"] += 1
            now = datetime.now(timezone.utc)
            if _run_ops_digest(db, company_id):
                summary["ops_digests"] = summary.get("ops_digests", 0) + 1
            rules = db.query(AlertRule).filter(AlertRule.active.is_(True)).all()
            for rule in rules:
                try:
                    items = _evaluate_alert(db, rule)
                except Exception as exc:  # noqa: BLE001 — قاعدة معطوبة لا توقف البقية
                    rule.last_result = {"at": now.isoformat(), "count": 0, "items": [], "scheduled": True, "error": str(exc)[:200]}  # type: ignore
                    continue
                prev_result = rule.last_result  # قبل الكتابة فوقها — لتقرير التكرار
                rule.last_fired_at = now if items else rule.last_fired_at  # type: ignore
                rule.last_result = {"at": now.isoformat(), "count": len(items), "items": items[:20], "scheduled": True}  # type: ignore
                summary["rules_evaluated"] += 1
                summary["total_triggered"] += len(items)
                if items:
                    _notify_alert_firing(db, rule, items, prev_result)
            cleaned = _cleanup_notifications(db)
            if cleaned:
                summary["notifications_cleaned"] = summary.get("notifications_cleaned", 0) + cleaned
            db.commit()
    finally:
        db.close()
    return summary


def _alerts_scheduler_loop() -> None:
    interval = int(os.getenv("ALERTS_INTERVAL_SECONDS", "21600"))
    first_delay = int(os.getenv("ALERTS_FIRST_DELAY_SECONDS", "300"))
    time.sleep(first_delay)
    while True:
        try:
            result = run_scheduled_alerts()
            print(f"[alerts-scheduler] {result}")
        except Exception as exc:  # noqa: BLE001 — الخلفية لا تُسقط التطبيق
            print(f"[alerts-scheduler] failed: {exc}")
        time.sleep(interval)
