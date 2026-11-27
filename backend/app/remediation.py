"""الإصلاح الذاتي — الطبقة البشرية (زر تنفيذ): أفعال صيانة آمنة من قائمة بيضاء ثابتة.

القواعد:
- كل فعل idempotent (تكراره بلا أثر جانبي) ومُختبر بمجموعة الاختبارات.
- تنفيذ للمدراء فقط (البوابة على المسار) + خنق 60 ثانية لكل فعل ضد الإسهام المتكرر.
- كل تنفيذ يُسجل في error_logs بنوع remediation — فالتاريخ يوثق من فعل ما ومتى وبأي نتيجة.
"""
import logging
import time as _time
from typing import Callable, Dict, Optional

from sqlalchemy.orm import Session

from . import models
from .database import engine

logger = logging.getLogger("mozad.errors")

_last_run: Dict[str, float] = {}
_THROTTLE_SECONDS = 60


def _act_reseed_permissions() -> str:
    """إعادة بذر كتالوج الصلاحيات والأقسام النظامية — يعالج الأكواد/الأقسام الناقصة."""
    from .permissions import seed_all

    seed_all(engine)
    return "أُعيد بذر كتالوج الصلاحيات والأقسام لكل الشركات (idempotent)"


def _act_dispose_db_pool() -> str:
    """إعادة تهيئة تجمع اتصالات قاعدة البيانات — يعالج الاتصالات المعلقة/المتدهورة.
    pool_pre_ping يعيد بناء الاتصالات عند أول طلب تالٍ."""
    engine.dispose()
    return "فُرِّغ تجمع اتصالات قاعدة البيانات — الاتصال القادم سيُنشأ جديدًا مع فحص مسبق"


def _act_ensure_fiscal_year(db: Session, company_id: Optional[int]) -> str:
    """التأكد من وجود السنة المالية الحالية (idempotent) — يعالج رفض القيود بسبب سنة مفقودة."""
    if company_id is None:
        return "لا توجد شركة مرتبطة بالجلسة — تخطي"
    from .accounting import seed_default_fiscal_year

    year_id = seed_default_fiscal_year(db, company_id)
    db.commit()
    return f"السنة المالية الحالية جاهزة (معرّف #{year_id}) للشركة {company_id}"


def _act_purge_old_errors(db: Session, company_id: Optional[int]) -> str:
    """تنظيف سجل الأخطاء القديم فورًا بدل انتظار الدورة اليومية."""
    from .errorlog import purge_old_errors

    deleted = purge_old_errors(db)
    return f"حُذف {deleted} سجلًا أقدم من فترة الاحتفاظ"


#: القائمة البيضاء — أي فعل خارجها يُرفض 422. الركن الثاني: وصف يظهر في الواجهة.
REMEDIATION_ACTIONS: Dict[str, dict] = {
    "reseed_permissions": {
        "label": "إعادة بذر الصلاحيات والأقسام",
        "description": "عالج الأكواد أو الأقسام الناقصة من كتالوج الصلاحيات (مثال: ظهور قسم جديد في الشاشات).",
        "run": _act_reseed_permissions,
        "needs_db": False,
    },
    "dispose_db_pool": {
        "label": "إعادة تهيئة اتصالات قاعدة البيانات",
        "description": "عالج الاتصالات المعلقة أو المتدهورة بعد انقطاعات الشبكة/نوم الجهاز.",
        "run": _act_dispose_db_pool,
        "needs_db": False,
    },
    "ensure_fiscal_year": {
        "label": "التأكد من السنة المالية الحالية",
        "description": "عالج رفض القيود بسبب غياب سنة مالية للعام الحالي.",
        "run": _act_ensure_fiscal_year,
        "needs_db": True,
    },
    "purge_old_errors": {
        "label": "تنظيف سجل الأخطاء القديم",
        "description": "نفّذ دورة الاحتفاظ الآن بدل انتظار الدورة اليومية.",
        "run": _act_purge_old_errors,
        "needs_db": True,
    },
}


def run_remediation(action_key: str, user: "models.User") -> str:
    """تنفيذ فعل إصلاح موثوق + توثيقه في سجل الأخطاء. يرفع ValueError لمفتاح غير معلن
    ويُسبق بالخنق (429 في المسار) — كل شيء يعيد رسالة نتيجة قابلة للعرض."""
    action = REMEDIATION_ACTIONS.get(action_key)
    if action is None:
        raise ValueError(f"unknown remediation action: {action_key}")

    now = _time.time()
    if now - _last_run.get(action_key, 0.0) < _THROTTLE_SECONDS:
        raise TimeoutError(f"تم تنفيذ «{action['label']}» للتو — انتظر دقيقة قبل الإعادة")
    _last_run[action_key] = now

    company_id = getattr(user, "active_company_id", None)
    from .database import SessionLocal

    db = SessionLocal()
    try:
        db.info["company_id"] = company_id
        runner: Callable = action["run"]
        result = runner(db, company_id) if action.get("needs_db") else runner()
        log_remediation(db, action_key=action_key, label=action["label"], result=str(result), user=user)
        return str(result)
    except Exception:
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        raise
    finally:
        db.close()


def log_remediation(db: Session, *, action_key: str, label: str, result: str, user: "models.User") -> None:
    """توثيق تنفيذ الإصلاح في error_logs — فشل التوثيق لا يُسقط نتيجة الفعل."""
    from .errorlog import fingerprint

    try:
        row = models.ErrorLog(
            level="info",
            source="backend",
            kind="remediation",
            path=f"/error-logs/remediate/{action_key}",
            method="POST",
            company_id=getattr(user, "active_company_id", None),
            user_id=getattr(user, "id", None),
            username=getattr(user, "username", None),
            exception_type=None,
            message=f"الإصلاح الذاتي «{label}» — النتيجة: {result}"[:1000],
            traceback_text=None,
            request_body=None,
            user_agent=None,
            fingerprint=fingerprint("remediation", action_key, None),
        )
        db.add(row)
        db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.error("remediation log failed: %s", exc)
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
