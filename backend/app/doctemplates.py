"""نماذج المستندات: الأنواع المعروفة + آلية الحل لكل مستخدم عند توليد PDF.

أولوية الحل: تفضيل المستخدم ← افتراضي الشركة ← لا شيء (الشكل المدمج الكلاسيكي).
المصير _render_invoice_pdf يقرأ doc["template"] ويتصرف وفقه — بلا نموذج يتجاهل تمامًا.
"""
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from . import models

#: أنواع المستندات المدعومة — مفتاح ثابت + عنوان عربي (للواجهة والتحقق)
DOC_TYPES: Dict[str, str] = {
    "sales_invoice": "فاتورة بيع",
    "sales_quotation": "عرض سعر",
    "purchase_invoice": "فاتورة مشتريات",
    "sales_return": "فاتورة مرتجع مبيعات",
    "purchase_return": "فاتورة مرتجع مشتريات",
    "transfer": "التحويل المخزني",
}

LAYOUTS: Dict[str, str] = {
    "classic": "كلاسيكي رسمي — ترويسة كاملة وجداول بإطارات وخانات توقيع",
    "modern": "حديث ملون — شريط بلون الهوية وجداول نظيفة وإجمالي بارز",
    "compact": "مصغر اقتصادي — خطوط أصغر وصفوف مضغوطة للطباعة الكثيرة",
}

# ---- الأشكال الجاهزة: 4 نماذج لكل نوع مستند — تُزرع تلقائيًا لكل شركة عند الإقلاع
# (idempotent: نوع له نماذج أصلًا لا يُمس — إعدادات المستخدم مقدسة)
_INVOICE_PRESETS = [
    {"name": "كلاسيكي رسمي", "layout": "classic", "config": {"show_signature": True, "footer_note": "شكرًا لتعاملكم معنا", "accent": None}},
    {"name": "حديث أزرق", "layout": "modern", "config": {"accent": "#1f6feb", "header_note": None, "footer_note": None}},
    {"name": "حديث أخضر — مدقّق", "layout": "modern", "config": {"accent": "#15803d", "header_note": None, "footer_note": "تمت المراجعة والموافقة"}},
    {"name": "مصغر سريع", "layout": "compact", "config": {"accent": "#475569", "show_signature": False}},
]

_TRANSFER_PRESETS = [
    {"name": "كلاسيكي بتوقيعات", "layout": "classic", "config": {"show_signature": True, "accent": None}},
    {"name": "حديث أزرق", "layout": "modern", "config": {"accent": "#1f6feb", "header_note": None}},
    {"name": "حديث عنابي — معتمد", "layout": "modern", "config": {"accent": "#9f1239", "header_note": "أمر تحويل مخزني معتمد"}},
    {"name": "مصغر سريع", "layout": "compact", "config": {"accent": "#475569", "show_signature": False}},
]

PRESET_TEMPLATES: Dict[str, list] = {
    "sales_invoice": _INVOICE_PRESETS,
    "sales_quotation": _INVOICE_PRESETS,
    "purchase_invoice": _INVOICE_PRESETS,
    "sales_return": _INVOICE_PRESETS,
    "purchase_return": _INVOICE_PRESETS,
    "transfer": _TRANSFER_PRESETS,
}


def seed_default_templates(db: Session, company_id: int) -> int:
    """زرع الأشكال الجاهزة الأربعة لكل نوع مستند لشركة ما — لمرة واحدة (idempotent):
    النوع الذي يملك أي نموذج أصلًا يُتخطى احترامًا لإعدادات المستخدم."""
    created = 0
    for doc_type, presets in PRESET_TEMPLATES.items():
        exists = db.query(models.DocTemplate).filter_by(company_id=company_id, doc_type=doc_type).first()
        if exists is not None:
            continue
        for idx, preset in enumerate(presets):
            db.add(
                models.DocTemplate(
                    company_id=company_id,
                    doc_type=doc_type,
                    name=preset["name"],
                    layout=preset["layout"],
                    config=preset["config"],
                    is_default=(idx == 0),  # الأول من كل نوع = افتراضي الشركة (نفس الشكل المدمج سابقًا)
                )
            )
            created += 1
    db.commit()
    return created


def seed_all_companies(db: Session) -> int:
    """زرع الأشكال الجاهزة لكل الشركات القائمة (يُستدعى عند إقلاع الخادم)."""
    total = 0
    for c in db.query(models.Company).all():
        total += seed_default_templates(db, c.id)
    return total

_ALLOWED_LAYOUTS = set(LAYOUTS)


def validate_template_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """تحقق صارم لمدخلات النموذج: النوع والشكل من القوائم المعروفة + config نظيف."""
    doc_type = str(payload.get("doc_type") or "")
    if doc_type not in DOC_TYPES:
        raise ValueError(f"نوع مستند غير معلن: {doc_type}")
    name = str(payload.get("name") or "").strip()
    if not name:
        raise ValueError("اسم النموذج مطلوب")
    layout = str(payload.get("layout") or "classic")
    if layout not in _ALLOWED_LAYOUTS:
        raise ValueError(f"شكل غير معلن: {layout}")
    raw_cfg = payload.get("config") or {}
    if not isinstance(raw_cfg, dict):
        raise ValueError("config يجب أن يكون كائنًا")
    cfg = {
        "header_note": str(raw_cfg.get("header_note") or "")[:300] or None,
        "footer_note": str(raw_cfg.get("footer_note") or "")[:300] or None,
        "show_signature": bool(raw_cfg.get("show_signature", False)),
        "accent": str(raw_cfg.get("accent") or "")[:9] or None,
    }
    if cfg["accent"] is not None and not _is_hex_color(cfg["accent"]):
        raise ValueError("لون الهوية يجب أن يكون بصيغة #RRGGBB")
    return {"doc_type": doc_type, "name": name, "layout": layout, "config": cfg}


def _is_hex_color(value: str) -> bool:
    v = value.strip()
    return len(v) == 7 and v.startswith("#") and all(ch in "0123456789abcdefABCDEF" for ch in v[1:])


def template_config(t: "models.DocTemplate") -> Dict[str, Any]:
    """config النموذج + الشكل — هذا ما يُحقن في doc["template"] للمصير."""
    return {
        "layout": t.layout,
        **(t.config or {}),
        "_name": t.name,
    }


def resolve_template(db: Session, company_id: Optional[int], user: Optional[models.User], doc_type: str) -> Optional[Dict[str, Any]]:
    """حل النموذج الفعال لمستخدم/نوع: تفضيله ← افتراضي الشركة ← لا شيء."""
    if company_id is None or doc_type not in DOC_TYPES:
        return None
    if user is not None:
        pref = (
            db.query(models.UserDocTemplate)
            .filter_by(user_id=user.id, doc_type=doc_type, company_id=company_id)
            .first()
        )
        if pref is not None:
            t = db.get(models.DocTemplate, pref.template_id)
            if t is not None and t.company_id == company_id and t.doc_type == doc_type:
                return template_config(t)
    default = (
        db.query(models.DocTemplate)
        .filter_by(company_id=company_id, doc_type=doc_type, is_default=True)
        .first()
    )
    if default is not None:
        return template_config(default)
    return None
