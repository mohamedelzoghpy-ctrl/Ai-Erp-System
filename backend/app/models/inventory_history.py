"""End-of-day inventory values. Keep product identity even after deletion."""
from sqlalchemy import Boolean, Column, Date, Integer, Numeric, String, UniqueConstraint, event, inspect
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from ..database import Base
from .common import TenantOwned
from .masterdata import Product


class InventoryDay(TenantOwned, Base):
    __tablename__ = "inventory_days"
    __table_args__ = (UniqueConstraint("company_id", "product_id", "day", name="uq_inventory_day"),)
    id = Column(Integer, primary_key=True)
    product_id = Column(Integer, nullable=False)
    day = Column(Date, nullable=False)
    legacy_start = Column(Date)
    sku = Column(String(60), nullable=False)
    name = Column(String(200), nullable=False)
    cost_price = Column(Numeric(12, 2), nullable=False)
    quantity = Column(Numeric(12, 3), nullable=False)
    active = Column(Boolean, nullable=False)


def _record(connection, product, deleted=False):
    from ..accounting import local_today
    values = dict(sku=product.sku, name=product.name, cost_price=product.cost_price,
                  quantity=product.quantity, active=not deleted and product.is_active)
    insert = pg_insert if connection.dialect.name == "postgresql" else sqlite_insert
    stmt = insert(InventoryDay.__table__).values(
        company_id=product.company_id, product_id=product.id, day=local_today(), **values
    )
    connection.execute(stmt.on_conflict_do_update(
        index_elements=["company_id", "product_id", "day"], set_=values
    ))


@event.listens_for(Product, "after_insert")
def capture_insert(mapper, connection, product):
    _record(connection, product)


@event.listens_for(Product, "after_update")
def capture_update(mapper, connection, product):
    attrs = inspect(product).attrs
    if any(attrs[key].history.has_changes() for key in ("sku", "name", "cost_price", "quantity", "is_active")):
        _record(connection, product)


@event.listens_for(Product, "after_delete")
def capture_delete(mapper, connection, product):
    _record(connection, product, deleted=True)
