"""Purchase orders (stock in) and sales orders (stock out).

Lifecycle
  purchases: draft -> received            (received adds stock)      | draft -> cancelled
  sales:     draft -> confirmed           (confirmed removes stock)  | draft -> cancelled
Stock is only touched on the transition, inside one transaction, with row locks.

Split into submodules; importing this package registers every route on the
``purchases`` and ``sales`` routers, and re-exports the helpers used elsewhere.
"""

from ._base import purchases, sales, _require, _locked_product  # noqa: F401
from .serials import _bind_sale_serials  # noqa: F401
from . import purchase_orders as _purchase_routes  # noqa: F401  (registers purchase routes)
from .sales_orders import apply_sale_stock, create_sales_order  # noqa: F401
from . import documents as _document_routes  # noqa: F401  (registers PDF/Excel routes)
