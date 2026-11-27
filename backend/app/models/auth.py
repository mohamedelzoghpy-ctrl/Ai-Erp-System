"""Auth and permission models: users, memberships, branch/warehouse/section access, permission catalog and overrides."""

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


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(60), nullable=False, unique=True, index=True)
    full_name = Column(String(150), nullable=True)
    hashed_password = Column(String(255), nullable=False)
    role = Column(String(20), nullable=False, default="staff", server_default="staff")  # admin | manager | staff
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    is_platform_admin = Column(Boolean, nullable=False, default=False, server_default="false")
    # إصدار الجلسة: رفعه (تسجيل خروج شامل/تغيير كلمة السر) يبطل كل التوكنات السابقة فورًا
    token_version = Column(Integer, nullable=False, default=1, server_default="1")
    active_company_id = Column(Integer, ForeignKey("companies.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    memberships = relationship("UserCompanyMembership", back_populates="user", cascade="all, delete-orphan")
    branch_access = relationship("UserBranchAccess", back_populates="user", cascade="all, delete-orphan")
    warehouse_access = relationship("UserWarehouseAccess", back_populates="user", cascade="all, delete-orphan")


class UserCompanyMembership(Base):
    __tablename__ = "user_company_memberships"
    __table_args__ = (
        CheckConstraint("role IN ('admin', 'manager', 'staff')", name="ck_membership_role"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False, index=True)
    role = Column(String(20), nullable=False, default="staff", server_default="staff")
    accounting_read_only = Column(Boolean, nullable=False, default=False, server_default="false")
    employee_code = Column(String(60), nullable=True)
    department_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True)
    # قسم الصلاحيات (AccessSection) — كيان صلاحيات مستقل تماماً عن إدارات HR أعلاه.
    section_id = Column(
        Integer, ForeignKey("access_sections.id", ondelete="SET NULL"), nullable=True, index=True
    )
    all_branches = Column(Boolean, nullable=False, default=False, server_default="false")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    user = relationship("User", back_populates="memberships")
    company = relationship("Company", back_populates="memberships")


class UserBranchAccess(Base):
    __tablename__ = "user_branch_access"
    __table_args__ = (UniqueConstraint("user_id", "branch_id", name="uq_user_branch_access"),)

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    branch_id = Column(Integer, ForeignKey("branches.id", ondelete="CASCADE"), nullable=False, index=True)

    user = relationship("User", back_populates="branch_access")
    branch = relationship("Branch")


class UserSectionAccess(TenantOwned, Base):
    """أقسام الصلاحيات المسندة للمستخدم — عدة أقسام لموظف واحد (اتحاد الصلاحيات)."""

    __tablename__ = "user_section_access"
    __table_args__ = (UniqueConstraint("company_id", "user_id", "section_id", name="uq_user_section_access"),)

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    section_id = Column(
        Integer, ForeignKey("access_sections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    user = relationship("User")
    section = relationship("AccessSection")


class UserWarehouseAccess(Base):
    __tablename__ = "user_warehouse_access"
    __table_args__ = (UniqueConstraint("user_id", "warehouse_id", name="uq_user_warehouse_access"),)

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    warehouse_id = Column(Integer, ForeignKey("warehouses.id", ondelete="CASCADE"), nullable=False, index=True)

    user = relationship("User", back_populates="warehouse_access")
    warehouse = relationship("Warehouse")


class Permission(Base):
    """كتالوج الصلاحيات — مشتق من الكود (app/permissions.py) وعالمي غير tenant-scoped."""

    __tablename__ = "permissions"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(120), nullable=False, unique=True, index=True)
    module = Column(String(60), nullable=False, index=True)
    resource = Column(String(60), nullable=False, index=True)
    action = Column(String(60), nullable=False)
    label = Column(String(255), nullable=False, default="")
    is_dangerous = Column(Boolean, nullable=False, default=False, server_default="false")
    is_field = Column(Boolean, nullable=False, default=False, server_default="false")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AccessSection(TenantOwned, Base):
    """قسم صلاحيات — حزمة صلاحيات مشتركة تُسند للمستخدمين (مستقل عن إدارات HR)."""

    __tablename__ = "access_sections"
    __table_args__ = (UniqueConstraint("company_id", "code", name="uq_access_section_code"),)

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(60), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    is_system = Column(Boolean, nullable=False, default=False, server_default="false")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AccessSectionPermission(TenantOwned, Base):
    """مصفوفة القسم × الصلاحية."""

    __tablename__ = "access_section_permissions"
    __table_args__ = (UniqueConstraint("section_id", "permission_id", name="uq_section_permission"),)

    id = Column(Integer, primary_key=True, index=True)
    section_id = Column(
        Integer, ForeignKey("access_sections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    permission_id = Column(
        Integer, ForeignKey("permissions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class UserPermissionOverride(TenantOwned, Base):
    """استثناء فردي فوق صلاحيات القسم: effect = grant (منح) أو deny (سحب يغلب)."""

    __tablename__ = "user_permission_overrides"
    __table_args__ = (
        CheckConstraint("effect IN ('grant', 'deny')", name="ck_permission_override_effect"),
        UniqueConstraint("user_id", "permission_id", name="uq_user_permission_override"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    permission_id = Column(
        Integer, ForeignKey("permissions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    effect = Column(String(10), nullable=False, default="grant", server_default="grant")
    reason = Column(String(255), nullable=True)
    granted_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
