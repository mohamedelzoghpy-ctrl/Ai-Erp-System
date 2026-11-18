"""قنوات التنبيهات الخارجية: Webhook عام أو بوت Telegram لكل شركة.

الفكرة: جرس النظام يكفي من داخل التطبيق، لكن المدير لا يفتح النظام كل ساعة.
هذه الوحدة تُخرج الملخص التشغيلي اليومي والتنبيهات الفورية إلى Slack/Teams/أي
نظام عبر Webhook، أو إلى Telegram — بلا مكتبات إضافية (urllib من المكتبة القياسية).

مبادئ التصميم:
- **لا تُسقط العمل أبدًا**: أي فشل شبكة/HTTP يُسجَّل في last_error ويُستأنف.
- **توقيع اختياري**: webhook مع secret يُرسل الترويسة
  `X-ERP-Signature: sha256=<hmac>` على نفس بايتات الحِمل، فيتحقق المستقبل.
- **الأمان**: التوكن/السر لا يظهر في الردود (يُقنَّع في الراوتر) ولا في السجلات.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from . import models

logger = logging.getLogger("erp.channels")

TIMEOUT_SECONDS = 5
MAX_ERROR = 300
# إخفاقات متتالية قبل إنذار الإدارة (تعطّل حقيقي لا تعثّر عابر)
FAIL_ALERT_AFTER = 3

# نوع الحدث → هل تريده القناة؟ (test دائمًا يُرسل عند الطلب المباشر)
_EVENT_FLAGS = {"digest": "on_digest", "alert": "on_alerts"}


def _sent_at() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _post_json(url: str, body: bytes, headers: Optional[dict] = None) -> None:
    """POST خام — يرفع الاستثناء لأعلى ليُسجَّل في القناة (لا يُسجَّل السر)."""
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "MOZAD-ERP/1.0", **(headers or {})},
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
        resp.read(300)


def _telegram_url(token: str) -> str:
    return f"https://api.telegram.org/bot{token.strip()}/sendMessage"


def deliver(db: Session, channel: "models.NotificationChannel", event: str, title: str, body: str,
            company_id: Optional[int] = None) -> dict:
    """إرسال حدث واحد إلى قناة واحدة + تسجيل النتيجة على الصف (بلا commit).

    يعيد {"ok": bool, "status": "ok"|"fail", "error": str|None}.
    """
    error: Optional[str] = None
    try:
        if channel.kind == "telegram":
            payload = {"chat_id": channel.chat_id or "", "text": f"{title}\n\n{body}".strip()[:4000],
                       "disable_web_page_preview": True}
            _post_json(_telegram_url(channel.url), json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        else:
            payload = {
                "event": event,
                "title": title,
                "body": body,
                "company_id": company_id if company_id is not None else getattr(channel, "company_id", None),
                "sent_at": _sent_at(),
            }
            raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
            headers = {}
            if channel.secret:
                digest = hmac.new(channel.secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
                headers["X-ERP-Signature"] = f"sha256={digest}"
            _post_json(channel.url, raw, headers)
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read(MAX_ERROR).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 — قراءة جسم الخطأ قد تفشل
            detail = ""
        error = f"HTTP {exc.code}: {detail}".strip()[:MAX_ERROR]
    except Exception as exc:  # noqa: BLE001 — الشبكة لا تُسقط الدورة
        error = f"{type(exc).__name__}: {exc}"[:MAX_ERROR]

    channel.last_status = "fail" if error else "ok"
    channel.last_error = error
    channel.last_sent_at = datetime.now(timezone.utc)
    if error:
        channel.consecutive_failures = int(channel.consecutive_failures or 0) + 1
        logger.warning("notification channel %s failed (%s): %s", channel.id, channel.consecutive_failures, error)
        if channel.consecutive_failures == FAIL_ALERT_AFTER:
            _notify_admins(
                db, channel, f"⚠️ قناة التنبيهات متعطلة: {channel.name}",
                f"فشل الإرسال {FAIL_ALERT_AFTER} مرات متتالية. آخر خطأ: {error}\n"
                f"افتح صفحة الإشعارات ← قنوات التنبيهات وجرّب القناة أو عدّل الإعداد.",
            )
    else:
        was_down = int(channel.consecutive_failures or 0) >= FAIL_ALERT_AFTER
        channel.consecutive_failures = 0
        if was_down:
            _notify_admins(
                db, channel, f"✅ عادت قناة التنبيهات للعمل: {channel.name}",
                "نجح الإرسال بعد تعطّل — لا حاجة لتدخل. (هذه آخر رسالة إنذار لهذه القناة.)",
            )
    return {"ok": not error, "status": channel.last_status, "error": error}


def _notify_admins(db: Session, channel: "models.NotificationChannel", title: str, body: str) -> None:
    """إشعار داخلي لمديري الشركة بحدث صحة القناة — لا يفشل الإرسال إن فشل الإشعار."""
    try:
        from .notifications import notify_managers
        previous = db.info.get("company_id")
        db.info["company_id"] = channel.company_id
        try:
            notify_managers(db, kind="alert", title=title, body=body, ref=f"channel:{channel.id}", link="/notifications")
        finally:
            db.info["company_id"] = previous
    except Exception as exc:  # noqa: BLE001 — إشعار الصحة إضافة، ليست مسارًا حرجًا
        logger.warning("channel health notification failed: %s", exc)


def dispatch(db: Session, event: str, title: str, body: str, company_id: Optional[int] = None) -> int:
    """إرسال حدث (digest/alert) إلى كل قنوات الشركة المفعلة المهتمة به.

    يعيد عدد القنوات التي نجح إرسالها. أي خطأ في قناة لا يمنع البقية.
    """
    if event not in _EVENT_FLAGS:
        return 0
    cid = company_id if company_id is not None else db.info.get("company_id")
    if cid is None:
        return 0
    flag = _EVENT_FLAGS[event]
    rows = (
        db.query(models.NotificationChannel)
        .filter(
            models.NotificationChannel.company_id == cid,
            models.NotificationChannel.enabled.is_(True),
            getattr(models.NotificationChannel, flag).is_(True),
        )
        .all()
    )
    sent = 0
    for ch in rows:
        if deliver(db, ch, event, title, body, cid)["ok"]:
            sent += 1
    return sent


def test_channel(db: Session, channel: "models.NotificationChannel") -> dict:
    """زر «إرسال تجربة» في شاشة الإعداد — يرسل حدث test مباشرة بغض النظر عن التفعيل."""
    return deliver(db, channel, "test", "✅ تجربة قناة التنبيهات — MOZAD ERP",
                   "إن وصلتك هذه الرسالة فالقناة تعمل. ستصل هنا الملخص اليومي والتنبيهات الفورية حسب الإعداد.",
                   channel.company_id)
