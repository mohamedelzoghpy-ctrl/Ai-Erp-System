"""أوامر التصنيع — حزمة مقسّمة: الإدارة، التصنيع الخارجي، التنفيذ، الجودة، التتبع، MRP والتكلفة.

مقسّمة من orders.py (تدقيق 2026-11-21) مع الحفاظ على ترتيب تسجيل المسارات نفسه، وتُعاد تصدير كل الأسماء العامة من هنا حتى لا يتغير app.main ولا manufacturing/__init__."""

from .common import (
    APIRouter,
    AccountingEngine,
    COST_ACCOUNT,
    COST_LABEL,
    Decimal,
    Depends,
    HTTPException,
    INVENTORY_CODE,
    IntegrityError,
    List,
    Optional,
    Query,
    Response,
    SCRAP_CODE,
    Session,
    VARIANCE_CODE,
    WIP_CODE,
    audit,
    date,
    datetime,
    db_byproducts,
    dec,
    func,
    get_current_user,
    get_db,
    link_party_coa,
    local_today,
    models,
    move_stock,
    or_,
    os,
    paginate,
    production_orders,
    q3,
    require_manager,
    schemas,
    seed_default_coa,
    status,
    stock,
    stock_available,
    timedelta,
    timezone,
    unique_code,
)

from . import planning as _planning  # noqa: F401
from .crud import (
    list_production_orders,
    schedule_production_order,
    create_production_order,
    get_production_order,
    manufacturing_report,
)
from .subcontract import (
    subcontract_send,
    subcontract_return,
    subcontract_custody_for_order,
)
from .execution import (
    issue_production_order,
    issue_operation_materials,
    operation_progress,
    produce_batch,
    close_production_order,
    fg_return,
    material_return,
)
from .quality import (
    production_variances,
    qc_production_batch,
    scrape_production_order,
    wip_report,
    list_child_orders,
    cancel_production_order,
    cancel_running_order,
    materials_availability,
)
from .trace import (
    trace_batch,
    trace_forward_lot,
    subcontract_custody_report,
    work_centers_performance,
    order_consumption_lots,
)
from .mrp import (
    mrp_suggestions,
    mrp_aggregate,
    mrp_execute,
)
from .costs import (
    print_production_card,
    add_production_cost,
    delete_production_cost,
    delete_production_order,
)

for _mod in (
    'common',
    'crud',
    'subcontract',
    'execution',
    'quality',
    'trace',
    'mrp',
    'costs',
):
    globals().pop(_mod, None)
