"""محرك الصلاحيات — الحساب الفعلي، البوابة المركزية، وأقنعة الحقول."""

from __future__ import annotations

from contextvars import ContextVar
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Optional, Set

from fastapi import Depends, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from .catalog import BASELINE_PERMISSIONS
from ..database import get_db
from ..deps import get_current_user, user_role
from .rules import PUBLIC_ENDPOINTS, SELF_ENDPOINTS, is_self_route, match_rule

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)

# ---------------------------------------------------------------------------
# 3) الحساب الفعلي للصلاحيات
# ---------------------------------------------------------------------------

def effective_permissions(db: Session, user, company_id: Optional[int] = None) -> Set[str]:
    """مجموعة الصلاحيات الفعلية للمستخدم في شركة معينة.

    admin/manager/platform-admin → {"*"} (تجاوز كامل — سلوك محفوظ).
    staff → baseline ∪ أقسامه المسندة (اتحاد كل الأقسام) ∪ منوحات − سحبات.
    تُستدعى بعد get_current_user (تضبط db.info) أو بمعرّف شركة صريح (switch-company).
    """
    if company_id is None:
        company_id = db.info.get("company_id")
    role = user_role(user)
    if user.is_platform_admin or role in ("admin", "manager"):
        return {"*"}
    if company_id is None:
        return set(BASELINE_PERMISSIONS)

    # استعلامات صريحة بمعرّف الشركة — بغض النظر عن نطاق الجلسة الحالي.
    membership = db.execute(
        select(models.UserCompanyMembership)
        .where(
            models.UserCompanyMembership.user_id == user.id,
            models.UserCompanyMembership.company_id == company_id,
        )
        .execution_options(ignore_tenant_scope=True)
    ).scalar_one_or_none()

    perms: Set[str] = set(BASELINE_PERMISSIONS)
    # أقسام الصلاحيات: كل الأقسام المسندة (user_section_access) + الإسناد القديم
    # في membership.section_id (توافق مع ما سبق) — الصلاحية الفعلية اتحاد الجميع.
    section_ids: Set[int] = set()
    if membership is not None and membership.section_id:
        section_ids.add(membership.section_id)
    section_ids.update(
        db.execute(
            select(models.UserSectionAccess.section_id)
            .where(
                models.UserSectionAccess.user_id == user.id,
                models.UserSectionAccess.company_id == company_id,
            )
            .execution_options(ignore_tenant_scope=True)
        ).scalars()
    )
    if section_ids:
        codes = db.execute(
            select(models.Permission.code)
            .join(
                models.AccessSectionPermission,
                models.AccessSectionPermission.permission_id == models.Permission.id,
            )
            .where(models.AccessSectionPermission.section_id.in_(section_ids))
            .execution_options(ignore_tenant_scope=True)
        ).scalars().all()
        perms.update(codes)

    overrides = db.execute(
        select(models.UserPermissionOverride, models.Permission.code)
        .join(models.Permission, models.Permission.id == models.UserPermissionOverride.permission_id)
        .where(
            models.UserPermissionOverride.user_id == user.id,
            models.UserPermissionOverride.company_id == company_id,
        )
        .execution_options(ignore_tenant_scope=True)
    ).all()
    for _override, code in overrides:
        override = _override
        if override.effect == "grant":
            perms.add(code)
        else:  # deny — يغلب كل شيء
            perms.discard(code)
    return perms


def user_has_permission(perms: Set[str], *needed: str) -> bool:
    """any-of: تكفي صلاحية واحدة من المطلوب. {"*"} يتجاوز الكل."""
    if "*" in perms:
        return True
    return any(p in perms for p in needed)


def denied_nav_sections(db: Session, user, company_id: Optional[int] = None) -> List[str]:
    """مفاتيح أقسام القائمة الجانبية المخفية على المستخدم بسحب (deny) صريح.

    الافتراضي: ظاهر كما كان دائمًا — لا شيء مخفي. السحب الفردي لكود
    ``nav.<section>.view`` (من شاشة الصلاحيات → سحب) يخفي القسم كاملاً
    حتى لو كانت للمستخدم صلاحيات عناصر داخله. المديرون ({"*"}) لا يتأثرون —
    سلوك محفوظ: السحوبات لا تنطبق عليهم أصلًا في effective_permissions.
    """
    from .catalog import NAV_SECTION_VISIBILITY

    if company_id is None:
        company_id = db.info.get("company_id")
    if user.is_platform_admin or user_role(user) in ("admin", "manager"):
        return []
    if company_id is None:
        return []
    codes_to_key = {code: key for key, code in NAV_SECTION_VISIBILITY.items()}
    # سحوبات المستخدم المنطبقة في هذه الشركة (بلا شروط مقارنة صريحة — filter_by).
    denied_rows = db.query(models.UserPermissionOverride).filter_by(
        user_id=user.id,
        company_id=company_id,
        effect="deny",
    ).all()
    if not denied_rows:
        return []
    denied_ids: set = {int(row.permission_id) for row in denied_rows}
    # أكواد وحدة nav من الكتالوج المبذور — التقاطع مع السحوبات يتم في الذاكرة.
    nav_rows = db.query(models.Permission).filter_by(module="nav").all()
    hidden: set = set()
    for row in nav_rows:
        key = codes_to_key.get(row.code)
        if key is not None and row.id in denied_ids:
            hidden.add(key)
    return sorted(hidden)


current_permissions: ContextVar[Optional[Set[str]]] = ContextVar("current_permissions", default=None)


def _is_quantity_field(field: str) -> bool:
    normalized = field.lower()
    if normalized in {"counted_qty", "system_qty", "stocktake_quantity", "change", "min_qty"}:
        return False  # حقول الجرد/التسوية ذات الإشارة قد تقبل أجزاء وحدات حسب طبيعة الصنف
    return (
        "quantity" in normalized
        or "qty" in normalized.split("_")
        or normalized.startswith("qty_")
        or normalized in {"reorder_level", "min_level", "max_level"}
    )


def _fractional_quantity(value, field: str) -> bool:
    if not _is_quantity_field(field) or value is None or isinstance(value, bool):
        return False
    try:
        return Decimal(str(value)) % 1 != 0
    except (InvalidOperation, ValueError, TypeError):
        return False


def _find_fractional_quantity(data, path: str = "") -> Optional[str]:
    if isinstance(data, dict):
        for key, value in data.items():
            field = str(key)
            found = _find_fractional_quantity(value, f"{path}.{field}" if path else field)
            if found:
                return found
            if _fractional_quantity(value, field):
                return f"{path}.{field}" if path else field
    elif isinstance(data, list):
        for index, value in enumerate(data):
            found = _find_fractional_quantity(value, f"{path}[{index}]")
            if found:
                return found
    return None


async def _reject_fractional_quantities(request: Request) -> None:
    """When enabled, reject fractional operational quantities at the API boundary.

    Signed stocktake counts/adjustments and money/price fields are intentionally excluded.
    """
    if request.method.upper() in ("GET", "HEAD", "OPTIONS"):
        return
    if request.headers.get("content-type", "").lower().startswith("application/json"):
        try:
            body = await request.body()
            payload = __import__("json").loads(body) if body else None
        except (ValueError, UnicodeDecodeError):
            payload = None
        field = _find_fractional_quantity(payload)
        if field:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"الكمية يجب أن تكون عددًا صحيحًا عند تفعيل صلاحية منع الكسور ({field})",
            )
    for key, value in request.query_params.multi_items():
        if _fractional_quantity(value, key):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"الكمية يجب أن تكون عددًا صحيحًا عند تفعيل صلاحية منع الكسور ({key})",
            )


def can(*needed: str) -> bool:
    """فحص صلاحية داخل سياق الطلب الحالي (للأقنعة والمسلسلات)."""
    perms = current_permissions.get()
    if perms is None:
        return True  # خارج طلب (بذر/سكربتات) — لا إخفاء
    return user_has_permission(perms, *needed)


# ---------------------------------------------------------------------------
# 4) البوابة المركزية — تُركّب كـ dependency عام على مستوى التطبيق
# ---------------------------------------------------------------------------

def _gate_core(
    request: Request,
    method: str,
    path: str,
    token: Optional[str],
    db: Session,
    image_token: Optional[str] = None,
):
    """كل أعمال البوابة التي تلمس قاعدة البيانات — تُنفَّذ في threadpool وليس على حلقة الأحداث.

    إصلاح تجميد 2026-11-27: تشغيل استعلامات المصادقة على حلقة الأحداث كان يجمّد الخدمة كلها
    عند نفاد الـ pool (الانتظار على اللوب يمنع الـ teardown من إعادة الاتصالات — Deadlock ذاتي).
    يعيد (user, rule, perms) — والقيمة None للقاعدة تعني مسار ذاتي يمر بمصادقة فقط.
    """
    if image_token is not None:
        # توكن صور (typ=image, قصير العمر) من itok — لا يصلح جلسة كاملة، ولا يُقبل
        # بالترويسة (deps يرفضه)؛ هنا يُحلّ إلى ادعاءات ثم يُكمل مسار get_current_user العادي.
        from ..security import decode_image_token

        claims = decode_image_token(image_token)
        if claims is None:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "توكن الصور غير صالح أو منتهي",
                headers={"WWW-Authenticate": "Bearer"},
            )
        request.state._image_token_claims = claims
        user = get_current_user(request, token_header=None, db=db)
    else:
        user = get_current_user(request, token_header=token, db=db)  # يرفع 401/403 ويضبط db.info ويخزن في request.state

    if (method, path) in SELF_ENDPOINTS or is_self_route(method, path):
        return user, None, None

    if not user.is_platform_admin:
        _company_id = db.info.get("company_id")
        if _company_id is not None:
            _company = db.get(models.Company, _company_id)
            if _company is not None and _company.license_until is not None:
                from ..exports import LOCAL_TZ  # توقيت العمل المحلي — الاستحقاق تقويمي محلي لا UTC
                _today = datetime.now(LOCAL_TZ).date()
                if _today > _company.license_until:
                    # حظر يشمل كل مستخدمي الشركة حتى أدمنها — المالك (platform admin) فقط يتجاوز
                    # للتجديد بكلمة السر المحفوظة
                    raise HTTPException(
                        status.HTTP_403_FORBIDDEN,
                        f"انتهت رخصة استخدام البرنامج بتاريخ {_company.license_until.isoformat()} — يرجى التواصل مع مزوّد البرنامج للتجديد",
                    )

    rule = match_rule(method, path)
    if rule is None:
        # فشل مغلق: مسار API حقيقي بلا قاعدة — تكتشفه اختبارات التغطية أيضاً.
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Route {method} {path} is not covered by any permission rule",
        )

    if db.info.get("accounting_read_only") and method not in ("GET", "HEAD", "OPTIONS"):
        scoped_permissions = (*rule.perms, *rule.perms_all)
        if any(code.startswith(("accounting.", "admin.audit.")) for code in scoped_permissions):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "هذا الحساب للقراءة فقط في المحاسبة والتدقيق",
            )

    perms = effective_permissions(db, user)
    return user, rule, perms


async def permission_gate(
    request: Request,
    token: Optional[str] = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> None:
    """يُطبَّق على كل مسار: المصادقة أولاً ثم صلاحية المسار المعلنة.

    - المسارات العامة: تمر بلا فحص.
    - مسارات الذات (me/switch-company): مصادقة فقط.
    - أي مسار حقيقي آخر بلا قاعدة معلنة → 403 (فشل مغلق — والتغطية مُتحقق منها باختبار CI).
    """
    path = request.url.path
    method = request.method.upper()

    # مسارات التوثيق والوثائق التفاعلية ليست API عملاً.
    if path in ("/docs", "/redoc", "/openapi.json", "/favicon.ico", "/metrics") or path.startswith(("/docs/",)):
        return
    if (method, path) in PUBLIC_ENDPOINTS:
        return

    # وسوم <img> لا ترسل ترويسات — توكن صور مخصص قصير العمر (typ=image) في
    # `itok` فقط لطلبات GET على مسارات الصور. توكن الجلسة الكامل لا يُقبل من
    # الاستعلام إطلاقاً — كان يُسجَّل كاملاً في سجلات nginx/البروكسي (ملاحظة مراجعة 2026-11-29).
    image_token = (
        request.query_params.get("itok") if method == "GET" and path.endswith("/image") else None
    )

    # أعمال DB كاملة داخل threadpool — حلقة الأحداث لا تنتظر الاتصالات أبدًا (إصلاح تجميد 2026-11-27)
    user, rule, perms = await run_in_threadpool(_gate_core, request, method, path, token, db, image_token)

    if rule is None:
        return  # مسار ذاتي — مصادقة فقط

    request.state.permissions = perms
    # ContextVar يجب أن يُضبط على سياق اللوب (وليس داخل الـ thread) حتى يراه الهاندلر المتزامن
    current_permissions.set(perms)
    if rule.perms_all:
        allowed = "*" in perms or all(code in perms for code in rule.perms_all)
    else:
        allowed = user_has_permission(perms, *rule.perms)
    if not allowed:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "ليس لديك صلاحية للقيام بهذا الإجراء" if perms else "No permission",
        )
    # منع الكسور: صلاحية صريحة فقط — الـ wildcard * لا يفعّلها تلقائيًا (إصلاح 2026-11-27:
    # كان الأدمن ممنوعًا من الكسور العشرية رغم أنه لم يطلب هذا الوضع، وكان يكسر 6 اختبارات)
    if "inventory.product.integer_quantity" in perms:
        await _reject_fractional_quantities(request)


def require_permission(*needed: str):
    """Dependency اختياري على مستوى الراوتر (دفاع إضافي فوق البوابة المركزية)."""

    def checker(request: Request) -> None:
        perms = getattr(request.state, "permissions", None)
        if perms is None:
            return  # البوابة لم تشغّل (مسار عام) — الفحص على المسؤولية الأخرى
        if not user_has_permission(perms, *needed):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "No permission")

    return checker


# ---------------------------------------------------------------------------
# 5) أقنعة الحقول الحساسة — الحقل لا يُرسل أصلاً بلا الصلاحية
# ---------------------------------------------------------------------------

FIELD_MASKS: Dict[str, Dict[str, str]] = {
    "HrEmployee": {"basic_salary": "hr.employee.salary_view", "bank_account": "hr.employee.bank_view"},
    "HrContract": {"basic_salary": "hr.employee.salary_view"},
    "HrPayslip": {
        "base_salary": "hr.employee.salary_view",
        "absence_deduction": "hr.employee.salary_view",
        "total_earnings": "hr.employee.salary_view",
        "total_deductions": "hr.employee.salary_view",
        "net_pay": "hr.employee.salary_view",
    },
    "Product": {"cost_price": "inventory.product.cost_view"},
    "Customer": {"balance": "sales.customer.balance_view"},
    "Supplier": {"balance": "purchasing.supplier.price_view"},
}


def apply_field_masks(model_name: str, out) -> None:
    """يضبط الحقول الحساسة إلى None على كائن إخراج pydantic — وفق FIELD_MASKS (المصدر الوحيد)."""
    for field_name, code in FIELD_MASKS.get(model_name, {}).items():
        if not can(code):
            setattr(out, field_name, None)


def field_mask_validator(model_name: str, field_name: str):
    """يعيد دالة pydantic validator (mode=before) تُقنّع الحقل حسب FIELD_MASKS.

    الاستخدام في schemas.py:
        _mask = field_validator("cost_price", mode="before")(
            classmethod(field_mask_validator("Product", "cost_price"))
        )
    """
    code = FIELD_MASKS[model_name][field_name]

    def _validate(cls, v):
        return v if can(code) else None

    return classmethod(_validate)

