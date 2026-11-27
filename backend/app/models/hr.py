"""Human resources models: job titles/grades, employees, contracts, documents, moves, shifts, attendance, biometrics, holidays, leaves, payroll, advances, settlements, approvals, recruitment, performance and training."""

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


class HrJobTitle(TenantOwned, Base):
    """مسمى وظيفي على مستوى الشركة (مهندس، محاسب، ...) مع حد أدنى/أقصى اختياري للراتب."""

    __tablename__ = "hr_job_titles"
    __table_args__ = (UniqueConstraint("company_id", "name", name="uq_hr_job_title_company_name"),)

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False, index=True)
    description = Column(Text, nullable=True)
    min_salary = Column(Numeric(14, 2), nullable=True)
    max_salary = Column(Numeric(14, 2), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class HrGrade(TenantOwned, Base):
    """درجة وظيفية / شريحة مؤسسية (Grade) مع شريحة سقف وفّة الراتب."""

    __tablename__ = "hr_grades"
    __table_args__ = (UniqueConstraint("company_id", "name", name="uq_hr_grade_company_name"),)

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False, index=True)
    min_salary = Column(Numeric(14, 2), nullable=True)
    max_salary = Column(Numeric(14, 2), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class HrEmployee(TenantOwned, Base):
    """ملف الموظف — منفصل عن حساب الدخول (User) لكن يمكن ربطه به اختياريًا عبر user_id.

    status: active (على رأس العمل) | probation (تحت التجربة) | suspended (موقوف) | terminated (منتهي الخدمة).
    """

    __tablename__ = "hr_employees"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_hr_employee_company_code"),
        UniqueConstraint("company_id", "national_id", name="uq_hr_employee_company_national_id"),
        Index("ix_hr_employees_company_status", "company_id", "status"),
        CheckConstraint("basic_salary IS NULL OR basic_salary >= 0", name="ck_hr_employee_salary_positive"),
    )

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(50), nullable=False, index=True)
    full_name = Column(String(200), nullable=False, index=True)
    national_id = Column(String(40), nullable=True)
    insurance_number = Column(String(40), nullable=True)  # رقم التأمين الاجتماعي (نموذج 6ح)
    gender = Column(String(10), nullable=True)  # male | female
    birth_date = Column(Date, nullable=True)
    nationality = Column(String(80), nullable=True)
    phone = Column(String(40), nullable=True)
    email = Column(String(150), nullable=True)
    address = Column(Text, nullable=True)
    department_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True)
    job_title_id = Column(Integer, ForeignKey("hr_job_titles.id", ondelete="SET NULL"), nullable=True, index=True)
    grade_id = Column(Integer, ForeignKey("hr_grades.id", ondelete="SET NULL"), nullable=True, index=True)
    branch_id = Column(Integer, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True, index=True)
    manager_id = Column(Integer, ForeignKey("hr_employees.id", ondelete="SET NULL"), nullable=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    hire_date = Column(Date, nullable=False, server_default=func.current_date())
    basic_salary = Column(Numeric(14, 2), nullable=True)
    bank_account = Column(String(60), nullable=True)
    status = Column(String(20), nullable=False, default="active", server_default="active", index=True)
    terminated_at = Column(Date, nullable=True)
    termination_reason = Column(Text, nullable=True)
    notes = Column(Text, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    department = relationship("Department")
    job_title = relationship("HrJobTitle")
    grade = relationship("HrGrade")
    branch = relationship("Branch")
    user = relationship("User")
    manager = relationship("HrEmployee", remote_side=[id])

    @property
    def department_name(self) -> str | None:
        return self.department.name if self.department else None

    @property
    def job_title_name(self) -> str | None:
        return self.job_title.name if self.job_title else None

    @property
    def branch_name(self) -> str | None:
        return self.branch.name if self.branch else None

    @property
    def manager_name(self) -> str | None:
        return self.manager.full_name if self.manager else None


class HrContract(TenantOwned, Base):
    """عقد عمل: unlimited (غير محدد المدة) | fixed (محدد المدة) | temp (مؤقت) | part_time (جزئي).

    status: active | expired | terminated — لا يُعدّل عقد مُنهي؛ تُنشئ عقدًا جديدًا بدلًا منه.
    """

    __tablename__ = "hr_contracts"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_hr_contract_company_code"),
        CheckConstraint("end_date IS NULL OR end_date >= start_date", name="ck_hr_contract_dates"),
    )

    id = Column(Integer, primary_key=True, index=True)
    employee_id = Column(Integer, ForeignKey("hr_employees.id", ondelete="CASCADE"), nullable=False, index=True)
    code = Column(String(50), nullable=False, index=True)
    kind = Column(String(20), nullable=False, default="unlimited", server_default="unlimited", index=True)
    start_date = Column(Date, nullable=False, server_default=func.current_date())
    end_date = Column(Date, nullable=True)
    basic_salary = Column(Numeric(14, 2), nullable=True)
    status = Column(String(20), nullable=False, default="active", server_default="active", index=True)  # active | expired | terminated
    notes = Column(Text, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    employee = relationship("HrEmployee", back_populates="contracts")


class HrDocument(TenantOwned, Base):
    """مستند مرتبط بالموظف (عقد/شهادة/هوية/تأشيرة ...) مع تاريخ انتهاء اختياري لتنبيهات التجديد.

    المحتوى مخزّن كـ bytea مثل صور المنتجات: يُخدَّم عبر /hr/documents/{id}/file.
    """

    __tablename__ = "hr_documents"

    id = Column(Integer, primary_key=True, index=True)
    employee_id = Column(Integer, ForeignKey("hr_employees.id", ondelete="CASCADE"), nullable=False, index=True)
    doc_type = Column(String(30), nullable=False, default="other", server_default="other", index=True)  # contract | certificate | id | visa | other
    title = Column(String(200), nullable=False)
    issue_date = Column(Date, nullable=True)
    expiry_date = Column(Date, nullable=True, index=True)
    file_name = Column(String(255), nullable=True)
    file_blob = Column(LargeBinary, nullable=True)
    file_mime = Column(String(100), nullable=True)
    notes = Column(Text, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    employee = relationship("HrEmployee", back_populates="documents")


class HrEmployeeMove(TenantOwned, Base):
    """سجل تحرك وظيفي (تاريخية كاملة): hire | promotion | transfer | salary_change | status_change | termination.

    عند إنشاء move من نوع يغيّر ملف الموظف (تغيير قسم/مسماى/راتب/حالة) يُطلق المُسجل
    التغيير على ملف الموظف ضمن نفس العملية (Effective Dating through movements).
    """

    __tablename__ = "hr_employee_moves"

    id = Column(Integer, primary_key=True, index=True)
    employee_id = Column(Integer, ForeignKey("hr_employees.id", ondelete="CASCADE"), nullable=False, index=True)
    move_type = Column(String(20), nullable=False, index=True)
    effective_date = Column(Date, nullable=False, server_default=func.current_date())
    from_department_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True)
    to_department_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True)
    from_job_title_id = Column(Integer, ForeignKey("hr_job_titles.id", ondelete="SET NULL"), nullable=True)
    to_job_title_id = Column(Integer, ForeignKey("hr_job_titles.id", ondelete="SET NULL"), nullable=True)
    from_salary = Column(Numeric(14, 2), nullable=True)
    to_salary = Column(Numeric(14, 2), nullable=True)
    reason = Column(Text, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    employee = relationship("HrEmployee", back_populates="moves")
    to_department = relationship("Department", foreign_keys=[to_department_id])
    to_job_title = relationship("HrJobTitle", foreign_keys=[to_job_title_id])

    @property
    def to_department_name(self) -> str | None:
        return self.to_department.name if self.to_department else None

    @property
    def to_job_title_name(self) -> str | None:
        return self.to_job_title.name if self.to_job_title else None


HrEmployee.contracts = relationship("HrContract", back_populates="employee", cascade="all, delete-orphan", order_by="HrContract.start_date.desc()")
HrEmployee.documents = relationship("HrDocument", back_populates="employee", cascade="all, delete-orphan", order_by="HrDocument.id.desc()")
HrEmployee.moves = relationship("HrEmployeeMove", back_populates="employee", cascade="all, delete-orphan", order_by="HrEmployeeMove.effective_date.desc(), HrEmployeeMove.id.desc()")


class HrShift(TenantOwned, Base):
    """وردية عمل يومية مع دقائق سماح (grace) ودعم عبور منتصف الليل (22:00→06:00).

    الأوقات بنمط HH:MM (24 ساعة) — نصوص بسيطة لأنها تُقارن نصيًا داخل اليوم
    الواحد فقط، وعبور منتصف الليل يُعامل عبر cross_midnight.
    """

    __tablename__ = "hr_shifts"
    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_hr_shift_company_name"),
    )

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False, index=True)
    start_time = Column(String(5), nullable=False)
    end_time = Column(String(5), nullable=False)
    grace_minutes = Column(Integer, nullable=False, default=15, server_default="15")
    cross_midnight = Column(Boolean, nullable=False, default=False, server_default="false")
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class HrShiftAssignment(TenantOwned, Base):
    """إسناد وردية لموظف (وردية واحدة فعّالة لكل موظف — الإضافة تستبدل السابقة)."""

    __tablename__ = "hr_shift_assignments"
    __table_args__ = (
        UniqueConstraint("company_id", "employee_id", name="uq_hr_shift_assignment_employee"),
    )

    id = Column(Integer, primary_key=True, index=True)
    employee_id = Column(Integer, ForeignKey("hr_employees.id", ondelete="CASCADE"), nullable=False, index=True)
    shift_id = Column(Integer, ForeignKey("hr_shifts.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    employee = relationship("HrEmployee")
    shift = relationship("HrShift")

    @property
    def employee_name(self) -> str | None:
        return self.employee.full_name if self.employee else None

    @property
    def shift_name(self) -> str | None:
        return self.shift.name if self.shift else None


class HrAttendance(TenantOwned, Base):
    """حضور وانصراف لليوم الواحد: record واحد لكل موظف/يوم (فريد لكل شركة).

    status: present (حاضر) | late (متأخر) | absent (غياب) | excused (غياب بعذر) .
    source: manual (يدوي) | device (بصمة) | api.
    """

    __tablename__ = "hr_attendance"
    __table_args__ = (
        UniqueConstraint("company_id", "employee_id", "work_date", name="uq_hr_attendance_day"),
        Index("ix_hr_attendance_company_date", "company_id", "work_date"),
    )

    id = Column(Integer, primary_key=True, index=True)
    employee_id = Column(Integer, ForeignKey("hr_employees.id", ondelete="CASCADE"), nullable=False, index=True)
    work_date = Column(Date, nullable=False, server_default=func.current_date(), index=True)
    status = Column(String(10), nullable=False, default="present", server_default="present", index=True)
    check_in = Column(String(5), nullable=True)
    check_out = Column(String(5), nullable=True)
    late_minutes = Column(Integer, nullable=False, default=0, server_default="0")
    overtime_minutes = Column(Integer, nullable=False, default=0, server_default="0")
    overtime_type = Column(String(10), nullable=False, default="day", server_default="day")  # day (نهاري 1.35x) | night (ليلي 1.70x) | holiday (عطلة 2.0x)
    overtime_approved = Column(Boolean, nullable=False, default=True, server_default="true")
    source = Column(String(10), nullable=False, default="manual", server_default="manual", index=True)  # manual | device | api
    notes = Column(Text, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    employee = relationship("HrEmployee")

    @property
    def employee_name(self) -> str | None:
        return self.employee.full_name if self.employee else None

    @property
    def employee_code(self) -> str | None:
        return self.employee.code if self.employee else None


class BiometricDevice(TenantOwned, Base):
    """جهاز بصمة مسجل (ZKTeco / ADMS / Standalone): عنوان IP، المنفذ، وحالة الاتصال."""

    __tablename__ = "biometric_devices"
    __table_args__ = (
        UniqueConstraint("company_id", "ip_address", "port", name="uq_biometric_device_ip_port"),
    )

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)  # اسم الجهاز (بصمة الباب الرئيسي، بصمة المصنع)
    device_model = Column(String(50), nullable=True, default="ZKTeco")
    ip_address = Column(String(45), nullable=False)
    port = Column(Integer, nullable=False, default=4370, server_default="4370")
    serial_number = Column(String(100), nullable=True)
    comm_key = Column(String(50), nullable=True, default="0", server_default="0")
    branch_id = Column(Integer, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    last_sync_at = Column(DateTime(timezone=True), nullable=True)
    last_status = Column(String(20), nullable=False, default="unknown", server_default="unknown")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    branch = relationship("Branch")


class BiometricLog(TenantOwned, Base):
    """سجل البصمات الخام المستلم من الجهاز قبل تحويله لحضور وانصراف مجمع."""

    __tablename__ = "biometric_logs"
    __table_args__ = (
        Index("ix_biometric_logs_emp_time", "company_id", "employee_code", "timestamp"),
    )

    id = Column(Integer, primary_key=True, index=True)
    device_id = Column(Integer, ForeignKey("biometric_devices.id", ondelete="SET NULL"), nullable=True)
    employee_code = Column(String(50), nullable=False, index=True)
    timestamp = Column(DateTime(timezone=True), nullable=False, index=True)
    punch_type = Column(String(10), nullable=False, default="auto", server_default="auto")  # check_in | check_out | auto
    processed = Column(Boolean, nullable=False, default=False, server_default="false", index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    device = relationship("BiometricDevice")


class HrHoliday(TenantOwned, Base):
    """عطلة رسمية (لكل الشركة/دولتها) — تُستخدم لاحقًا في رصيد الإجازات والتقارير."""

    __tablename__ = "hr_holidays"
    __table_args__ = (
        UniqueConstraint("company_id", "holiday_date", name="uq_hr_holiday_company_date"),
    )

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)
    holiday_date = Column(Date, nullable=False, index=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class HrLeaveType(TenantOwned, Base):
    """نوع إجازة قابل للتهيئة: رصيد سنوي، مدفوعة/غير مدفوعة، أيام ترحيل."""

    __tablename__ = "hr_leave_types"
    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_hr_leave_type_company_name"),
    )

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False, index=True)
    days_per_year = Column(Numeric(5, 1), nullable=False, default=0, server_default="0")
    is_paid = Column(Boolean, nullable=False, default=True, server_default="true")
    carry_over_days = Column(Numeric(5, 1), nullable=False, default=0, server_default="0")
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class HrLeaveBalance(TenantOwned, Base):
    """رصيد إجازة موظف/نوع/سنة: entitled (المستحق) + carried (المُرحَّل) − used (المستخدم)."""

    __tablename__ = "hr_leave_balances"
    __table_args__ = (
        UniqueConstraint("company_id", "employee_id", "leave_type_id", "year", name="uq_hr_leave_balance"),
    )

    id = Column(Integer, primary_key=True, index=True)
    employee_id = Column(Integer, ForeignKey("hr_employees.id", ondelete="CASCADE"), nullable=False, index=True)
    leave_type_id = Column(Integer, ForeignKey("hr_leave_types.id", ondelete="CASCADE"), nullable=False, index=True)
    year = Column(Integer, nullable=False, index=True)
    entitled_days = Column(Numeric(5, 1), nullable=False, default=0, server_default="0")
    carried_days = Column(Numeric(5, 1), nullable=False, default=0, server_default="0")
    used_days = Column(Numeric(5, 1), nullable=False, default=0, server_default="0")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    employee = relationship("HrEmployee")
    leave_type = relationship("HrLeaveType")

    @property
    def remaining_days(self) -> Decimal:
        return (Decimal(self.entitled_days or 0) + Decimal(self.carried_days or 0) - Decimal(self.used_days or 0)).quantize(Decimal("0.1"))


class HrLeaveRequest(TenantOwned, Base):
    """طلب إجازة: pending → approved (يخصم الرصيد) | rejected | cancelled.

    الأيام تحسب شاملة (from–to). الموافقة تتحقق من الرصيد وتعارض الطلبات الأخرى
    المعتمدة/المعلقة لنفس الموظف قبل الالتزام.
    """

    __tablename__ = "hr_leave_requests"
    __table_args__ = (
        CheckConstraint("to_date >= from_date", name="ck_hr_leave_request_dates"),
        CheckConstraint("days > 0", name="ck_hr_leave_request_days_positive"),
        Index("ix_hr_leave_requests_company_status", "company_id", "status"),
    )

    id = Column(Integer, primary_key=True, index=True)
    employee_id = Column(Integer, ForeignKey("hr_employees.id", ondelete="CASCADE"), nullable=False, index=True)
    leave_type_id = Column(Integer, ForeignKey("hr_leave_types.id", ondelete="RESTRICT"), nullable=False, index=True)
    from_date = Column(Date, nullable=False, index=True)
    to_date = Column(Date, nullable=False, index=True)
    days = Column(Numeric(5, 1), nullable=False)
    status = Column(String(10), nullable=False, default="pending", server_default="pending", index=True)  # pending | approved | rejected | cancelled
    approval_level = Column(Integer, nullable=False, default=0, server_default="0")  # المستوى المتحقق من مسار الموافقات
    reason = Column(Text, nullable=True)
    decision_note = Column(Text, nullable=True)
    decided_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    employee = relationship("HrEmployee")
    leave_type = relationship("HrLeaveType")

    @property
    def employee_name(self) -> str | None:
        return self.employee.full_name if self.employee else None

    @property
    def employee_code(self) -> str | None:
        return self.employee.code if self.employee else None

    @property
    def leave_type_name(self) -> str | None:
        return self.leave_type.name if self.leave_type else None


class HrSalaryComponent(TenantOwned, Base):
    """مكوّن راتب شهري لموظف: بدل/علاوة (earning) أو خصم (deduction).

    amount_mode: fixed (قيمة مطلقة) | percent_of_base (نسبة من الراتب الأساسي ×100).
    """

    __tablename__ = "hr_salary_components"
    __table_args__ = (
        UniqueConstraint("company_id", "employee_id", "name", name="uq_hr_salary_component_employee_name"),
        CheckConstraint("percent_value IS NULL OR (percent_value >= 0 AND percent_value <= 100)", name="ck_hr_salary_component_percent"),
        CheckConstraint("fixed_amount IS NULL OR fixed_amount >= 0", name="ck_hr_salary_component_amount"),
    )

    id = Column(Integer, primary_key=True, index=True)
    employee_id = Column(Integer, ForeignKey("hr_employees.id", ondelete="CASCADE"), nullable=False, index=True)
    category = Column(String(12), nullable=False, index=True)  # earning | deduction
    name = Column(String(100), nullable=False)
    amount_mode = Column(String(16), nullable=False, default="fixed", server_default="fixed")  # fixed | percent_of_base
    fixed_amount = Column(Numeric(14, 2), nullable=True)
    percent_value = Column(Numeric(5, 2), nullable=True)  # نسبة مئوية 0-100 من الراتب الأساسي
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    notes = Column(Text, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    employee = relationship("HrEmployee")

    @property
    def employee_name(self) -> str | None:
        return self.employee.full_name if self.employee else None


class HrPayrollRun(TenantOwned, Base):
    """مسير رواتب لشهر واحد: draft (قابل للتعديل/إعادة الحساب) → posted (قيد محاسبي).

    فريد لكل (شركة، سنة، شهر) — لا يمكن تكرار شهر. الترحيل ينشئ قيداً متوازناً:
    مدين مصروف الرواتب (5210) / دائن رواتب مستحقة (2140) + خصومات موظفين محتجزة (2120).
    """

    __tablename__ = "hr_payroll_runs"
    __table_args__ = (
        UniqueConstraint("company_id", "year", "month", name="uq_hr_payroll_run_period"),
        CheckConstraint("month >= 1 AND month <= 12", name="ck_hr_payroll_run_month"),
        Index("ix_hr_payroll_runs_company_status", "company_id", "status"),
    )

    id = Column(Integer, primary_key=True, index=True)
    year = Column(Integer, nullable=False, index=True)
    month = Column(Integer, nullable=False, index=True)
    status = Column(String(8), nullable=False, default="draft", server_default="draft", index=True)  # draft | posted
    note = Column(Text, nullable=True)
    employees_count = Column(Integer, nullable=False, default=0, server_default="0")
    total_gross = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    total_deductions = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    total_net = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    journal_entry_id = Column(Integer, nullable=True, index=True)  # قيد المحاسبة عند الترحيل
    posted_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    posted_at = Column(DateTime(timezone=True), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    @property
    def period_label(self) -> str:
        return f"{self.year}-{int(self.month):02d}"


class HrPayslip(TenantOwned, Base):
    """قسيمة راتب موظف داخل مسير: الأساسي + الربح − الخصومات − غياب/إجازات غير مدفوعة."""

    __tablename__ = "hr_payslips"
    __table_args__ = (
        UniqueConstraint("run_id", "employee_id", name="uq_hr_payslip_run_employee"),
    )

    id = Column(Integer, primary_key=True, index=True)
    run_id = Column(Integer, ForeignKey("hr_payroll_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    employee_id = Column(Integer, ForeignKey("hr_employees.id", ondelete="RESTRICT"), nullable=False, index=True)
    base_salary = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    absent_days = Column(Integer, nullable=False, default=0, server_default="0")
    unpaid_leave_days = Column(Numeric(5, 1), nullable=False, default=0, server_default="0")
    absence_deduction = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    total_earnings = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    total_deductions = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    net_pay = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    employee = relationship("HrEmployee")
    # lines عبر HrPayslipLine (بدون relationship ثنائية لدورية التنفيذ)

    @property
    def employee_name(self) -> str | None:
        return self.employee.full_name if self.employee else None

    @property
    def employee_code(self) -> str | None:
        return self.employee.code if self.employee else None


class HrPayslipLine(TenantOwned, Base):
    """سطر تفصيلي داخل قسيمة راتب (مكوّن مجمد وقت التوليد للمراجعة والتدقيق)."""

    __tablename__ = "hr_payslip_lines"
    __table_args__ = (
        Index("ix_hr_payslip_lines_payslip", "payslip_id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    payslip_id = Column(Integer, ForeignKey("hr_payslips.id", ondelete="CASCADE"), nullable=False)
    category = Column(String(12), nullable=False)  # earning | deduction | absence
    name = Column(String(150), nullable=False)
    amount = Column(Numeric(14, 2), nullable=False)
    notes = Column(Text, nullable=True)
    advance_id = Column(Integer, ForeignKey("hr_advances.id", ondelete="SET NULL"), nullable=True)  # أثر قسط سلفة


class HrApprovalChain(TenantOwned, Base):
    """مسار موافقات مرتب لكيان (إجازة حاليًا): كل مستوى موافق محدد أو دور."""

    __tablename__ = "hr_approval_chains"
    __table_args__ = (UniqueConstraint("company_id", "entity_type", "level", name="uq_hr_approval_chain_level"),)

    id = Column(Integer, primary_key=True, index=True)
    entity_type = Column(String(10), nullable=False, index=True)  # leave
    level = Column(Integer, nullable=False)
    approver_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    approver_role = Column(String(10), nullable=True)  # manager | admin
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    approver = relationship("User")


class HrApprovalStep(TenantOwned, Base):
    """سجل قرار على مستوى من مسار الموافقات — التاريخ يبقى حتى بعد تغيير المسار."""

    __tablename__ = "hr_approval_steps"
    __table_args__ = (Index("ix_hr_approval_steps_entity", "company_id", "entity_type", "entity_id"),)

    id = Column(Integer, primary_key=True, index=True)
    entity_type = Column(String(10), nullable=False, index=True)
    entity_id = Column(Integer, nullable=False, index=True)
    level = Column(Integer, nullable=False)
    approver_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decision = Column(String(10), nullable=False)  # approved | rejected
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class HrAdvanceApprovalLimit(TenantOwned, Base):
    """حد الموافقة على السلف لكل مستخدم: ما يتجاوز الحد يُرفض تلقائيًا عند الإنشاء (لغير الإدارة)."""

    __tablename__ = "hr_advance_approval_limits"
    __table_args__ = (UniqueConstraint("company_id", "user_id", name="uq_hr_advance_limit_user"),)

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    max_amount = Column(Numeric(14, 2), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    user = relationship("User")


class HrAdvance(TenantOwned, Base):
    """سلفة/قرض موظف تُسدَّد على أقساط شهرية متساوية تبدأ من شهر البدء.

    القسط يُحسب آلياً في قسيمة الراتب داخل نطاق الأقساط (بداية + installments_count
    − 1 شهر)، ولا يتجاوز المتبقي منها. الأقساط المخصومة فعلًا تُتتبَّع عبر
    سطور القسائم (advance_id).
    """

    __tablename__ = "hr_advances"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_hr_advance_amount_positive"),
        CheckConstraint("installments_count >= 1 AND installments_count <= 240", name="ck_hr_advance_installments"),
        CheckConstraint("start_month >= 1 AND start_month <= 12", name="ck_hr_advance_start_month"),
        Index("ix_hr_advances_company_status", "company_id", "status"),
    )

    id = Column(Integer, primary_key=True, index=True)
    employee_id = Column(Integer, ForeignKey("hr_employees.id", ondelete="CASCADE"), nullable=False, index=True)
    amount = Column(Numeric(14, 2), nullable=False)
    installments_count = Column(Integer, nullable=False)
    start_year = Column(Integer, nullable=False, index=True)
    start_month = Column(Integer, nullable=False)
    status = Column(String(10), nullable=False, default="active", server_default="active", index=True)  # active | completed | cancelled
    notes = Column(Text, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    employee = relationship("HrEmployee")

    @property
    def employee_name(self) -> str | None:
        return self.employee.full_name if self.employee else None

    @property
    def advance_code(self) -> str:
        return f"ADV-{self.id}"


class HrSettlement(TenantOwned, Base):
    """تسوية نهائية عند إنهاء الخدمة (سجل واحد لكل موظف).

    تحتوي: مكافأة نهاية الخدمة (EOSB) وفق قاعدة 21 يوم/سنة لأول 5 سنوات ثم 30
    يوم/سنة (تناسب جزئي بالأيام)، تعويض رصيد الإجازات المدفوعة غير المستخدمة،
    وخصم متبقٍّ من السلف — والإجمالي المستحق للموظف.
    """

    __tablename__ = "hr_settlements"
    __table_args__ = (
        UniqueConstraint("company_id", "employee_id", name="uq_hr_settlement_employee"),
    )

    id = Column(Integer, primary_key=True, index=True)
    employee_id = Column(Integer, ForeignKey("hr_employees.id", ondelete="RESTRICT"), nullable=False, index=True)
    termination_date = Column(Date, nullable=False)
    service_days = Column(Integer, nullable=False)
    service_years = Column(Numeric(8, 2), nullable=False)
    eosb_days = Column(Numeric(8, 1), nullable=False)
    eosb_amount = Column(Numeric(14, 2), nullable=False)
    unused_leave_days = Column(Numeric(5, 1), nullable=False, default=0, server_default="0")
    unused_leave_amount = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    advances_remaining = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    total_due = Column(Numeric(14, 2), nullable=False)
    note = Column(Text, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    employee = relationship("HrEmployee")

    @property
    def employee_name(self) -> str | None:
        return self.employee.full_name if self.employee else None

    @property
    def employee_code(self) -> str | None:
        return self.employee.code if self.employee else None
    status = Column(String(20), nullable=False, default="draft", server_default="draft")  # draft | posted
    journal_entry_id = Column(Integer, nullable=True)


class HrAttendanceCorrection(TenantOwned, Base):
    """طلب تصحيح حضور من الموظف نفسه (ESS): pending → approved (تُطبَّق على السجل) | rejected.

    الموافقة تُحدّث/تُنشئ سجل الحضور بأوقات الدخول/الخروج المطلوبة مع إعادة حساب
    التأخير والإضافي من وردية الموظف، مع سجل تدقيق في الجانبين.
    """

    __tablename__ = "hr_attendance_corrections"
    __table_args__ = (
        UniqueConstraint("company_id", "employee_id", "work_date", name="uq_hr_attendance_correction_day"),
        Index("ix_hr_att_corr_company_status", "company_id", "status"),
    )

    id = Column(Integer, primary_key=True, index=True)
    employee_id = Column(Integer, ForeignKey("hr_employees.id", ondelete="CASCADE"), nullable=False, index=True)
    work_date = Column(Date, nullable=False, index=True)
    requested_check_in = Column(String(5), nullable=True)
    requested_check_out = Column(String(5), nullable=True)
    reason = Column(Text, nullable=False)
    status = Column(String(10), nullable=False, default="pending", server_default="pending", index=True)  # pending | approved | rejected
    decision_note = Column(Text, nullable=True)
    applied_attendance_id = Column(Integer, nullable=True)  # السجل المُعدّل/المُنشأ عند الموافقة
    decided_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    employee = relationship("HrEmployee")

    @property
    def employee_name(self) -> str | None:
        return self.employee.full_name if self.employee else None

    @property
    def employee_code(self) -> str | None:
        return self.employee.code if self.employee else None


JOB_POSTING_STATUSES = ("open", "on_hold", "closed", "filled")
APPLICANT_STAGES = ("applied", "screening", "interview", "offer", "hired", "rejected")


class HrJobPosting(TenantOwned, Base):
    """إعلان توظيف لوظيفة شاغرة (ATS): open → on_hold | closed | filled."""

    __tablename__ = "hr_job_postings"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_hr_job_posting_code"),
        Index("ix_hr_job_posting_company_status", "company_id", "status"),
    )

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(20), nullable=False, index=True)
    title = Column(String(200), nullable=False)
    department_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True)
    branch_id = Column(Integer, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True)
    openings = Column(Integer, nullable=False, default=1, server_default="1")
    employment_type = Column(String(20), nullable=False, default="full_time", server_default="full_time")  # full_time | part_time | contract | internship
    description = Column(Text, nullable=True)
    status = Column(String(10), nullable=False, default="open", server_default="open", index=True)  # open | on_hold | closed | filled
    hired_count = Column(Integer, nullable=False, default=0, server_default="0")
    closed_at = Column(DateTime(timezone=True), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    department = relationship("Department")
    branch = relationship("Branch")

    @property
    def department_name(self) -> str | None:
        return self.department.name if self.department else None

    @property
    def branch_name(self) -> str | None:
        return self.branch.name if self.branch else None


class HrJobApplicant(TenantOwned, Base):
    """متقدم لوظيفة: applied → screening → interview → offer → hired|rejected.

    hired يُنشئ ملف موظف عبر POST /hr/applicants/{id}/hire.
    """

    __tablename__ = "hr_job_applicants"
    __table_args__ = (
        UniqueConstraint("company_id", "posting_id", "email", name="uq_hr_applicant_posting_email"),
        Index("ix_hr_applicant_company_stage", "company_id", "stage"),
    )

    id = Column(Integer, primary_key=True, index=True)
    posting_id = Column(Integer, ForeignKey("hr_job_postings.id", ondelete="CASCADE"), nullable=False, index=True)
    full_name = Column(String(200), nullable=False)
    email = Column(String(150), nullable=False)
    phone = Column(String(40), nullable=True)
    source = Column(String(50), nullable=True)  # موقع توظيف/ترشيح/…
    resume_text = Column(Text, nullable=True)  # ملخص السيرة الذاتية
    stage = Column(String(20), nullable=False, default="applied", server_default="applied", index=True)
    rating = Column(Integer, nullable=True)  # 1..5 تقييم فحص أولي
    note = Column(Text, nullable=True)
    hired_employee_id = Column(Integer, ForeignKey("hr_employees.id", ondelete="SET NULL"), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    posting = relationship("HrJobPosting")
    hired_employee = relationship("HrEmployee", foreign_keys=[hired_employee_id])

    @property
    def posting_title(self) -> str | None:
        return self.posting.title if self.posting else None

    @property
    def posting_code(self) -> str | None:
        return self.posting.code if self.posting else None


class HrReviewCycle(TenantOwned, Base):
    """دورة تقييم أداء: open → closed (الإغلاق يقفل التعديل على تقييماتها)."""

    __tablename__ = "hr_review_cycles"
    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_hr_review_cycle_name"),
    )

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False, index=True)
    period_start = Column(Date, nullable=False)
    period_end = Column(Date, nullable=False)
    status = Column(String(10), nullable=False, default="open", server_default="open", index=True)  # open | closed
    closed_at = Column(DateTime(timezone=True), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class HrPerformanceReview(TenantOwned, Base):
    """تقييم أداء موظف داخل دورة — درجات 1..5 مع إجمالي محسوب (متوسط × 20 = نسبة)."""

    __tablename__ = "hr_performance_reviews"
    __table_args__ = (
        UniqueConstraint("company_id", "cycle_id", "employee_id", name="uq_hr_review_cycle_employee"),
    )

    id = Column(Integer, primary_key=True, index=True)
    cycle_id = Column(Integer, ForeignKey("hr_review_cycles.id", ondelete="CASCADE"), nullable=False, index=True)
    employee_id = Column(Integer, ForeignKey("hr_employees.id", ondelete="CASCADE"), nullable=False, index=True)
    quality = Column(Integer, nullable=False)  # 1..5
    commitment = Column(Integer, nullable=False)
    teamwork = Column(Integer, nullable=False)
    initiative = Column(Integer, nullable=False)
    comment = Column(Text, nullable=True)
    reviewed_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    cycle = relationship("HrReviewCycle")
    employee = relationship("HrEmployee")

    @property
    def score(self) -> Decimal:
        """متوسط الدرجات (1..5) — النسبة = × 20."""
        return (Decimal(self.quality + self.commitment + self.teamwork + self.initiative) / 4).quantize(Decimal("0.01"))

    @property
    def employee_name(self) -> str | None:
        return self.employee.full_name if self.employee else None

    @property
    def employee_code(self) -> str | None:
        return self.employee.code if self.employee else None


class HrTraining(TenantOwned, Base):
    """دورة تدريبية داخل الشركة أو مزوّد خارجي."""

    __tablename__ = "hr_trainings"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_hr_training_code"),
    )

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(20), nullable=False, index=True)
    title = Column(String(200), nullable=False)
    provider = Column(String(150), nullable=True)
    location = Column(String(150), nullable=True)
    from_date = Column(Date, nullable=False)
    to_date = Column(Date, nullable=False)
    cost = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    notes = Column(Text, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class HrTrainingEnrollment(TenantOwned, Base):
    """تسجيل موظف في دورة: enrolled → completed | no_show (الإلغاء بحذف السجل)."""

    __tablename__ = "hr_training_enrollments"
    __table_args__ = (
        UniqueConstraint("company_id", "training_id", "employee_id", name="uq_hr_enroll_training_employee"),
    )

    id = Column(Integer, primary_key=True, index=True)
    training_id = Column(Integer, ForeignKey("hr_trainings.id", ondelete="CASCADE"), nullable=False, index=True)
    employee_id = Column(Integer, ForeignKey("hr_employees.id", ondelete="CASCADE"), nullable=False, index=True)
    status = Column(String(15), nullable=False, default="enrolled", server_default="enrolled", index=True)  # enrolled | completed | no_show
    completed_at = Column(DateTime(timezone=True), nullable=True)
    certificate_note = Column(Text, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    training = relationship("HrTraining")
    employee = relationship("HrEmployee")

    @property
    def training_title(self) -> str | None:
        return self.training.title if self.training else None

    @property
    def employee_name(self) -> str | None:
        return self.employee.full_name if self.employee else None

    @property
    def employee_code(self) -> str | None:
        return self.employee.code if self.employee else None
