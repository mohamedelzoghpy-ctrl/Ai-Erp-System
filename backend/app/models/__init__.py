"""SQLAlchemy models for the ERP: inventory, orders, parties, payments and users.

Split from the former single app/models.py into domain modules; every public
name of that module is re-exported here explicitly.
"""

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

from .accounting import (
    Budget,
    BudgetLine,
    ChartAccount,
    CostCenter,
    FiscalPeriod,
    FiscalYear,
    FixedAsset,
    JournalEntry,
    JournalItem,
    RecurringJournal,
)
from .auth import (
    AccessSection,
    AccessSectionPermission,
    Permission,
    User,
    UserBranchAccess,
    UserCompanyMembership,
    UserPermissionOverride,
    UserSectionAccess,
    UserWarehouseAccess,
)
from .common import TenantOwned
from .crm import CrmActivity, CrmLead
from .eta import (
    EtaArchive,
    EtaDevice,
    EtaIncomingDocument,
    EtaSubmission,
)
from .hr import (
    APPLICANT_STAGES,
    BiometricDevice,
    BiometricLog,
    HrAdvance,
    HrAdvanceApprovalLimit,
    HrApprovalChain,
    HrApprovalStep,
    HrAttendance,
    HrAttendanceCorrection,
    HrContract,
    HrDocument,
    HrEmployee,
    HrEmployeeMove,
    HrGrade,
    HrHoliday,
    HrJobApplicant,
    HrJobPosting,
    HrJobTitle,
    HrLeaveBalance,
    HrLeaveRequest,
    HrLeaveType,
    HrPayrollRun,
    HrPayslip,
    HrPayslipLine,
    HrPerformanceReview,
    HrReviewCycle,
    HrSalaryComponent,
    HrSettlement,
    HrShift,
    HrShiftAssignment,
    HrTraining,
    HrTrainingEnrollment,
    JOB_POSTING_STATUSES,
)
from .manufacturing import (
    BatchQcResult,
    Bom,
    BomItem,
    BomOperation,
    ProductionBatch,
    ProductionConsumption,
    ProductionCost,
    ProductionDowntime,
    ProductionLine,
    ProductionOrder,
    ProductionOrderItem,
    ProductionOrderOperation,
    QcParameter,
    QcProductRequirement,
    QcTemplate,
    SubcontractCustody,
    WorkCenter,
)
from .masterdata import (
    Currency,
    Customer,
    PriceList,
    PriceListItem,
    Product,
    ProductBarcode,
    RepDevice,
    RepNotification,
    SalesRep,
    SalesRepBranchAccess,
    Supplier,
    Warehouse,
)
from .orders import (
    ProductionByProduct,
    PurchaseOrder,
    PurchaseOrderItem,
    SalesOrder,
    SalesOrderItem,
)
from .payments import (
    Bank,
    BankStatementLine,
    Cheque,
    Payment,
    PaymentCategory,
    RepCommissionRun,
    RepCommissionRunLine,
    Safe,
    TaxBracket,
    TaxSetting,
    WithholdingCode,
)
from .platform import (
    AlertRule,
    Attachment,
    AuditLog,
    DocTemplate,
    ErrorLog,
    NotificationChannel,
    SavedReport,
    UserDocTemplate,
    UserNotification,
    UserNotificationPref,
)
from .returns import (
    PurchaseReturn,
    PurchaseReturnItem,
    SalesReturn,
    SalesReturnItem,
    Shift,
)
from .inventory_history import InventoryDay
from .stock import (
    AdjustmentReason,
    ConsumptionLot,
    ProductSerial,
    ProductStock,
    StockLot,
    TransferTrace,
    StockMovement,
    StockReservation,
    StockTransfer,
    StockTransferItem,
    Stocktake,
    StocktakeLine,
)
from .tenancy import Branch, Company, Department

# The domain modules above are implementation details: `from .x import ...` binds
# each submodule as an attribute of this package. Pop those attributes so the
# package's public namespace stays exactly what the pre-split app/models.py had.
for _submodule_name in (
    "accounting",
    "auth",
    "common",
    "crm",
    "eta",
    "hr",
    "manufacturing",
    "masterdata",
    "orders",
    "payments",
    "platform",
    "returns",
    "stock",
    "tenancy",
):
    globals().pop(_submodule_name, None)
del _submodule_name
