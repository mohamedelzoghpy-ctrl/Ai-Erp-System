"""Shared routers and lookup/lock helpers for purchase and sales orders."""


from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ...deps import get_current_user
from ... import models

purchases = APIRouter(prefix="/purchase-orders", tags=["purchases"], dependencies=[Depends(get_current_user)])
sales = APIRouter(prefix="/sales-orders", tags=["sales"], dependencies=[Depends(get_current_user)])


def _require(db: Session, model, obj_id: int, label: str):
    obj = db.get(model, obj_id)
    if obj is None:
        raise HTTPException(422, f"{label} {obj_id} does not exist")
    return obj


def _order_or_404(db: Session, model, order_id: int, label: str):
    order = db.get(model, order_id)
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{label} {order_id} not found")
    return order


def _locked_order_or_404(db: Session, model, order_id: int, label: str):
    """Fetch the order with a row lock (SELECT ... FOR UPDATE) so concurrent
    lifecycle transitions of the same order are serialized before the status
    is checked and mutated. Ignored gracefully on SQLite (tests)."""
    if db.info.get("company_id") is not None and hasattr(model, "company_id"):
        query = db.query(model).filter(model.id == order_id, model.company_id == db.info["company_id"])  # type: ignore[attr-defined]
    else:
        query = db.query(model).filter(model.id == order_id)
    order = query.with_for_update().first()
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{label} {order_id} not found")
    return order


def _locked_product(db: Session, product_id: int) -> models.Product:
    product = (
        db.query(models.Product).filter(models.Product.id == product_id).with_for_update().one_or_none()
    )
    if product is None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Product {product_id} no longer exists")
    return product


def _require_draft(order, action: str):
    if order.status != "draft":
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Cannot {action}: order is already '{order.status}'"
        )
