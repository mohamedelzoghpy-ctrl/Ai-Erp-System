"""نماذج المستندات: إنشاء/تعديل/حذف الأشكال الجاهزة + الربط بالمستخدمين + الحل الفعال."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from .. import doctemplates, models
from ..database import get_db
from ..deps import get_current_user, require_manager
from ..errorlog import sanitize_body  # noqa: F401 (متاح للتوسعة)
from ..pagination import paginate

router = APIRouter(prefix="/doc-templates", tags=["doc-templates"])


def _tpl_or_404(db: Session, template_id: int, company_id: Optional[int]) -> models.DocTemplate:
    t = db.get(models.DocTemplate, template_id)
    if t is None or (company_id is not None and t.company_id != company_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Doc template {template_id} not found")
    return t


def _out(t: models.DocTemplate) -> dict:
    return {
        "id": t.id,
        "doc_type": t.doc_type,
        "name": t.name,
        "layout": t.layout,
        "config": t.config or {},
        "is_default": t.is_default,
        "created_at": t.created_at,
    }


@router.get("/types")
def doc_types(_: models.User = Depends(get_current_user)):
    """الأنواع والأشكال المعروفة — للقوائم في الواجهة."""
    return {"doc_types": doctemplates.DOC_TYPES, "layouts": doctemplates.LAYOUTS}


@router.get("/resolve")
def resolve_for_me(
    doc_type: str = Query(...),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """النموذج الفعال للمستخدم الحالي ونوع معين — تفضيله ← افتراضي الشركة ← الشكل المدمج."""
    cfg = doctemplates.resolve_template(db, db.info.get("company_id"), user, doc_type)
    if cfg is None:
        cfg = {"layout": "classic", "_name": "المدمج"}
    return cfg


@router.get("/assignments")
def list_assignments(
    doc_type: str = Query(...),
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    """ربطات المستخدمين لنوع مستند: [(user_id, username, template_id|null)]."""
    company_id = db.info.get("company_id")
    users = (
        db.query(models.User)
        .join(models.UserCompanyMembership)
        .filter(
            # الانتماء بالعضوية (كما في قائمة المستخدمين) — active_company_id يُضبط عند
            # أول دخول فقط فاستبعاده يُسقط الموظفين الذين لم يسجلوا بعد
            models.UserCompanyMembership.company_id == company_id,
            models.User.is_active.is_(True),
            # مدير النظام ليس مستخدم قوالب — يطبع بافتراضي الشركة دائمًا
            models.User.is_platform_admin.is_(False),
        )
        .order_by(models.User.id)
        .all()
    )
    prefs = {
        p.user_id: p.template_id
        for p in db.query(models.UserDocTemplate)
        .filter_by(company_id=company_id, doc_type=doc_type)
        .all()
    }
    templates = (
        db.query(models.DocTemplate)
        .filter_by(company_id=company_id, doc_type=doc_type)
        .all()
    )
    valid_ids = {t.id for t in templates}
    return [
        {
            "user_id": u.id,
            "username": u.username,
            "full_name": getattr(u, "full_name", None),
            "template_id": prefs.get(u.id) if prefs.get(u.id) in valid_ids else None,
        }
        for u in users
    ]


@router.put("/assignments")
def set_assignment(
    payload: dict,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """ربط مستخدم بنموذج لنوع معين — template_id=null يفك الربط (يرجع لافتراضي الشركة)."""
    company_id = db.info.get("company_id")
    try:
        target_user_id = int(payload.get("user_id"))
        doc_type = str(payload.get("doc_type") or "")
        template_id = payload.get("template_id")
        template_id = int(template_id) if template_id not in (None, "", 0) else None
    except (TypeError, ValueError):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "مدخلات الربط غير صالحة")
    if doc_type not in doctemplates.DOC_TYPES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"نوع مستند غير معلن: {doc_type}")

    target = db.get(models.User, target_user_id)
    if target is None or target.active_company_id != company_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "المستخدم غير موجود في هذه الشركة")

    if template_id is not None:
        t = _tpl_or_404(db, template_id, company_id)
        if t.doc_type != doc_type:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "النموذج لا يطابق نوع المستند")

    pref = (
        db.query(models.UserDocTemplate)
        .filter_by(user_id=target_user_id, doc_type=doc_type, company_id=company_id)
        .first()
    )
    if template_id is None:
        if pref is not None:
            db.delete(pref)
        db.commit()
        return {"ok": True, "template_id": None}
    if pref is None:
        pref = models.UserDocTemplate(user_id=target_user_id, doc_type=doc_type, template_id=template_id, company_id=company_id)
        db.add(pref)
    else:
        pref.template_id = template_id
    db.commit()
    return {"ok": True, "template_id": template_id}


@router.get("/preview")
def preview_template(
    doc_type: str = Query(...),
    layout: str = Query("classic", pattern="^(classic|modern|compact)$"),
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    """معاينة حية: PDF بعينات بيانات وفق الشكل المطلوب — نفس المصير المستخدم فعليًا."""
    sample = _sample_doc(doc_type, layout)
    return Response(
        content=doctemplates_pdf(sample),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="preview-{doc_type}-{layout}.pdf"'},
    )


def doctemplates_pdf(doc: dict) -> bytes:
    from .. import exports

    return exports.build_document_pdf(doc)


def _sample_doc(doc_type: str, layout: str) -> dict:
    """مستند عينة للمعاينة — نفس مفاتيح المستندات الحقيقية."""
    from datetime import datetime, timezone

    from ..exports import CONTENT_W

    def widths(*fractions: float):
        """حوّل نسبًا لعرض مطلق يملأ الصفحة بالضبط (شرط المصير)."""
        total = sum(fractions)
        vals = [CONTENT_W * f / total for f in fractions]
        # تصحيح التقريب على آخر عمود
        vals[-1] += CONTENT_W - sum(vals)
        return vals

    inv_w = widths(0.34, 0.12, 0.18, 0.18, 0.18)
    tr_w = widths(0.5, 0.25, 0.25)

    base = {
        "screen_title": doctemplates.DOC_TYPES.get(doc_type, "مستند"),
        "number_line_rtl": "رقم المستند:",
        "number_line_ltr": "SAMPLE-1",
        "title_number": "#1",
        "date": datetime.now(timezone.utc),
        "template": {"layout": layout, "_name": "preview"},
        "meta_right": [("اسم العميل", "عميل المعاينة"), ("اسم المخزن", "مخزن المعاينة")],
        "meta_left": [("الحالة", "مؤكد"), ("طريقة السداد", "نقدي")],
        "columns": [
            ("الصنف", inv_w[0], "r"),
            ("الكمية", inv_w[1], "c"),
            ("سعر الوحدة", inv_w[2], "c"),
            ("الإجمالي", inv_w[3], "c"),
            ("ملاحظة", inv_w[4], "c"),
        ],
        "rows": [
            {"name": "صنف تجريبي أول — لمعاينة الشكل والالتفاف على سطرين", "cells": ["2", "150.00", "300.00", ""]},
            {"name": "صنف تجريبي ثانٍ", "cells": ["1", "75.50", "75.50", "عرض خاص"]},
        ],
        "summary_blocks": [("الإجمالي", 375.5, True), ("الخصم", 0, False), ("الصافي", 375.5, True)],
        "payment_line": "سُدد نقدًا بالكامل",
        "notes": "هذه معاينة لنموذج الطباعة — الأرقام والبيانات وهمية بالكامل.",
        "signature_lines": (["المستلم", "المسلّم"] if doc_type == "transfer" else []),
    }
    if doc_type == "transfer":
        base["meta_right"] = [("من مخزن", "المخزن الرئيسي"), ("إلى مخزن", "فرع المعاينة")]
        base["meta_left"] = [("الحالة", "مكتمل")]
        base["columns"] = [("الصنف", tr_w[0], "r"), ("الكمية", tr_w[1], "c"), ("الوحدة", tr_w[2], "c")]
        base["rows"] = [
            {"name": "صنف تجريبي أول — لمعاينة الشكل", "cells": ["10", "قطعة"]},
            {"name": "صنف تجريبي ثانٍ", "cells": ["5", "علبة"]},
        ]
        base["summary_blocks"] = []
        base["payment_line"] = None
    if doc_type == "sales_quotation":
        base["screen_title"] = "بيان أسعار"
    return base


@router.get("")
def list_templates(
    response: Response,
    doc_type: Optional[str] = Query(None),
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    q = db.query(models.DocTemplate)
    if doc_type:
        q = q.filter_by(doc_type=doc_type)
    rows = paginate(q, response, skip, limit, models.DocTemplate.doc_type.asc(), models.DocTemplate.id.desc())
    return [_out(t) for t in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_template(
    payload: dict,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    company_id = db.info.get("company_id")
    try:
        clean = doctemplates.validate_template_payload(payload)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))
    t = models.DocTemplate(
        company_id=company_id,
        created_by=user.id,
        is_default=False,
        **clean,
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return _out(t)


@router.patch("/{template_id}")
def update_template(
    template_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    t = _tpl_or_404(db, template_id, db.info.get("company_id"))
    merged = {
        "doc_type": t.doc_type,
        "name": payload.get("name", t.name),
        "layout": payload.get("layout", t.layout),
        "config": {**(t.config or {}), **(payload.get("config") or {})},
    }
    try:
        clean = doctemplates.validate_template_payload(merged)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))
    t.name = clean["name"]
    t.layout = clean["layout"]
    t.config = clean["config"]
    db.commit()
    db.refresh(t)
    return _out(t)


@router.post("/{template_id}/set-default")
def set_default(
    template_id: int,
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    company_id = db.info.get("company_id")
    t = _tpl_or_404(db, template_id, company_id)
    # افتراضي واحد لكل (شركة، نوع): يُزال من الآخرين أولًا
    others = db.query(models.DocTemplate).filter_by(company_id=company_id, doc_type=t.doc_type, is_default=True).all()
    for o in others:
        if o.id != t.id:
            o.is_default = False
    t.is_default = True
    db.commit()
    return {"ok": True, "template_id": t.id}


@router.delete("/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_template(
    template_id: int,
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    company_id = db.info.get("company_id")
    t = _tpl_or_404(db, template_id, company_id)
    # الربطات المرتبطة تُفك أولًا (CASCADE يغطيها لكن نصفي للتوضيح)
    db.query(models.UserDocTemplate).filter_by(template_id=t.id, company_id=company_id).delete(synchronize_session=False)
    db.delete(t)
    db.commit()
    return None
