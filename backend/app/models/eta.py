"""Egyptian e-invoicing (ETA) models: incoming documents, submissions, signature devices and e-Archiving."""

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


class EtaIncomingDocument(TenantOwned, Base):
    """فاتورة مشتريات واردة من المنظومة (مورد أرسلها إلكترونيًا) — تُسحب وتُحوَّل لمسودة أمر شراء."""
    __tablename__ = "eta_incoming_documents"
    __table_args__ = (Index("ix_eta_incoming_status", "company_id", "status"),)

    id = Column(Integer, primary_key=True, index=True)
    eta_uuid = Column(String(80), nullable=False, index=True)
    issuer_tin = Column(String(50), nullable=True)
    issuer_name = Column(String(150), nullable=False)
    internal_id = Column(String(60), nullable=True)
    total_amount = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    status = Column(String(20), nullable=False, default="new", server_default="new")  # new | imported | ignored
    payload = Column(JSON, nullable=True)
    purchase_order_id = Column(Integer, ForeignKey("purchase_orders.id", ondelete="SET NULL"), nullable=True)
    imported_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    received_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class EtaSubmission(TenantOwned, Base):
    """إرسال فاتورة للمنظومة: يتبع دورة الحياة submitted → valid/invalid (+cancel لاحقًا)."""
    __tablename__ = "eta_submissions"
    __table_args__ = (Index("ix_eta_company_order", "company_id", "order_id"),)

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("sales_orders.id", ondelete="CASCADE"), nullable=True, index=True)
    return_id = Column(Integer, ForeignKey("sales_returns.id", ondelete="CASCADE"), nullable=True, index=True)
    document_type = Column(String(2), nullable=False, default="I")  # I فاتورة / C إشعار دائن
    device_id = Column(Integer, ForeignKey("eta_devices.id", ondelete="SET NULL"), nullable=True, index=True)  # جهاز توقيع الإيصال
    internal_id = Column(String(60), nullable=False)
    submission_uuid = Column(String(80), nullable=True)
    eta_uuid = Column(String(80), nullable=True)
    eta_long_id = Column(String(120), nullable=True)
    status = Column(String(20), nullable=False, default="draft", server_default="draft", index=True)
    # draft → submitted → valid | invalid | cancelled
    signature = Column(Text, nullable=True)
    payload = Column(JSON, nullable=True)
    response = Column(JSON, nullable=True)
    errors = Column(JSON, nullable=True)
    submitted_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    submitted_at = Column(DateTime(timezone=True), nullable=True)
    status_checked_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class EtaDevice(TenantOwned, Base):
    """جهاز SDK مسجل لإيصالات المنظومة: زوج مفاتيح الجهاز يوقّع الإيصالات (R) عند الإنتاج.

    التسجيل الحقيقي: توليد CSR للجهاز ثم رفعه في بوابة المنظومة — بعد إشعار
    المنظومة يتتفعل الجهاز من هنا. في mock يتتفعل فورًا للتجربة."""
    __tablename__ = "eta_devices"
    __table_args__ = (UniqueConstraint("company_id", "serial", name="uq_eta_device_serial"),)

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    serial = Column(String(80), nullable=False, index=True)
    branch_id = Column(Integer, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True)
    status = Column(String(20), nullable=False, default="pending", server_default="pending", index=True)  # pending | active | revoked
    private_key = Column(Text, nullable=True)   # PEM (للجهاز) — لا يُرجع نصًا كاملًا أبدًا
    public_key = Column(Text, nullable=True)
    csr = Column(Text, nullable=True)
    activated_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    registered_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class EtaArchive(TenantOwned, Base):
    """أرشفة إلكترونية للمستندات (e-Archiving): سجل لكل مستند أُرشف بصيغة XML.

    المصادر: إرسال صادر (فاتورة I / إشعار C / إيصال R) أو فاتورة مشتريات واردة —
    الـ payload يحفظ المستند الكامل والـ xml بصيغة تقرير الأرشفة للمنظومة.
    في mock تُؤرشف فورًا؛ في sandbox/prod تبقى pending لحين تسجيل خدمة الأرشفة."""
    __tablename__ = "eta_archives"
    __table_args__ = (
        UniqueConstraint("company_id", "eta_uuid", name="uq_eta_archive_uuid"),
        Index("ix_eta_archive_status", "company_id", "status"),
    )

    id = Column(Integer, primary_key=True, index=True)
    source = Column(String(10), nullable=False)  # submission | incoming
    submission_id = Column(Integer, ForeignKey("eta_submissions.id", ondelete="SET NULL"), nullable=True, index=True)
    incoming_id = Column(Integer, ForeignKey("eta_incoming_documents.id", ondelete="SET NULL"), nullable=True, index=True)
    document_type = Column(String(2), nullable=False)  # I | C | R
    internal_id = Column(String(60), nullable=False)
    eta_uuid = Column(String(80), nullable=False)
    total_amount = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    payload = Column(JSON, nullable=True)
    xml = Column(Text, nullable=True)
    status = Column(String(20), nullable=False, default="archived", server_default="archived", index=True)  # archived | pending | failed
    note = Column(Text, nullable=True)
    archived_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    archived_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
