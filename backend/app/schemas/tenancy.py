"""Tenancy / auth schemas: companies, branches, users, memberships, tokens."""

from datetime import date, datetime
from decimal import Decimal
from typing import List, Literal, Optional

from pydantic import BaseModel, Field

from .common import ORMModel

Role = Literal["admin", "manager", "staff"]


class SetupAdmin(BaseModel):
    username: str = Field(min_length=3, max_length=60)
    password: str = Field(min_length=8, max_length=128)
    full_name: Optional[str] = None


class UserCreate(SetupAdmin):
    role: Role = "staff"
    accounting_read_only: bool = False
    branch_ids: List[int] = Field(default_factory=list)
    warehouse_ids: List[int] = Field(default_factory=list)


class UserUpdate(BaseModel):
    username: Optional[str] = Field(default=None, min_length=3, max_length=60)
    full_name: Optional[str] = None
    role: Optional[Role] = None
    is_active: Optional[bool] = None
    accounting_read_only: Optional[bool] = None
    password: Optional[str] = Field(default=None, min_length=8, max_length=128)


class UserOut(ORMModel):
    id: int
    username: str
    full_name: Optional[str] = None
    role: str
    is_active: bool
    is_platform_admin: bool = False
    accounting_read_only: bool = False
    active_company_id: Optional[int] = None
    created_at: datetime
    branch_ids: List[int] = []
    warehouse_ids: List[int] = []
    permissions: List[str] = []
    #: مفاتيح أقسام القائمة الجانبية المخفية بسحب صريح لكود nav.<section>.view
    hidden_nav_sections: List[str] = []


class ImageTokenOut(BaseModel):
    """توكن صور قصير العمر لوسوم <img> — يُمرر في itok ولا يصلح جلسة كاملة."""

    image_token: str
    expires_minutes: int


class CompanyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    max_warehouses_per_branch: Optional[int] = Field(default=None, gt=0)
    max_safes_per_branch: Optional[int] = Field(default=None, gt=0)
    max_branches: Optional[int] = Field(default=None, gt=0)
    admin_username: str = Field(min_length=3, max_length=60)
    admin_password: str = Field(min_length=8, max_length=128)
    admin_full_name: Optional[str] = None


class CompanyUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    max_warehouses_per_branch: Optional[int] = Field(default=None, gt=0)
    max_safes_per_branch: Optional[int] = Field(default=None, gt=0)
    max_branches: Optional[int] = Field(default=None, gt=0)
    je_approval_threshold: Optional[Decimal] = Field(default=None, ge=0,
        description="حد اعتماد القيود بالعملة — أعلى منه يحتاج اعتماد مدير (NULL = معطل)")
    accounting_lock_date: Optional[date] = Field(default=None,
        description="تاريخ قفل الحسابات — يمنع الترحيل بتاريخ أقدم من أو يساوي هذا التاريخ")
    is_active: Optional[bool] = None


class CompanyLicenseUpdate(BaseModel):
    license_until: Optional[date] = None  # تاريخ الانتهاء — NULL = غير مقيّد
    license_password: str = Field(min_length=1)  # كلمة سر التجديد (سر المورّد) — إلزامية لأي تغيير


class CompanyOut(ORMModel):
    id: int
    name: str
    code: str
    max_warehouses_per_branch: Optional[int] = None
    max_safes_per_branch: Optional[int] = None
    max_branches: Optional[int] = None
    license_until: Optional[date] = None  # رخصة الاستخدام — NULL = غير مقيّد
    accounting_lock_date: Optional[date] = None
    is_active: bool
    created_at: datetime


class SwitchCompany(BaseModel):
    company_id: int


class CompanyMembershipCreate(BaseModel):
    username: str = Field(min_length=3, max_length=60)
    role: str = Field(default="staff", pattern="^(admin|manager|staff)$")


class BranchCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    location: Optional[str] = None


class BranchUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    location: Optional[str] = None
    is_active: Optional[bool] = None


class BranchOut(ORMModel):
    id: int
    company_id: int
    name: str
    code: str
    location: Optional[str] = None
    is_active: bool
    created_at: datetime


class EmployeeCreate(BaseModel):
    username: str = Field(min_length=3, max_length=60)
    password: str = Field(min_length=8, max_length=128)
    full_name: Optional[str] = None
    role: Role = "staff"
    department_id: Optional[int] = None
    all_branches: bool = False
    branch_ids: List[int] = Field(default_factory=list)
    warehouse_ids: List[int] = Field(default_factory=list)


class EmployeeUpdate(BaseModel):
    full_name: Optional[str] = None
    role: Optional[Role] = None
    is_active: Optional[bool] = None
    password: Optional[str] = Field(default=None, min_length=8, max_length=128)
    department_id: Optional[int] = None
    all_branches: Optional[bool] = None
    branch_ids: Optional[List[int]] = None
    warehouse_ids: Optional[List[int]] = None


class EmployeeOut(UserOut):
    employee_code: str
    department_id: Optional[int] = None
    department_name: Optional[str] = None
    all_branches: bool = False
    branch_ids: List[int]
    warehouse_ids: List[int]


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    refresh_token: Optional[str] = None  # توكن تجديد طويل الأمد (الموبايل) — None للتوافق مع القديم


class SelfRegisterIn(BaseModel):
    """طلب تسجيل شركة ذاتي — محمي بمفتاح تشغيلي وليس بحساب."""
    company_name: str = Field(min_length=1, max_length=150)
    company_code: Optional[str] = Field(default=None, min_length=2, max_length=50)
    admin_username: str = Field(min_length=3, max_length=60)
    admin_password: str = Field(min_length=8, max_length=128)
    admin_full_name: Optional[str] = None
    registration_key: str = Field(min_length=1, max_length=128)
