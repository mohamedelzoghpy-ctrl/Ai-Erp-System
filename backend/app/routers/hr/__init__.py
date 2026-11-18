"""الموارد البشرية — حزمة مقسّمة من hr.py الأحادي (تدقيق 2026-11-18).

الترتيب يحافظ على ترتيب الأقسام الأصلي — المسارات والصلاحيات بلا تغيير
(كل وحدة تحمل prefix="/hr" بنفس نقاط النهاية، فبوابة الصلاحيات fail-closed
وقواعد rules.py تعمل كما هي).
"""
from fastapi import APIRouter

from . import common  # noqa: F401 — مساعدات مشتركة بين الوحدات
from .masterdata import router as _masterdata
from .employees import router as _employees
from .schedule import router as _schedule
from .leaves import router as _leaves
from .payroll import router as _payroll
from .biometric import router as _biometric
from .approvals import router as _approvals
from .selfservice import router as _selfservice
from .talent import router as _talent

router = APIRouter()
for _r in (
    _masterdata, _employees, _schedule, _leaves, _payroll,
    _biometric, _approvals, _selfservice, _talent,
):
    router.include_router(_r)
