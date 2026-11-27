"""التصنيع — حزمة مقسّمة: قوائم المواد، مراكز التشغيل، أوامر التصنيع، خطوط الإنتاج، MRP.

كانت كلها في ملف واحد بطول 3.6k سطر (تدقيق 2026-11-20) — قُسّمت مع الحفاظ على
نفس المسارات والصلاحيات، ويُعاد تصدير كل راوتر من هنا حتى لا يتغير app.main.
"""
from .boms import boms
from .lines import lines
from .mrp import mrp
from .orders import production_orders, qc_production_batch
from .work_centers import work_centers

__all__ = ["boms", "lines", "mrp", "production_orders", "qc_production_batch", "work_centers"]
