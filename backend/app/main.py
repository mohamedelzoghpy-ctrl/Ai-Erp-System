"""FastAPI entry point. Run from the backend/ folder:

    uvicorn app.main:app --reload
"""

import os
import traceback as _traceback
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import models  # noqa: F401  (importing registers the tables on Base.metadata)
from .database import Base, engine, get_db
from .deps import get_current_user
from .errorlog import log_error, retention_loop, setup_error_logging, sanitize_body
from .permissions import permission_gate, seed_all
from .routers import access, attachments, backups, currencies, price_lists, audit as audit_router, auth, bank_statements, eta as eta_router, cheques, coa, cost_centers, crm, data_io, departments, documents, doctemplates, fixed_assets, fiscal_years, general_ledger, hr, journal_entries, lots, manufacturing, pos, qc, incoming_stock, outgoing_stock, recurring_journals, reports, reports_analytics, reports_fin, returns, reps, shifts, stocktakes, taxes, transfers, budgets, masterdata, notification_channels, notifications, orders, payments, products, tenancy, safes_banks, sync
from .routers import errorlog as errorlog_router


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Create missing tables automatically at startup (handy for development).
    # Schema should be managed with Alembic migrations: set AUTO_CREATE_TABLES=true explicitly for dev.
    if os.getenv("AUTO_CREATE_TABLES", "false").lower() not in ("0", "false", "no"):
        Base.metadata.create_all(bind=engine)
    # بذر كتالوج الصلاحيات والأقسام النظامية لكل شركة (idempotent).
    try:
        seed_all(engine)
    except Exception as exc:  # noqa: BLE001 — البذر لا يُسقط الإقلاع
        print(f"[permissions] seed skipped: {exc}")
    # زرع الأشكال الجاهزة لنماذج المستندات (4 لكل نوع — idempotent، لا يمس ما أنشأه المستخدم).
    try:
        from .database import SessionLocal as _SL
        from .doctemplates import seed_all_companies
        _s = _SL()
        try:
            n = seed_all_companies(_s)
            if n:
                print(f"[doctemplates] seeded {n} preset templates")
        finally:
            _s.close()
    except Exception as exc:  # noqa: BLE001 — الزرع لا يُسقط الإقلاع
        print(f"[doctemplates] seed skipped: {exc}")
    # النسخ JSON التلقائية المجدولة (كل ساعتين، احتفاظ بأحدث 10 — لا تمس اليدوية).
    import threading as _threading
    from .routers.backups import _auto_json_backup_loop
    _threading.Thread(target=_auto_json_backup_loop, daemon=True, name="auto-json-backup").start()
    # تقييم قواعد التنبيه النشطة تلقائيًا (كل 6 ساعات — ALERTS_INTERVAL_SECONDS).
    from .scheduler import _alerts_scheduler_loop
    _threading.Thread(target=_alerts_scheduler_loop, daemon=True, name="alerts-scheduler").start()
    # سجل الأخطاء: ملفات دوارة + تنظيف يومي للأرشيف القديم (ERROR_LOG_RETENTION_DAYS=90)
    setup_error_logging()
    _threading.Thread(target=retention_loop, daemon=True, name="errorlog-retention").start()
    yield


_docs = os.getenv("ENABLE_DOCS", "true").lower() not in ("0", "false", "no")

app = FastAPI(
    title="MOZAD ERP",
    description="ERP: inventory, purchasing, customers, suppliers and sales.",
    version="0.7.0",
    lifespan=lifespan,
    # البوابة المركزية للصلاحيات: تعمل على كل مسار — المصادقة + صلاحية المسار المعلنة.
    dependencies=[Depends(permission_gate)],
    # Interactive docs are handy in development; set ENABLE_DOCS=false in production.
    docs_url="/docs" if _docs else None,
    redoc_url="/redoc" if _docs else None,
    openapi_url="/openapi.json" if _docs else None,
)


@app.middleware("http")
async def add_request_id(request: Request, call_next):
    """Attach a correlation ID to every request and response for support diagnostics."""
    request_id = uuid.uuid4().hex
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response

# Browser origins allowed to call the API, e.g. CORS_ORIGINS="http://localhost:5173,https://erp.example.com".
# Unset = no cross-origin access (same-origin / server-to-server only).
_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
if _origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Total-Count", "Content-Disposition"],
    )

app.include_router(auth.router)  # login / setup are public; user admin is protected inside
app.include_router(products.image_router)  # GET /products/{id}/image is public (serves <img> sources)
app.include_router(tenancy.platform)
app.include_router(tenancy.company)
app.include_router(departments.router)
app.include_router(reps.router)
app.include_router(sync.router)  # مزامنة تطبيق المندوبين — محمية بصلاحية sales.rep.mobile

# Every business route requires a logged-in user.
_protected = [Depends(get_current_user)]
app.include_router(crm.router, dependencies=_protected)
app.include_router(hr.router, dependencies=_protected)
app.include_router(masterdata.warehouses, dependencies=_protected)
app.include_router(masterdata.suppliers, dependencies=_protected)
app.include_router(masterdata.customers, dependencies=_protected)
app.include_router(products.router, dependencies=_protected)
app.include_router(incoming_stock.router, dependencies=_protected)
app.include_router(outgoing_stock.router, dependencies=_protected)
app.include_router(data_io.router, dependencies=_protected)
app.include_router(orders.purchases, dependencies=_protected)
app.include_router(orders.sales, dependencies=_protected)
app.include_router(pos.router, dependencies=_protected)
app.include_router(shifts.router, dependencies=_protected)
app.include_router(stocktakes.router, dependencies=_protected)
app.include_router(lots.router, dependencies=_protected)
app.include_router(qc.router, dependencies=_protected)
app.include_router(transfers.router, dependencies=_protected)
app.include_router(returns.sales_returns, dependencies=_protected)
app.include_router(returns.purchase_returns, dependencies=_protected)
app.include_router(audit_router.router, dependencies=_protected)
app.include_router(payments.payments, dependencies=_protected)
app.include_router(payments.categories, dependencies=_protected)
app.include_router(cheques.router, dependencies=_protected)
app.include_router(manufacturing.boms, dependencies=_protected)
app.include_router(manufacturing.production_orders, dependencies=_protected)
app.include_router(manufacturing.lines, dependencies=_protected)
app.include_router(manufacturing.work_centers, dependencies=_protected)
app.include_router(manufacturing.mrp, dependencies=_protected)
app.include_router(documents.router, dependencies=_protected)
app.include_router(payments.customer_accounts, dependencies=_protected)
app.include_router(payments.supplier_accounts, dependencies=_protected)
app.include_router(coa.router, dependencies=_protected)
app.include_router(safes_banks.safes, dependencies=_protected)
app.include_router(safes_banks.banks, dependencies=_protected)
app.include_router(reports.router)
app.include_router(reports_analytics.router, dependencies=_protected)
app.include_router(budgets.router, dependencies=_protected)
app.include_router(notifications.router)  # مسارات ذات — مصادقة فقط
app.include_router(notification_channels.router, dependencies=_protected)
app.include_router(reports_fin.router, dependencies=_protected)
app.include_router(cost_centers.router, dependencies=_protected)
app.include_router(fiscal_years.router, dependencies=_protected)
app.include_router(recurring_journals.router, dependencies=_protected)
app.include_router(attachments.router, dependencies=_protected)
app.include_router(bank_statements.router, dependencies=_protected)
app.include_router(eta_router.router, dependencies=_protected)
app.include_router(taxes.router, dependencies=_protected)
app.include_router(backups.router, dependencies=_protected)
app.include_router(price_lists.router, dependencies=_protected)
app.include_router(currencies.router, dependencies=_protected)
app.include_router(general_ledger.router, dependencies=_protected)
app.include_router(journal_entries.router, dependencies=_protected)
app.include_router(fixed_assets.router, dependencies=_protected)
app.include_router(access.router)  # إدارة الصلاحيات — محمي داخلياً بـ permissions_manage
app.include_router(doctemplates.router, dependencies=_protected)  # نماذج المستندات: إدارة المدراء + الحل للمستخدم
app.include_router(errorlog_router.router)  # سجل الأخطاء: تصفح المدراء + نقطة استقبال العملاء العامة


# ---------------------------------------------------------------- التقاط الأخطاء في سجل دائم
async def _log_request_error(request: Request, *, kind: str, level: str, status_code: int,
                             exc_type: str, message: str, tb: str = "") -> None:
    """أفضل جهد لالتقاط سياق الخطأ — يقرأ من الطلب ما هو متاح ويكتب بجلسة مستقلة."""
    from .database import SessionLocal

    user = getattr(request.state, "_current_user", None)
    body = None
    try:
        if kind != "validation":
            body = sanitize_body(await request.body(), request.headers.get("content-type", ""))
    except Exception:  # noqa: BLE001 — الجسم قد يكون مستهلكًا (نماذج) أو تالفًا
        body = None
    db = SessionLocal()
    try:
        log_error(
            db,
            level=level,
            source="backend",
            kind=kind,
            path=request.url.path,
            method=request.method,
            status_code=status_code,
            user=user,
            exception_type=exc_type,
            message=message,
            traceback_text=tb,
            request_body=body,
            user_agent=request.headers.get("user-agent", ""),
            request_id=getattr(request.state, "request_id", None),
        )
    finally:
        db.close()


@app.exception_handler(StarletteHTTPException)
async def http_exception_logger(request: Request, exc: StarletteHTTPException):
    """كل خطأ HTTP (4xx) يُسجل كتحذير — الأخطاء المتكررة تُحلل عبر /error-logs/summary."""
    # Model discovery from local AI clients belongs in access logs only.
    model_probe = (request.method == "GET" and request.url.path == "/v1/models"
                   and exc.status_code == 404 and request.scope.get("route") is None)
    if not model_probe and request.url.path not in ("/health", "/"):
        await _log_request_error(
            request,
            kind="http_4xx",
            level="warning" if exc.status_code < 500 else "error",
            status_code=exc.status_code,
            exc_type="HTTPException",
            message=str(exc.detail)[:1000],
        )
    headers = getattr(exc, "headers", None) or {}
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=headers)


@app.exception_handler(RequestValidationError)
async def validation_error_logger(request: Request, exc: RequestValidationError):
    """أخطاء التحقق 422: أكثر ما يواجهه المستخدم عمليًا — تُسجل بأسبابها التفصيلية."""
    # Pydantic includes the submitted object for missing fields. Never echo or log it.
    details = [{key: error[key] for key in ("type", "loc", "msg") if key in error}
               for error in exc.errors()]
    await _log_request_error(
        request,
        kind="validation",
        level="warning",
        status_code=422,
        exc_type="RequestValidationError",
        message=str(details)[:1000],
    )
    return JSONResponse({"detail": jsonable_encoder(details)}, status_code=422)


@app.exception_handler(Exception)
async def unhandled_exception_logger(request: Request, exc: Exception):
    """الأخطاء غير المتوقعة (500): تُسجل بالأثر الكامل وتُعاد رسالة مرجعية للمستخدم."""
    tb = _traceback.format_exc()
    await _log_request_error(
        request,
        kind="http_5xx",
        level="error",
        status_code=500,
        exc_type=type(exc).__name__,
        message=str(exc)[:1000],
        tb=tb,
    )
    return JSONResponse({"detail": "خطأ داخلي غير متوقع — سُجل للفريق المختص بالمرجع الزمني الحالي"}, status_code=500)


@app.get("/", tags=["system"])
def root():
    return {"name": "MOZAD ERP", "status": "running", "docs": "/docs"}


@app.get("/health", tags=["system"])
def health(db: Session = Depends(get_db)):
    """Liveness check that also verifies the database connection."""
    db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "connected"}
