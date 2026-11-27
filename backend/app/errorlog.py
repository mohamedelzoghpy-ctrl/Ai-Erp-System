"""سجل الأخطاء الدائم: التقاط كل خطأ بسياقه الكامل (من/من أي مسار/أي حالة/الأثر الكامل).

- قاعدة البيانات = سجل قابل للبحث والتصفية (للمدراء عبر /error-logs).
- ملفات دوارة على القرص = النسخة الكاملة عالية الدقة حتى لو تعطلت قاعدة البيانات نفسها.
- تعقيم الأسرار: أي مفتاح password/token/secret/authorization يُقنَّع قبل التخزين.
- الحماية من الحلقة: التقط أيضًا فشل التسجيل نفسه في الملف فقط — لا يُسقط الطلب أبدًا.
"""
import datetime as dt
import hashlib
import json
import logging
import os
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from . import models

MAX_BODY_CHARS = 4000
MAX_MESSAGE_CHARS = 1000
MAX_TRACEBACK_CHARS = 8000
MAX_PATH_CHARS = 300

# مفاتيح لا تُسجَّل قيمتها أبدًا (مقنّعة) — فحص جزئي غير حساس للحالة
_SECRET_KEY_RE = re.compile(r"pass|secret|token|authorization|api[-_]?key|credential", re.I)

logger = logging.getLogger("mozad.errorlog")


def setup_error_logging() -> Optional[str]:
    """ملفات دوارة على القرص (LOG_DIR، افتراضيًا ./logs). يعيد المسار أو None إن فشل."""
    log_dir = os.getenv("LOG_DIR", str(Path(__file__).resolve().parent.parent / "logs"))
    try:
        Path(log_dir).mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            Path(log_dir) / "errors.log", maxBytes=5 * 1024 * 1024, backupCount=10, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        target = logging.getLogger("mozad.errors")
        target.setLevel(logging.ERROR)
        target.addHandler(handler)
        target.propagate = False
        return log_dir
    except Exception as exc:  # noqa: BLE001 — السجلات لا تُسقط الإقلاع
        print(f"[errorlog] file logging disabled: {exc}")
        return None


def _mask(value) -> str:
    return "***"


def _scrub(obj, depth: int = 0):
    """تعقيم تعاودي: يقنّع قيم المفاتيح الحساسة ويقتطع النصوص الطويلة."""
    if depth > 6:
        return "…"
    if isinstance(obj, dict):
        out = {}
        for k, v in list(obj.items())[:60]:
            key = str(k)
            out[key] = _mask(v) if _SECRET_KEY_RE.search(key) else _scrub(v, depth + 1)
        return out
    if isinstance(obj, (list, tuple)):
        return [_scrub(v, depth + 1) for v in obj[:60]]
    if isinstance(obj, str) and len(obj) > 500:
        return obj[:500] + "…"
    return obj


def sanitize_body(raw: Optional[bytes], content_type: str = "") -> Optional[str]:
    """جسم الطلب مُعقّمًا كنص (JSON يُعاد ترتيبه بعد التنقيع) — بلا أسرار وبلا أحجام ضخمة."""
    if not raw:
        return None
    if "multipart/" in content_type or "octet-stream" in content_type:
        return "<binary/multipart omitted>"
    try:
        text = raw.decode("utf-8", errors="replace")[:MAX_BODY_CHARS * 2]
    except Exception:  # noqa: BLE001
        return "<undecodable body omitted>"
    try:
        parsed = json.loads(text)
        cleaned = json.dumps(_scrub(parsed), ensure_ascii=False, default=str)
    except Exception:  # noqa: BLE001 — نص عادي (مثل form-encoded): قنّع بالأنماط
        for pat in ("password", "token", "secret", "authorization"):
            text = re.sub(rf'("{pat}[^"]*"\s*:\s*")[^"]*(")', r"\1***\2", text, flags=re.I)
            text = re.sub(rf"({pat}=?)[^&\s]+", r"\1***", text, flags=re.I)
        cleaned = text
    return cleaned[:MAX_BODY_CHARS]


def fingerprint(kind: str, path: Optional[str], exception_type: Optional[str]) -> str:
    raw = f"{kind}|{path or ''}|{exception_type or ''}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def log_error(
    db: Session,
    *,
    level: str = "error",
    source: str = "backend",
    kind: str = "unhandled",
    path: Optional[str] = None,
    method: Optional[str] = None,
    status_code: Optional[int] = None,
    company_id: Optional[int] = None,
    user: Optional[models.User] = None,
    exception_type: Optional[str] = None,
    message: Optional[str] = None,
    traceback_text: Optional[str] = None,
    request_body: Optional[str] = None,
    user_agent: Optional[str] = None,
    request_id: Optional[str] = None,
) -> Optional[models.ErrorLog]:
    """إدراج صف سجل أخطاء — لا يرفع أبدًا (فشل التسجيل لا يُفاقم الخطأ الأصلي)."""

    def _u(attr: str):
        # المستخدم قد يكون منفصلًا عن الجلسة بعد rollback — أي getattr يُ-refresh ويرفع
        # DetachedInstanceError (ليس AttributeError فلا يلتقطه default) — نلتقطه يدويًا (إصلاح 2026-11-22)
        if user is None:
            return None
        try:
            return getattr(user, attr, None)
        except Exception:  # noqa: BLE001 — القيم المُحمَّلة على الكائن تكفي، والتحديث الفاشل يُتجاهل
            return None

    try:
        row = models.ErrorLog(
            level=level,
            source=source,
            kind=kind,
            path=(path or "")[:MAX_PATH_CHARS] or None,
            method=(method or "")[:10] or None,
            status_code=status_code,
            # المستخدم بلا company_id مباشر (علاقة عبر العضويات) — الشركة الفعالة هي active_company_id
            company_id=company_id if company_id is not None else (
                (_u("company_id") or _u("active_company_id")) if user else None
            ),
            user_id=_u("id") if user else None,
            username=(_u("username") if user else None),
            exception_type=(exception_type or "")[:120] or None,
            message=(message or "")[:MAX_MESSAGE_CHARS] or None,
            traceback_text=(traceback_text or "")[:MAX_TRACEBACK_CHARS] or None,
            request_body=request_body,
            user_agent=(user_agent or "")[:300] or None,
            request_id=(request_id or "")[:32] or None,
            fingerprint=fingerprint(kind, path, exception_type),
        )
        db.add(row)
        db.commit()
        # الإصلاح الذاتي — الطبقة 1: إشعار المدراء عند الأخطاء الجدّية (مُخنّق بالبصمة)
        maybe_notify_managers(db, row)
        return row
    except Exception as exc:  # noqa: BLE001 — الملف هو شبكة الأمان الثانية
        try:
            logging.getLogger("mozad.errors").error(
                "errorlog DB insert failed (%s): %s | %s %s | %s",
                exc, kind, method, path, message,
            )
        except Exception:  # noqa: BLE001
            pass
        return None


# ---------------------------------------------------------------- الإصلاح الذاتي — الطبقة 1
# أسباب معروفة → إجراء مقترح: يجعل شاشة "الأسباب المتكررة" تشرح نفسها، ويوحد رد الفعل.
def suggestion_for(kind: str, exception_type: Optional[str] = None, message: Optional[str] = None) -> str:
    """إجراء مقترح مكتوب مسبقًا لكل عائلة أخطاء معروفة — بشر لا آلة."""
    exc = (exception_type or "").lower()
    msg = (message or "").lower()
    if kind == "http_5xx" and ("operationalerror" in exc or "connection" in msg or "connect" in msg):
        return "انقطع الاتصال بقاعدة البيانات — يُعاد الاتصال تلقائيًا (pool_pre_ping). إن تكرر راقب حالة حاوية قاعدة البيانات."
    if kind == "http_5xx" and "integrityerror" in exc:
        return "تعارض بيانات (قيمة مكررة/مرجع مفقود) — راجع القيمة المرسلة في جسم الطلب المُعقّم أعلاه."
    if kind == "http_5xx":
        return "خطأ برمجي غير متوقع — الأثر الكامل في صفحة التفاصيل؛ أرسله للفريق مع البصمة."
    if kind == "validation":
        return "بيانات الإدخال ناقصة أو خاطئة — الرسالة تسمّي الحقل؛ إن تكرر من عدة مستخدمين فالخلل في نموذج الواجهة."
    if kind in ("client_js", "mobile_js"):
        return "خطأ في الواجهة/التطبيق — جرّب إعادة التحميل أو تحديث التطبيق؛ إن تكرر بنفس البصمة فهو ثغرة تحتاج إصلاحًا."
    if kind == "http_4xx":
        return "طلب غير صالح أو مورد مفقود — سلوك متوقع غالبًا؛ راجعه فقط إن تكرر بكثرة من مستخدمين كثر."
    return "غير مصنّف بعد — راقب التكرار عبر هذا الملخص قبل أي إجراء."


_NOTIFY_THROTTLE_SECONDS = int(os.getenv("ERROR_NOTIFY_THROTTLE_SECONDS", "900"))  # 15 دقيقة لكل بصمة
_last_notify: dict[str, float] = {}


def maybe_notify_managers(db: Session, row: "models.ErrorLog") -> None:
    """إشعار مدراء الشركة عند خطأ جدّي (500/عميل) — مُخنّق بالبصمة حتى لا يتحول لسبام.

    لا يُشعِر أخطاء 4xx/التحقق (سلوك متوقع)، ولا يعمل إن كان الخطأ بلا شركة
    (قبل المصادقة). فشل الإشعار لا يُسقط أي شيء — التعقيد كله محصور بـ try.
    """
    import time as _time

    if row is None or row.level != "error" or row.kind in ("http_4xx", "validation"):
        return
    if row.company_id is None:
        return

    now = _time.time()
    last = _last_notify.get(row.fingerprint, 0.0)
    if now - last < _NOTIFY_THROTTLE_SECONDS:
        return
    # تقليم القاموس إن تضخم (نظافة ذاكرة بسيطة)
    if len(_last_notify) > 1000:
        cutoff = now - _NOTIFY_THROTTLE_SECONDS
        for fp in [k for k, v in _last_notify.items() if v < cutoff]:
            _last_notify.pop(fp, None)
    _last_notify[row.fingerprint] = now

    try:
        from .notifications import notify_managers

        db.info["company_id"] = row.company_id
        notify_managers(
            db,
            kind="system.error",
            title=f"خطأ {row.kind} متكرر أو جديد — راجع سجل الأخطاء",
            body=(f"{row.exception_type or row.kind}: {row.message or ''} — المسار {row.path or '?'}")[:500],
            ref=f"error:{row.id}",
            link="/error-logs",
        )
        db.commit()
    except Exception as exc:  # noqa: BLE001 — الإشعار لا يُسقط العمل
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        logging.getLogger("mozad.errors").error("errorlog notify failed: %s", exc)


def purge_old_errors(db: Session) -> int:
    """حذف سجلات الأقدم من ERROR_LOG_RETENTION_DAYS (افتراضي 90 يومًا). يعيد عدد المحذوف."""
    days = int(os.getenv("ERROR_LOG_RETENTION_DAYS", "90"))
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    deleted = (
        db.query(models.ErrorLog)
        .filter(models.ErrorLog.created_at < cutoff)
        .delete(synchronize_session=False)
    )
    db.commit()
    return deleted


def retention_loop() -> None:
    """تنظيف يومي للسجل القديم (يعمل في خيط خلفي مثل حلقة النسخ التلقائية)."""
    import time as _time

    from .database import SessionLocal

    while True:
        try:
            db = SessionLocal()
            try:
                deleted = purge_old_errors(db)
                if deleted:
                    logging.getLogger("mozad.errors").info("errorlog retention: purged %s rows", deleted)
            finally:
                db.close()
        except Exception as exc:  # noqa: BLE001 — الخيط لا يموت
            logging.getLogger("mozad.errors").error("errorlog retention failed: %s", exc)
        _time.sleep(24 * 3600)
