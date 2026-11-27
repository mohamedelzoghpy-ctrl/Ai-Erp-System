"""Platform models: audit/error logs, doc templates, attachments, saved reports, alert rules and notifications."""

from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import relationship

from ..database import Base
from .common import TenantOwned


class AuditLog(TenantOwned, Base):
    """Who did what and when. Rows are only ever inserted, in the same transaction as the change they describe."""

    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    username = Column(String(60), nullable=True)  # snapshot, survives user changes
    action = Column(String(30), nullable=False, index=True)
    entity = Column(String(30), nullable=False, index=True)
    entity_id = Column(Integer, nullable=True)
    summary = Column(Text, nullable=True)


class DocTemplate(TenantOwned, Base):
    """نموذج طباعة مستند: شكل جاهز + إعدادات لكل نوع مستند (فاتورة بيع/مرتجعها/
    مشتريات/مرتجعها/تحويل مخزني/عرض سعر). is_default لكل (company, doc_type) واحد."""

    __tablename__ = "doc_templates"
    __table_args__ = (
        UniqueConstraint("company_id", "doc_type", "name", name="uq_doc_template_name"),
        Index("ix_doc_templates_company_type", "company_id", "doc_type"),
    )

    id = Column(Integer, primary_key=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    doc_type = Column(String(30), nullable=False, index=True)  # sales_invoice | sales_quotation | purchase_invoice | sales_return | purchase_return | transfer
    name = Column(String(100), nullable=False)
    layout = Column(String(20), nullable=False, default="classic", server_default="classic")  # classic | modern | compact
    config = Column(JSON, nullable=True)  # header_note, footer_note, show_signature, accent
    is_default = Column(Boolean, nullable=False, default=False, server_default="false", index=True)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class UserDocTemplate(TenantOwned, Base):
    """ربط مستخدم بنموذج مستند: تفضيل المستخدم لهذا النوع يتقدم على افتراضي الشركة."""

    __tablename__ = "user_doc_templates"
    __table_args__ = (
        UniqueConstraint("user_id", "doc_type", name="uq_user_doc_template"),
        Index("ix_user_doc_templates_company_type", "company_id", "doc_type"),
    )

    id = Column(Integer, primary_key=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    doc_type = Column(String(30), nullable=False, index=True)
    template_id = Column(Integer, ForeignKey("doc_templates.id", ondelete="CASCADE"), nullable=False)


class ErrorLog(Base):
    """سجل أخطاء دائم: كل خطأ (خلفي/فرونت/موبايل) بسياقه الكامل للتشخيص. يُدرج فقط.

    ليس TenantOwned: الخطأ قد يقع قبل حل الشركة (فشل مصادقة/تحقق) — company_id اختياري.
    fingerprint يجمع الأخطاء المتكررة المتشابهة (نفس النوع والمسار) لتحليل الأسباب.
    """

    __tablename__ = "error_logs"

    id = Column(Integer, primary_key=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
    level = Column(String(10), nullable=False, default="error", server_default="error", index=True)  # error | warning
    source = Column(String(10), nullable=False, default="backend", server_default="backend", index=True)  # backend | frontend | mobile
    kind = Column(String(30), nullable=False, default="unhandled", server_default="unhandled")  # http_4xx | http_5xx | validation | client_js | mobile_js
    path = Column(String(300), nullable=True)
    method = Column(String(10), nullable=True)
    status_code = Column(Integer, nullable=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="SET NULL"), nullable=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    username = Column(String(60), nullable=True)  # snapshot يبقى بعد حذف المستخدم
    exception_type = Column(String(120), nullable=True)
    message = Column(Text, nullable=True)
    traceback_text = Column("traceback", Text, nullable=True)
    request_body = Column(Text, nullable=True)  # مُعقّم (كلمات المرور والأسرار تُقنّع) ومقتطع
    user_agent = Column(String(300), nullable=True)
    request_id = Column(String(32), nullable=True, index=True)
    fingerprint = Column(String(32), nullable=False, index=True)


class Attachment(TenantOwned, Base):
    """مرفق (صورة فاتورة/شيك) على كيان محاسبي: payment / journal_entry / fixed_asset."""
    __tablename__ = "attachments"
    __table_args__ = (Index("ix_attachments_entity", "company_id", "entity_type", "entity_id"),)

    id = Column(Integer, primary_key=True, index=True)
    entity_type = Column(String(30), nullable=False)
    entity_id = Column(Integer, nullable=False)
    filename = Column(String(255), nullable=False)
    content_type = Column(String(100), nullable=False, default="application/octet-stream")
    size = Column(Integer, nullable=False, default=0)
    data = Column(LargeBinary, nullable=False)
    uploaded_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class SavedReport(TenantOwned, Base):
    """تقرير مخصص منشئ من المستخدم (منشئ التقارير): مصدر + تجميع + فلاتر محفوظة.

    يُشغَّل في أي وقت ويعيد توليد الصفوف من البيانات الحالية — يُصدَّر Excel/PDF
    مثل التقارير الجاهزة. فريد بالاسم لكل شركة."""

    __tablename__ = "saved_reports"
    __table_args__ = (UniqueConstraint("company_id", "name", name="uq_saved_report_company_name"),)

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    source = Column(String(20), nullable=False)   # sales | purchases | stock | journal
    group_by = Column(String(20), nullable=False)  # day | month | customer | product | rep | supplier | warehouse | account
    config = Column(JSON, nullable=False, default=dict, server_default="{}")  # date_from/date_to/limit/filters
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AlertRule(TenantOwned, Base):
    """قاعدة تنبيه آلي: تُقيَّم عند التشغيل وتحفظ نتيجة آخر تشغيل.

    الأنواع: credit_limit تجاوز حد ائتماني · low_stock مخزون تحت الحد ·
    overdue_invoice ديون متأخرة · stale_lead قائد راكد بلا متابعة ·
    followup_due متابعة CRM تجاوز موعدها."""

    __tablename__ = "alert_rules"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    kind = Column(String(30), nullable=False, index=True)
    config = Column(JSON, nullable=False, default=dict, server_default="{}")  # days/min_amount/warehouse_id
    active = Column(Boolean, nullable=False, default=True, server_default="true", index=True)
    last_fired_at = Column(DateTime(timezone=True), nullable=True)
    last_result = Column(JSON, nullable=True)  # آخر تقييم: عدد الإطلاقات وأبرز البنود
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class UserNotification(TenantOwned, Base):
    """صندوق إشعارات مستخدم داخل النظام (جرس الواجهة) — يُملأ من التنبيهات الآلية المجدولة
    واليدوية وغيرها من الأحداث. خاص بالمستخدم: يُقرأ ويُعلَّم مقروءًا من مسارات الذات."""

    __tablename__ = "user_notifications"
    __table_args__ = (Index("ix_user_notif_user_read", "company_id", "user_id", "read_at"),)

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(30), nullable=False, default="alert", server_default="alert")  # alert | general
    title = Column(String(150), nullable=False)
    body = Column(String(500), nullable=False)
    ref = Column(String(100), nullable=True)  # مرجع نصي اختياري (اسم القاعدة/العميل…)
    link = Column(String(200), nullable=True)  # مسار واجهة يُفتح عند نقر الإشعار (ربط الإشعار بصفحه)
    read_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class UserNotificationPref(TenantOwned, Base):
    """تفضيل إشعارات المستخدم: وجود الصف يعني النوع مُسكت (لن يصل له إشعار من هذا النوع)."""

    __tablename__ = "user_notification_prefs"
    __table_args__ = (UniqueConstraint("company_id", "user_id", "kind", name="uq_notif_pref_user_kind"),)

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(30), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class NotificationChannel(TenantOwned, Base):
    """قناة تنبيهات خارجية للشركة — تُخرج الملخص اليومي والتنبيهات من جرس النظام
    إلى Slack/Teams/أي Webhook عام أو بوت Telegram.

    - webhook: `url` عنوان الاستقبال (http/https)، و`secret` اختياري يوقّع الحِمل
      بـHMAC-SHA256 في ترويسة X-ERP-Signature (sha256=…) ليتحقق منه المستقبل.
    - telegram: `url` توكن البوت (يُقنَّع في الـAPI)، و`chat_id` المحادثة/المجموعة.
    لا يُسجَّل أي سر في السجلات، وفشل الإرسال يُحفظ في last_error ولا يُسقط الدورة.
    """

    __tablename__ = "notification_channels"
    __table_args__ = (UniqueConstraint("company_id", "name", name="uq_notif_channel_name"),)

    id = Column(Integer, primary_key=True, index=True)
    kind = Column(String(20), nullable=False, default="webhook", server_default="webhook")  # webhook | telegram
    name = Column(String(100), nullable=False)
    url = Column(String(300), nullable=False)
    chat_id = Column(String(80), nullable=True)
    secret = Column(String(120), nullable=True)
    enabled = Column(Boolean, nullable=False, default=True, server_default="true")
    on_digest = Column(Boolean, nullable=False, default=True, server_default="true")  # الملخص اليومي
    on_alerts = Column(Boolean, nullable=False, default=True, server_default="true")  # التنبيهات الفورية
    last_status = Column(String(20), nullable=True)  # ok | fail
    last_error = Column(String(300), nullable=True)
    last_sent_at = Column(DateTime(timezone=True), nullable=True)
    # إخفاقات متتالية: نُنبّه الإدارة عند بلوغ حدّ الإنذار، ونُطمئنها عند التعافي
    consecutive_failures = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
