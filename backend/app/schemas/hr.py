"""Human-resources schemas: job titles, grades, employees, contracts, documents, moves, shifts, attendance, biometrics, holidays, leaves, payroll, advances, approval chains, settlements, self-service, recruiting, reviews, training."""

from datetime import date, datetime
from decimal import Decimal
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator
from ..permissions import field_mask_validator

from .common import ORMModel

_EMPLOYEE_STATUSES = ("active", "probation", "suspended", "terminated")


_CONTRACT_KINDS = ("unlimited", "fixed", "temp", "part_time")


_CONTRACT_STATUSES = ("active", "expired", "terminated")


_MOVE_TYPES = ("hire", "promotion", "transfer", "salary_change", "status_change", "termination")


_DOC_TYPES = ("contract", "certificate", "id", "visa", "other")


_GENDERS = ("male", "female")


EmployeeStatus = Literal[_EMPLOYEE_STATUSES]  # type: ignore[valid-type]


class HrJobTitleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    description: Optional[str] = None
    min_salary: Optional[Decimal] = Field(default=None, ge=0)
    max_salary: Optional[Decimal] = Field(default=None, ge=0)
    is_active: bool = True


class HrJobTitleOut(ORMModel):
    id: int
    company_id: int
    name: str
    description: Optional[str] = None
    min_salary: Optional[Decimal] = None
    max_salary: Optional[Decimal] = None
    is_active: bool
    created_at: datetime


class HrGradeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    min_salary: Optional[Decimal] = Field(default=None, ge=0)
    max_salary: Optional[Decimal] = Field(default=None, ge=0)
    is_active: bool = True


class HrGradeOut(ORMModel):
    id: int
    company_id: int
    name: str
    min_salary: Optional[Decimal] = None
    max_salary: Optional[Decimal] = None
    is_active: bool
    created_at: datetime



class HrEmployeeLedgerOut(BaseModel):
    employee_id: int
    employee_name: str
    total_earned: float
    total_advances_pending: float
    balance: float
    payslips: List[dict]


class HrEmployeeCreate(BaseModel):
    full_name: str = Field(min_length=1, max_length=200)
    code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    national_id: Optional[str] = Field(default=None, max_length=40)
    insurance_number: Optional[str] = Field(default=None, max_length=40)
    gender: Optional[Literal["male", "female"]] = None
    birth_date: Optional[date] = None
    nationality: Optional[str] = Field(default=None, max_length=80)
    phone: Optional[str] = Field(default=None, max_length=40)
    email: Optional[str] = Field(default=None, max_length=150)
    address: Optional[str] = None
    department_id: Optional[int] = None
    job_title_id: Optional[int] = None
    grade_id: Optional[int] = None
    branch_id: Optional[int] = None
    manager_id: Optional[int] = None
    user_id: Optional[int] = None  # ربط اختياري بحساب دخول (خدمة الموظف ESS)
    hire_date: Optional[date] = None
    basic_salary: Optional[Decimal] = Field(default=None, ge=0)
    bank_account: Optional[str] = Field(default=None, max_length=60)
    status: EmployeeStatus = "active"
    notes: Optional[str] = None


class HrEmployeeUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    national_id: Optional[str] = Field(default=None, max_length=40)
    insurance_number: Optional[str] = Field(default=None, max_length=40)
    gender: Optional[Literal["male", "female"]] = None
    birth_date: Optional[date] = None
    nationality: Optional[str] = Field(default=None, max_length=80)
    phone: Optional[str] = Field(default=None, max_length=40)
    email: Optional[str] = Field(default=None, max_length=150)
    address: Optional[str] = None
    department_id: Optional[int] = None
    job_title_id: Optional[int] = None
    grade_id: Optional[int] = None
    branch_id: Optional[int] = None
    manager_id: Optional[int] = None
    user_id: Optional[int] = None
    basic_salary: Optional[Decimal] = Field(default=None, ge=0)
    bank_account: Optional[str] = Field(default=None, max_length=60)
    status: Optional[EmployeeStatus] = None
    terminated_at: Optional[date] = None
    termination_reason: Optional[str] = None
    notes: Optional[str] = None
    is_active: Optional[bool] = None


class HrEmployeeOut(ORMModel):
    id: int
    company_id: int
    code: str
    full_name: str
    national_id: Optional[str] = None
    insurance_number: Optional[str] = None
    gender: Optional[str] = None
    birth_date: Optional[date] = None
    nationality: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    address: Optional[str] = None
    department_id: Optional[int] = None
    department_name: Optional[str] = None
    job_title_id: Optional[int] = None
    job_title_name: Optional[str] = None
    grade_id: Optional[int] = None
    branch_id: Optional[int] = None
    branch_name: Optional[str] = None
    manager_id: Optional[int] = None
    manager_name: Optional[str] = None
    user_id: Optional[int] = None
    hire_date: date
    basic_salary: Optional[Decimal] = None
    bank_account: Optional[str] = None
    status: str
    terminated_at: Optional[date] = None
    termination_reason: Optional[str] = None
    notes: Optional[str] = None
    is_active: bool
    contracts_count: int = 0
    created_at: datetime


class HrEmployeeDetailOut(HrEmployeeOut):
    contracts: List["HrContractOut"] = []
    documents: List["HrDocumentOut"] = []
    moves: List["HrEmployeeMoveOut"] = []


class HrContractCreate(BaseModel):
    kind: Literal["unlimited", "fixed", "temp", "part_time"] = "unlimited"
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    basic_salary: Optional[Decimal] = Field(default=None, ge=0)
    status: Literal["active", "expired", "terminated"] = "active"
    notes: Optional[str] = None


class HrContractUpdate(BaseModel):
    kind: Optional[Literal["unlimited", "fixed", "temp", "part_time"]] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    basic_salary: Optional[Decimal] = Field(default=None, ge=0)
    status: Optional[Literal["active", "expired", "terminated"]] = None
    notes: Optional[str] = None


class HrContractOut(ORMModel):
    id: int
    company_id: int
    employee_id: int
    code: str
    kind: str
    start_date: date
    end_date: Optional[date] = None
    basic_salary: Optional[Decimal] = None
    status: str
    notes: Optional[str] = None
    created_at: datetime

    _mask_basic_salary = field_validator("basic_salary", mode="before")(
        field_mask_validator("HrContract", "basic_salary")
    )


class HrDocumentCreate(BaseModel):
    doc_type: Literal["contract", "certificate", "id", "visa", "other"] = "other"
    title: str = Field(min_length=1, max_length=200)
    issue_date: Optional[date] = None
    expiry_date: Optional[date] = None
    notes: Optional[str] = None


class HrDocumentOut(ORMModel):
    id: int
    company_id: int
    employee_id: int
    doc_type: str
    title: str
    issue_date: Optional[date] = None
    expiry_date: Optional[date] = None
    has_file: bool = False
    file_name: Optional[str] = None
    notes: Optional[str] = None
    created_at: datetime


class HrEmployeeMoveCreate(BaseModel):
    move_type: Literal["hire", "promotion", "transfer", "salary_change", "status_change", "termination"]
    effective_date: Optional[date] = None
    to_department_id: Optional[int] = None
    to_job_title_id: Optional[int] = None
    to_salary: Optional[Decimal] = Field(default=None, ge=0)
    new_status: Optional[EmployeeStatus] = None
    reason: Optional[str] = None


class HrEmployeeMoveOut(ORMModel):
    id: int
    company_id: int
    employee_id: int
    move_type: str
    effective_date: date
    to_department_id: Optional[int] = None
    to_department_name: Optional[str] = None
    to_job_title_id: Optional[int] = None
    to_job_title_name: Optional[str] = None
    from_salary: Optional[Decimal] = None
    to_salary: Optional[Decimal] = None
    reason: Optional[str] = None
    created_at: datetime


_HHMM_PATTERN = r"^([01][0-9]|2[0-3]):[0-5][0-9]$"


_TIME_FIELD = Field(default=None, pattern=_HHMM_PATTERN)


class HrShiftCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    start_time: str = Field(pattern=_HHMM_PATTERN)
    end_time: str = Field(pattern=_HHMM_PATTERN)
    grace_minutes: int = Field(default=15, ge=0, le=240)
    cross_midnight: bool = False
    is_active: bool = True


class HrShiftOut(ORMModel):
    id: int
    company_id: int
    name: str
    start_time: str
    end_time: str
    grace_minutes: int
    cross_midnight: bool
    is_active: bool
    created_at: datetime


class HrShiftUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    grace_minutes: Optional[int] = Field(default=None, ge=0, le=240)
    cross_midnight: Optional[bool] = None
    is_active: Optional[bool] = None


class HrShiftAssignmentSet(BaseModel):
    """إسناد وردية لموظف؛ employee_id موجود → استبدال الوردية الحالية."""
    employee_id: int
    shift_id: Optional[int] = None  # None = إزالة الإسناد


class HrShiftAssignmentOut(ORMModel):
    id: int
    company_id: int
    employee_id: int
    employee_name: Optional[str] = None
    shift_id: int
    shift_name: Optional[str] = None
    created_at: datetime


class HrAttendanceCreate(BaseModel):
    employee_id: int
    work_date: date
    status: Literal["present", "late", "absent", "excused"] = "present"
    check_in: Optional[str] = _TIME_FIELD
    check_out: Optional[str] = _TIME_FIELD
    overtime_type: Optional[Literal["day", "night", "holiday"]] = "day"
    overtime_approved: bool = True
    notes: Optional[str] = None


class HrAttendanceUpdate(BaseModel):
    status: Optional[Literal["present", "late", "absent", "excused"]] = None
    check_in: Optional[str] = _TIME_FIELD
    check_out: Optional[str] = _TIME_FIELD
    overtime_type: Optional[Literal["day", "night", "holiday"]] = None
    overtime_approved: Optional[bool] = None
    notes: Optional[str] = None


class HrAttendanceOut(ORMModel):
    id: int
    company_id: int
    employee_id: int
    employee_name: Optional[str] = None
    employee_code: Optional[str] = None
    work_date: date
    status: str
    check_in: Optional[str] = None
    check_out: Optional[str] = None
    late_minutes: int
    overtime_minutes: int
    overtime_type: Optional[str] = "day"
    overtime_approved: bool = True
    source: str
    notes: Optional[str] = None
    created_at: datetime


class BiometricDeviceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    device_model: Optional[str] = "ZKTeco"
    ip_address: str = Field(min_length=7, max_length=45)
    port: int = Field(default=4370, ge=1, le=65535)
    serial_number: Optional[str] = None
    comm_key: Optional[str] = "0"
    branch_id: Optional[int] = None
    is_active: bool = True


class BiometricDeviceUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    device_model: Optional[str] = None
    ip_address: Optional[str] = Field(default=None, min_length=7, max_length=45)
    port: Optional[int] = Field(default=None, ge=1, le=65535)
    serial_number: Optional[str] = None
    comm_key: Optional[str] = None
    branch_id: Optional[int] = None
    is_active: Optional[bool] = None


class BiometricDeviceOut(ORMModel):
    id: int
    company_id: int
    name: str
    device_model: Optional[str] = None
    ip_address: str
    port: int
    serial_number: Optional[str] = None
    comm_key: Optional[str] = None
    branch_id: Optional[int] = None
    is_active: bool
    last_sync_at: Optional[datetime] = None
    last_status: str
    created_at: datetime


class BiometricPunchIn(BaseModel):
    employee_code: str
    timestamp: datetime
    punch_type: Optional[Literal["check_in", "check_out", "auto"]] = "auto"


class BiometricBatchPush(BaseModel):
    device_id: Optional[int] = None
    serial_number: Optional[str] = None
    punches: List[BiometricPunchIn]


class BiometricSyncSummary(BaseModel):
    device_id: Optional[int] = None
    total_received: int
    matched_punches: int
    attendance_records_created: int
    attendance_records_updated: int
    unmatched_employee_codes: List[str]


class HrHolidayCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    holiday_date: date
    notes: Optional[str] = None


class HrHolidayOut(ORMModel):
    id: int
    company_id: int
    name: str
    holiday_date: date
    notes: Optional[str] = None
    created_at: datetime


class HrLeaveTypeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    days_per_year: Decimal = Field(default=Decimal("0"), ge=0, le=3650)
    is_paid: bool = True
    carry_over_days: Decimal = Field(default=Decimal("0"), ge=0, le=365)
    is_active: bool = True


class HrLeaveTypeUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    days_per_year: Optional[Decimal] = Field(default=None, ge=0, le=3650)
    is_paid: Optional[bool] = None
    carry_over_days: Optional[Decimal] = Field(default=None, ge=0, le=365)
    is_active: Optional[bool] = None


class HrLeaveTypeOut(ORMModel):
    id: int
    company_id: int
    name: str
    days_per_year: Decimal
    is_paid: bool
    carry_over_days: Decimal
    is_active: bool
    created_at: datetime


class HrLeaveRequestCreate(BaseModel):
    employee_id: int
    leave_type_id: int
    from_date: date
    to_date: date
    reason: Optional[str] = None


class HrLeaveDecision(BaseModel):
    decision_note: Optional[str] = None


class HrLeaveRequestOut(ORMModel):
    id: int
    approval_level: int = 0
    company_id: int
    employee_id: int
    employee_name: Optional[str] = None
    employee_code: Optional[str] = None
    leave_type_id: int
    leave_type_name: Optional[str] = None
    from_date: date
    to_date: date
    days: Decimal
    status: str
    reason: Optional[str] = None
    decision_note: Optional[str] = None
    decided_at: Optional[datetime] = None
    created_at: datetime


class HrLeaveBalanceAdjust(BaseModel):
    """تعديل يدوي للرصيد (تسييب رصيد الأول من سنة مالية أو إضافة مفردات)."""
    entitled_days: Optional[Decimal] = Field(default=None, ge=0, le=3650)
    carried_days: Optional[Decimal] = Field(default=None, ge=0, le=365)


class HrLeaveBalanceOut(ORMModel):
    id: int
    company_id: int
    employee_id: int
    employee_name: Optional[str] = None
    employee_code: Optional[str] = None
    leave_type_id: int
    leave_type_name: Optional[str] = None
    year: int
    entitled_days: Decimal
    carried_days: Decimal
    used_days: Decimal
    remaining_days: Decimal


_MONEY = Field(default=None, ge=0)


class HrSalaryComponentCreate(BaseModel):
    employee_id: int
    category: Literal["earning", "deduction"] = "earning"
    name: str = Field(min_length=1, max_length=100)
    amount_mode: Literal["fixed", "percent_of_base"] = "fixed"
    fixed_amount: Optional[Decimal] = Field(default=None, ge=0, le=10**12)
    percent_value: Optional[Decimal] = Field(default=None, ge=0, le=100)
    is_active: bool = True
    notes: Optional[str] = None


class HrSalaryComponentUpdate(BaseModel):
    category: Optional[Literal["earning", "deduction"]] = None
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    amount_mode: Optional[Literal["fixed", "percent_of_base"]] = None
    fixed_amount: Optional[Decimal] = Field(default=None, ge=0, le=10**12)
    percent_value: Optional[Decimal] = Field(default=None, ge=0, le=100)
    is_active: Optional[bool] = None
    notes: Optional[str] = None


class HrSalaryComponentOut(ORMModel):
    id: int
    company_id: int
    employee_id: int
    employee_name: Optional[str] = None
    category: str
    name: str
    amount_mode: str
    fixed_amount: Optional[Decimal] = None
    percent_value: Optional[Decimal] = None
    is_active: bool
    notes: Optional[str] = None
    created_at: datetime


class HrPayrollRunCreate(BaseModel):
    year: int = Field(ge=2000, le=2999)
    month: int = Field(ge=1, le=12)
    note: Optional[str] = None


class HrPayrollRunPost(BaseModel):
    note: Optional[str] = None


class HrPayrollRunPay(BaseModel):
    """صرف مسير مُرحَّل نقديًا: خزينة أو بنك — القيد يقفل رواتب مستحقة 2140."""
    safe_id: Optional[int] = None
    bank_id: Optional[int] = None
    paid_on: Optional[date] = None
    note: Optional[str] = None


class HrPayrollRunOut(ORMModel):
    id: int
    company_id: int
    year: int
    month: int
    status: str
    note: Optional[str] = None
    employees_count: int
    total_gross: Decimal
    total_deductions: Decimal
    total_net: Decimal
    journal_entry_id: Optional[int] = None
    posted_at: Optional[datetime] = None
    created_at: datetime
    # سند الصرف (مشتق من وجود سند غير ملغي بمرجع HRPAY-{run_id}) — attribute عابر تضبطه نقاط النهاية
    paid_payment_id: Optional[int] = None


class HrPayslipLineOut(ORMModel):
    id: int
    company_id: int
    payslip_id: int
    category: str
    name: str
    amount: Decimal
    notes: Optional[str] = None


class HrPayslipOut(ORMModel):
    id: int
    company_id: int
    run_id: int
    employee_id: int
    employee_name: Optional[str] = None
    employee_code: Optional[str] = None
    base_salary: Optional[Decimal] = None
    absent_days: int
    unpaid_leave_days: Decimal
    absence_deduction: Optional[Decimal] = None
    total_earnings: Optional[Decimal] = None
    total_deductions: Optional[Decimal] = None
    net_pay: Optional[Decimal] = None
    notes: Optional[str] = None

    _mask_base_salary = field_validator("base_salary", mode="before")(
        field_mask_validator("HrPayslip", "base_salary")
    )
    _mask_absence_deduction = field_validator("absence_deduction", mode="before")(
        field_mask_validator("HrPayslip", "absence_deduction")
    )
    _mask_total_earnings = field_validator("total_earnings", mode="before")(
        field_mask_validator("HrPayslip", "total_earnings")
    )
    _mask_total_deductions = field_validator("total_deductions", mode="before")(
        field_mask_validator("HrPayslip", "total_deductions")
    )
    _mask_net_pay = field_validator("net_pay", mode="before")(
        field_mask_validator("HrPayslip", "net_pay")
    )


class HrAdvanceCreate(BaseModel):
    employee_id: int
    amount: Decimal = Field(gt=0, le=10**12)
    installments_count: int = Field(ge=1, le=240)
    start_year: int = Field(ge=2000, le=2999)
    start_month: int = Field(ge=1, le=12)
    notes: Optional[str] = None


class HrAdvanceUpdate(BaseModel):
    """تعليل/إستئناف/إلغاء السلفة فقط — القيمة والأقساط مقفلَتان للنفاذية المالية."""
    status: Literal["active", "completed", "cancelled"]
    notes: Optional[str] = None


class HrApprovalChainLevelIn(BaseModel):
    level: int = Field(gt=0)
    approver_user_id: Optional[int] = None
    approver_role: Optional[Literal["manager", "admin"]] = None


class HrApprovalChainLevelOut(BaseModel):
    level: int
    approver_user_id: Optional[int] = None
    approver_username: Optional[str] = None
    approver_role: Optional[str] = None


class HrApprovalLimitUserRow(BaseModel):
    id: int
    username: str


class HrApprovalChainPage(BaseModel):
    entity_type: str = "leave"
    levels: List[HrApprovalChainLevelOut] = []
    users: List[HrApprovalLimitUserRow] = []


class HrApprovalChainIn(BaseModel):
    levels: List[HrApprovalChainLevelIn] = []


class HrApprovalStepRow(BaseModel):
    level: int
    approver_username: Optional[str] = None
    decision: str
    notes: Optional[str] = None
    created_at: Optional[str] = None


class HrSalaryComponentBulkIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)  # اسم البند (مثل التأمينات الاجتماعية)
    category: Literal["earning", "deduction"] = "deduction"
    percent_value: Optional[float] = Field(default=None, ge=0, le=100)
    is_active: Optional[bool] = None


class HrSalaryComponentBulkOut(BaseModel):
    updated_count: int = 0


class HrSeedEgComponentsIn(BaseModel):
    employee_ids: Optional[List[int]] = None  # فارغ = كل الموظفين النشطين


class HrSeedEgComponentsOut(BaseModel):
    created_count: int = 0
    skipped_count: int = 0
    employees: int = 0


class HrApprovalLimitPage(BaseModel):
    limits: List["HrApprovalLimitOut"] = []
    users: List[HrApprovalLimitUserRow] = []


class HrApprovalLimitOut(ORMModel):
    user_id: int
    username: str
    max_amount: float


class HrApprovalLimitIn(BaseModel):
    max_amount: Optional[float] = None  # NULL = إلغاء الحد (غير محدود)


class HrAttendanceImportRowIn(BaseModel):
    employee_code: str = Field(min_length=1, max_length=50)
    work_date: date
    check_in: Optional[str] = None
    check_out: Optional[str] = None
    status: Optional[Literal["present", "late", "absent", "excused"]] = None


class HrAttendanceImportIn(BaseModel):
    rows: List[HrAttendanceImportRowIn] = Field(min_length=1)
    dry_run: bool = False  # فحص بلا كتابة: يعيد العدّادات والأخطاء والتكرار قبل التطبيق


class HrAttendanceImportOut(BaseModel):
    created: int = 0
    updated: int = 0
    duplicates: int = 0  # صفوف مكررة داخل الطلب (نفس الموظف/اليوم) — يُطبَّق أولها فقط
    errors: List[str] = []
    preview: bool = False


class HrAdvanceOut(ORMModel):
    id: int
    company_id: int
    employee_id: int
    employee_name: Optional[str] = None
    employee_code: Optional[str] = None
    amount: Decimal
    installments_count: int
    start_year: int
    start_month: int
    status: str
    notes: Optional[str] = None
    created_at: datetime


class HrSettlementCreate(BaseModel):
    note: Optional[str] = None


class HrOvertimeReview(BaseModel):
    approved: bool


class HrSettlementOut(ORMModel):
    id: int
    company_id: int
    employee_id: int
    employee_name: Optional[str] = None
    employee_code: Optional[str] = None
    status: str = "draft"
    journal_entry_id: Optional[int] = None
    termination_date: date
    service_days: int
    service_years: Decimal
    eosb_days: Decimal
    eosb_amount: Decimal
    unused_leave_days: Decimal
    unused_leave_amount: Decimal
    advances_remaining: Decimal
    total_due: Decimal
    note: Optional[str] = None
    created_at: datetime


class HrMeEmployeeOut(ORMModel):
    id: int
    code: str
    full_name: str
    department_name: Optional[str] = None
    job_title_name: Optional[str] = None
    branch_name: Optional[str] = None
    manager_name: Optional[str] = None
    hire_date: date
    status: str


class HrAttendanceCorrectionCreate(BaseModel):
    work_date: date
    requested_check_in: Optional[str] = _TIME_FIELD
    requested_check_out: Optional[str] = _TIME_FIELD
    reason: str = Field(min_length=5, max_length=1000)


class HrCorrectionDecision(BaseModel):
    decision_note: Optional[str] = None


class HrAttendanceCorrectionOut(ORMModel):
    id: int
    company_id: int
    employee_id: int
    employee_name: Optional[str] = None
    employee_code: Optional[str] = None
    work_date: date
    requested_check_in: Optional[str] = None
    requested_check_out: Optional[str] = None
    reason: str
    status: str
    decision_note: Optional[str] = None
    applied_attendance_id: Optional[int] = None
    decided_at: Optional[datetime] = None
    created_at: datetime


class HrMeLeaveRequestCreate(BaseModel):
    leave_type_id: int
    from_date: date
    to_date: date
    reason: Optional[str] = None


class HrMePayslipOut(ORMModel):
    id: int
    run_id: int
    year: int
    month: int
    run_status: str
    base_salary: Decimal
    total_earnings: Decimal
    total_deductions: Decimal
    net_pay: Decimal


ApplicantStage = Literal["applied", "screening", "interview", "offer", "hired", "rejected"]


PostingStatus = Literal["open", "on_hold", "closed", "filled"]


EmploymentType = Literal["full_time", "part_time", "contract", "internship"]


class HrJobPostingCreate(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    department_id: Optional[int] = None
    branch_id: Optional[int] = None
    openings: int = Field(default=1, ge=1, le=100)
    employment_type: EmploymentType = "full_time"
    description: Optional[str] = None


class HrJobPostingUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=3, max_length=200)
    department_id: Optional[int] = None
    branch_id: Optional[int] = None
    openings: Optional[int] = Field(default=None, ge=1, le=100)
    employment_type: Optional[EmploymentType] = None
    description: Optional[str] = None
    status: Optional[PostingStatus] = None


class HrJobPostingOut(ORMModel):
    id: int
    company_id: int
    code: str
    title: str
    department_name: Optional[str] = None
    branch_name: Optional[str] = None
    openings: int
    employment_type: str
    description: Optional[str] = None
    status: str
    hired_count: int
    closed_at: Optional[datetime] = None
    created_at: datetime


class HrApplicantCreate(BaseModel):
    full_name: str = Field(min_length=3, max_length=200)
    email: str = Field(min_length=5, max_length=150)
    phone: Optional[str] = Field(default=None, max_length=40)
    source: Optional[str] = Field(default=None, max_length=50)
    resume_text: Optional[str] = None
    rating: Optional[int] = Field(default=None, ge=1, le=5)


class HrApplicantUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=3, max_length=200)
    email: Optional[str] = Field(default=None, min_length=5, max_length=150)
    phone: Optional[str] = Field(default=None, max_length=40)
    source: Optional[str] = Field(default=None, max_length=50)
    resume_text: Optional[str] = None
    rating: Optional[int] = Field(default=None, ge=1, le=5)
    note: Optional[str] = None


class HrApplicantOut(ORMModel):
    id: int
    company_id: int
    posting_id: int
    posting_title: Optional[str] = None
    posting_code: Optional[str] = None
    full_name: str
    email: str
    phone: Optional[str] = None
    source: Optional[str] = None
    resume_text: Optional[str] = None
    stage: str
    rating: Optional[int] = None
    note: Optional[str] = None
    hired_employee_id: Optional[int] = None
    decided_at: Optional[datetime] = None
    created_at: datetime


class HrApplicantHire(BaseModel):
    """تحويل متقدم إلى موظف (اختياري — الملء الآلي إن لم يحدد)."""
    job_title_id: Optional[int] = None
    basic_salary: Optional[Decimal] = Field(default=None, ge=0)
    hire_date: Optional[date] = None


class HrReviewCycleCreate(BaseModel):
    name: str = Field(min_length=3, max_length=100)
    period_start: date
    period_end: date


class HrReviewCycleOut(ORMModel):
    id: int
    company_id: int
    name: str
    period_start: date
    period_end: date
    status: str
    closed_at: Optional[datetime] = None
    created_at: datetime


class HrReviewCreate(BaseModel):
    employee_id: int
    quality: int = Field(ge=1, le=5)
    commitment: int = Field(ge=1, le=5)
    teamwork: int = Field(ge=1, le=5)
    initiative: int = Field(ge=1, le=5)
    comment: Optional[str] = None


class HrReviewUpdate(BaseModel):
    quality: Optional[int] = Field(default=None, ge=1, le=5)
    commitment: Optional[int] = Field(default=None, ge=1, le=5)
    teamwork: Optional[int] = Field(default=None, ge=1, le=5)
    initiative: Optional[int] = Field(default=None, ge=1, le=5)
    comment: Optional[str] = None


class HrReviewOut(ORMModel):
    id: int
    company_id: int
    cycle_id: int
    employee_id: int
    employee_name: Optional[str] = None
    employee_code: Optional[str] = None
    quality: int
    commitment: int
    teamwork: int
    initiative: int
    score: Decimal
    comment: Optional[str] = None
    reviewed_by: Optional[int] = None
    reviewed_at: datetime


class HrTrainingCreate(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    provider: Optional[str] = Field(default=None, max_length=150)
    location: Optional[str] = Field(default=None, max_length=150)
    from_date: date
    to_date: date
    cost: Decimal = Field(default=Decimal("0"), ge=0)
    notes: Optional[str] = None


class HrTrainingUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=3, max_length=200)
    provider: Optional[str] = Field(default=None, max_length=150)
    location: Optional[str] = Field(default=None, max_length=150)
    from_date: Optional[date] = None
    to_date: Optional[date] = None
    cost: Optional[Decimal] = Field(default=None, ge=0)
    notes: Optional[str] = None


class HrTrainingOut(ORMModel):
    id: int
    company_id: int
    code: str
    title: str
    provider: Optional[str] = None
    location: Optional[str] = None
    from_date: date
    to_date: date
    cost: Decimal
    notes: Optional[str] = None
    enrollments_count: int = 0
    created_at: datetime


class HrEnrollmentCreate(BaseModel):
    employee_id: int


class HrEnrollmentOut(ORMModel):
    id: int
    company_id: int
    training_id: int
    training_title: Optional[str] = None
    employee_id: int
    employee_name: Optional[str] = None
    employee_code: Optional[str] = None
    status: str
    completed_at: Optional[datetime] = None
    certificate_note: Optional[str] = None
    created_at: datetime


class HrEnrollmentDecision(BaseModel):
    certificate_note: Optional[str] = None


class HrAnalytics(BaseModel):
    """لوحة HR التحليلية — أرقام مجمعة للشهر/السنة الحالية."""
    attendance: dict
    leaves: dict
    turnover: dict
    payroll: dict
    recruiting: dict
    talent: dict
