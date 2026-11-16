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
from datetime import datetime, timezone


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
    notify_managers(
        db, kind="alert",
        title=f"🔔 تنبيه: {rule.name}",
        body=f"أُطلق {len(items)} بندًا — {top}",
        ref=str(rule.id),
    )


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
            rules = db.query(AlertRule).filter(AlertRule.active.is_(True)).all()
            if not rules:
                continue
            summary["companies"] += 1
            now = datetime.now(timezone.utc)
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
