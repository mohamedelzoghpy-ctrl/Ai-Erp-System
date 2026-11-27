"""إعداد قنوات التنبيهات الخارجية (Webhook / Telegram) لكل شركة.

- القراءة: `admin.company.view` · التعديل والاختبار: `admin.company.update`.
- الأسرار (توكن البوت / secret التوقيع) تُقنَّع في كل الردود، وتُحفظ كما هي عند
  إعادة الإرسال بقيمة مقنّعة — فلا تُمحى بالخطأ عند تعديل الاسم أو التفعيل.
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import channels, models
from ..database import get_db
from ..deps import require_manager

router = APIRouter(prefix="/notification-channels", tags=["Notifications"])

MASK = "••••"


class ChannelIn(BaseModel):
    kind: str = Field(pattern="^(webhook|telegram)$")
    name: str = Field(min_length=1, max_length=100)
    url: str = Field(min_length=1, max_length=300)
    chat_id: Optional[str] = Field(default=None, max_length=80)
    secret: Optional[str] = Field(default=None, max_length=120)
    enabled: bool = True
    on_digest: bool = True
    on_alerts: bool = True


class ChannelPatch(BaseModel):
    kind: Optional[str] = Field(default=None, pattern="^(webhook|telegram)$")
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    url: Optional[str] = Field(default=None, min_length=1, max_length=300)
    chat_id: Optional[str] = Field(default=None, max_length=80)
    secret: Optional[str] = Field(default=None, max_length=120)
    enabled: Optional[bool] = None
    on_digest: Optional[bool] = None
    on_alerts: Optional[bool] = None


def _company(db: Session) -> int:
    cid = db.info.get("company_id")
    if cid is None:  # pragma: no cover — لا يحدث خلف المصادقة
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "لا شركة نشطة للجلسة")
    return cid


def _masked_url(ch: "models.NotificationChannel") -> str:
    """توكن البوت سرّ كامل: نُظهر آخر 4 خانات فقط. عنوان الويبهوك عام فيُعرض كاملًا."""
    if ch.kind == "telegram":
        token = ch.url or ""
        return f"{MASK}{token[-4:]}" if len(token) > 4 else MASK
    return ch.url


def _out(ch: "models.NotificationChannel") -> dict:
    return {
        "id": ch.id,
        "kind": ch.kind,
        "name": ch.name,
        "url": _masked_url(ch),
        "chat_id": ch.chat_id,
        "secret": MASK if ch.secret else None,
        "has_secret": bool(ch.secret),
        "enabled": bool(ch.enabled),
        "on_digest": bool(ch.on_digest),
        "on_alerts": bool(ch.on_alerts),
        "last_status": ch.last_status,
        "last_error": ch.last_error,
        "last_sent_at": ch.last_sent_at.isoformat() if ch.last_sent_at else None,
        "consecutive_failures": int(ch.consecutive_failures or 0),
        "created_at": ch.created_at.isoformat() if ch.created_at else None,
    }


def _validate(kind: str, url: str, chat_id: Optional[str]) -> None:
    if kind == "webhook":
        if not url.lower().startswith(("http://", "https://")):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "عنوان الويبهوك يجب أن يبدأ بـ http:// أو https://")
    elif kind == "telegram" and not (chat_id or "").strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "بوت Telegram يحتاج chat_id (معرّف المحادثة أو المجموعة)")


def _get(db: Session, channel_id: int) -> "models.NotificationChannel":
    ch = (
        db.query(models.NotificationChannel)
        .filter(models.NotificationChannel.id == channel_id, models.NotificationChannel.company_id == _company(db))
        .first()
    )
    if ch is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "القناة غير موجودة")
    return ch


@router.get("")
def list_channels(db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    """قنوات الشركة مع آخر حالة إرسال — بلا أي سر مكشوف."""
    rows = (
        db.query(models.NotificationChannel)
        .filter(models.NotificationChannel.company_id == _company(db))
        .order_by(models.NotificationChannel.id)
        .all()
    )
    return {"items": [_out(ch) for ch in rows], "count": len(rows)}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_channel(payload: ChannelIn, db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    """إضافة قناة: ويبهوك عام (مع توقيع اختياري) أو بوت Telegram."""
    cid = _company(db)
    _validate(payload.kind, payload.url, payload.chat_id)
    dup = (
        db.query(models.NotificationChannel.id)
        .filter(models.NotificationChannel.company_id == cid, models.NotificationChannel.name == payload.name.strip())
        .first()
    )
    if dup:
        raise HTTPException(status.HTTP_409_CONFLICT, "يوجد قناة بنفس الاسم — اختر اسمًا آخر")
    ch = models.NotificationChannel(
        company_id=cid, kind=payload.kind, name=payload.name.strip(), url=payload.url.strip(),
        chat_id=(payload.chat_id or "").strip() or None, secret=(payload.secret or "").strip() or None,
        enabled=payload.enabled, on_digest=payload.on_digest, on_alerts=payload.on_alerts,
    )
    db.add(ch)
    db.commit()
    db.refresh(ch)
    return _out(ch)


@router.put("/{channel_id}")
def update_channel(channel_id: int, payload: ChannelPatch, db: Session = Depends(get_db),
                   _: models.User = Depends(require_manager)):
    """تعديل قناة — القيم المقنّعة (••••) تُبقي السر/التوكن الحالي كما هو."""
    ch = _get(db, channel_id)
    data = payload.model_dump(exclude_unset=True)
    if data.get("url") is not None:
        raw = data["url"].strip()
        if raw.startswith(MASK):  # توكن مقنّع من الواجهة — أبقِ القديم
            data.pop("url")
        else:
            ch.url = raw
    if data.get("secret") is not None:
        raw = data["secret"].strip()
        if raw.startswith(MASK) or not raw:
            data.pop("secret")
        else:
            ch.secret = raw
    if data.get("chat_id") is not None:
        ch.chat_id = data["chat_id"].strip() or None
    for key in ("kind", "name", "enabled", "on_digest", "on_alerts"):
        if key in data and data[key] is not None:
            setattr(ch, key, data[key].strip() if key == "name" else data[key])
    _validate(ch.kind, ch.url, ch.chat_id)
    db.commit()
    db.refresh(ch)
    return _out(ch)


@router.delete("/{channel_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_channel(channel_id: int, db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    ch = _get(db, channel_id)
    db.delete(ch)
    db.commit()


@router.post("/{channel_id}/test")
def test_channel(channel_id: int, db: Session = Depends(get_db), _: models.User = Depends(require_manager)):
    """إرسال رسالة تجربة الآن — تظهر نتيجتها (نجاح/سبب الفشل) فورًا في الشاشة."""
    ch = _get(db, channel_id)
    result = channels.test_channel(db, ch)
    db.commit()
    return {**result, "channel": _out(ch)}
