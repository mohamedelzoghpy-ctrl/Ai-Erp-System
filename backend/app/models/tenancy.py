"""Tenancy models: companies, branches and departments."""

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


class Company(Base):
    __tablename__ = "companies"
    __table_args__ = (
        UniqueConstraint("code", name="uq_company_code"),
        CheckConstraint(
            "max_warehouses_per_branch IS NULL OR max_warehouses_per_branch > 0",
            name="ck_company_warehouse_limit_positive",
        ),
        CheckConstraint(
            "max_branches IS NULL OR max_branches > 0",
            name="ck_company_branch_limit_positive",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)
    code = Column(String(50), nullable=False, unique=True, index=True)
    max_warehouses_per_branch = Column(Integer, nullable=True)
    max_safes_per_branch = Column(Integer, nullable=True)
    max_branches = Column(Integer, nullable=True)
    # رخصة الاستخدام: تاريخ الانتهاء — NULL = غير مقيّد. بعد التاريخ تُوقف عمليات
    # العمل للمستخدمين غير مديري المنصة حتى يتجدد المورد الرخصة.
    license_until = Column(Date, nullable=True)
    # ---- الفاتورة الإلكترونية (ETA) ----
    eta_enabled = Column(Boolean, nullable=False, default=False, server_default="false")
    eta_env = Column(String(10), nullable=False, default="mock", server_default="mock")  # mock | sandbox | prod
    eta_tin = Column(String(50), nullable=True)          # الرقم الضريبي (issuer id)
    eta_client_id = Column(String(120), nullable=True)
    eta_client_secret = Column(String(255), nullable=True)  # يُقنَّع في الـ API
    eta_private_key = Column(Text, nullable=True)           # PEM مشفر بمفتاح التطبيق
    eta_activity_code = Column(String(20), nullable=True, server_default="4690")
    # عنوان المُصدر — المنظومة ترفض المستندات بعنوان ناقص
    eta_governate = Column(String(60), nullable=True)
    eta_region_city = Column(String(60), nullable=True)
    eta_street = Column(String(120), nullable=True)
    eta_building_number = Column(String(20), nullable=True)
    # اعتماد القيود (maker-checker): حد بالعملة — أعلى منه يحتاج اعتماد مدير (NULL = معطل)
    je_approval_threshold = Column(Numeric(14, 2), nullable=True)
    # قفل الفترات المحاسبية: أي قيد أو سند بتاريخ أقدم من أو يساوي هذا التاريخ ممنوع الترحيل
    accounting_lock_date = Column(Date, nullable=True)
    # تنفيذ الموازنة عند الترحيل: off (تقرير فقط) | warn (تسجيل تحذير) | hard (منع التجاوز)
    budget_enforcement = Column(String(6), nullable=False, default="off", server_default="off")
    # خرائط حسابات التصنيع لكل شركة (تدقيق 2026-11-18 — كانت ثوابت وحدة 1130/5600)
    mfg_wip_code = Column(String(20), nullable=False, default="1130", server_default="1130")
    mfg_inventory_code = Column(String(20), nullable=False, default="1101", server_default="1101")  # مخزون الخامات/الناتج
    mfg_scrap_code = Column(String(20), nullable=False, default="5600", server_default="5600")
    mfg_variance_code = Column(String(20), nullable=False, default="5600", server_default="5600")
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    branches = relationship("Branch", back_populates="company")
    memberships = relationship("UserCompanyMembership", back_populates="company")


class Branch(TenantOwned, Base):
    __tablename__ = "branches"
    __table_args__ = (UniqueConstraint("company_id", "code", name="uq_branch_company_code"),)

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)
    code = Column(String(50), nullable=False)
    location = Column(String(255), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    company = relationship("Company", back_populates="branches")
    warehouses = relationship("Warehouse", back_populates="branch")


class Department(TenantOwned, Base):
    __tablename__ = "departments"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_department_company_code"),
        UniqueConstraint("company_id", "name", name="uq_department_company_name"),
    )

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False, index=True)
    code = Column(String(50), nullable=False, index=True)
    description = Column(Text, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
