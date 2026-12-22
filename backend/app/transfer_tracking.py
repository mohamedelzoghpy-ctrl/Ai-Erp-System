"""Trace custody per shipment. Caller holds the transfer and product locks."""
from decimal import Decimal
from fastapi import HTTPException
from . import models, stock
from .accounting import local_today


def _conflict(detail):
    raise HTTPException(409, detail)


def _scope(db, model, pid):
    return db.query(model).filter_by(company_id=db.info["company_id"], product_id=pid)


def plan(db, product, warehouse, qty, *, dispatch=None):
    """Allocate FEFO; serialize individual units within each source lot."""
    qty = stock.dec(qty)
    pid = product.id
    lot = models.StockLot
    lots = (_scope(db, lot, pid).filter_by(warehouse_id=warehouse)
            .filter(lot.qty_remaining > 0)
            .order_by(lot.expiry_date.asc().nulls_last(), lot.id)
            .with_for_update().all())
    serial = models.ProductSerial
    units = (_scope(db, serial, pid).filter_by(warehouse_id=warehouse, status="in_stock")
             .order_by(serial.received_at, serial.id).with_for_update().all())
    if not lots and not units and not product.serial_tracking:
        return
    tracked = bool(units or product.serial_tracking)
    if tracked and (qty != int(qty) or len(units) < qty):
        _conflict("يلزم رقم تسلسلي متاح لكل وحدة كاملة")
    stock.assert_no_pending_qc_lots(db, db.info["company_id"], product, warehouse, qty)
    parts = []
    remaining = qty
    for source in [*lots, None]:
        if remaining <= 0:
            break
        take = min(remaining, stock.dec(source.qty_remaining)) if source else remaining
        if source and (source.qc_status != "passed" or
                       (source.expiry_date and source.expiry_date < local_today())):
            _conflict("لا يمكن تحويل لوط منتهي الصلاحية أو غير معتمد")
        if tracked and take != int(take):
            _conflict("اللوط المتسلسل يتطلب وحدات كاملة")
        selected = []
        if tracked:
            candidates = units
            if source and source.reference:
                candidates = [u for u in units if u.source_ref == source.reference]
            if len(candidates) < take:
                _conflict("الأرقام المتاحة لا تطابق مرجع اللوط")
            selected = candidates[:int(take)]
            used = {u.id for u in selected}
            units = [u for u in units if u.id not in used]
        parts.append(dict(lot_id=source.id if source else None, lot_code=source.lot_code if source else None,
                          quantity=str(take), accepted="0", rejected="0",
                          serials=[u.serial for u in selected], outcomes=[]))
        if dispatch:
            transfer, transit = dispatch
            if source:
                source.qty_remaining = stock.dec(source.qty_remaining) - take
            for unit in selected:
                unit.warehouse_id = transit.id
                unit.status = "in_transit"
        remaining -= take
    if dispatch:
        db.add(models.TransferTrace(company_id=db.info["company_id"], transfer_id=transfer.id,
                                    product_id=pid, allocations=parts))


def _receive_lot(db, transfer, pid, part, amount, returning):
    if not part["lot_id"]:
        return
    lots = _scope(db, models.StockLot, pid)
    source = lots.filter_by(id=part["lot_id"], warehouse_id=transfer.from_warehouse_id,
                            lot_code=part["lot_code"]).with_for_update().one_or_none()
    if not source:
        _conflict("تعذر مطابقة لوط المصدر")
    if returning:
        source.qty_remaining = stock.dec(source.qty_remaining) + amount
        return
    dest = lots.filter_by(warehouse_id=transfer.to_warehouse_id, lot_code=source.lot_code).with_for_update().first()
    if dest:
        if any(getattr(source, k) != getattr(dest, k) for k in ("source", "reference", "expiry_date", "qc_status")):
            _conflict("يوجد لوط بنفس الكود وبيانات مختلفة في الوجهة")
        dest.qty_remaining = stock.dec(dest.qty_remaining) + amount
        dest.qty_received = stock.dec(dest.qty_received) + amount
    else:
        db.add(models.StockLot(company_id=source.company_id, product_id=pid,
                               warehouse_id=transfer.to_warehouse_id, lot_code=source.lot_code,
                               source=source.source, reference=source.reference, expiry_date=source.expiry_date,
                               qc_status=source.qc_status, qty_received=amount, qty_remaining=amount))


def resolve(db, transfer, transit, pid, accepted, rejected):
    trace = _scope(db, models.TransferTrace, pid).filter_by(transfer_id=transfer.id).with_for_update().first()
    if trace is None:
        return
    parts = [dict(p) for p in trace.allocations]
    for field, remaining in (("accepted", accepted), ("rejected", rejected)):
        returning = field == "rejected"
        for part in parts:
            offset = Decimal(part["accepted"]) + Decimal(part["rejected"])
            take = min(remaining, Decimal(part["quantity"]) - offset)
            if not take:
                continue
            if part["serials"]:
                if take != int(take):
                    _conflict("استلام الأرقام التسلسلية يتطلب وحدات كاملة")
                names = part["serials"][int(offset):int(offset + take)]
                units = (_scope(db, models.ProductSerial, pid)
                         .filter_by(warehouse_id=transit.id, status="in_transit")
                         .filter(models.ProductSerial.serial.in_(names)).with_for_update().all())
                if len(units) != take:
                    _conflict("تعذر مطابقة أرقام الشحنة")
                part["outcomes"] = part["outcomes"] + [field] * len(names)
                for unit in units:
                    unit.warehouse_id = transfer.from_warehouse_id if returning else transfer.to_warehouse_id
                    unit.status = "in_stock"
            _receive_lot(db, transfer, pid, part, take, returning)
            part[field] = str(Decimal(part[field]) + take)
            remaining -= take
        if remaining:
            _conflict("الكمية تتجاوز عهدة الشحنة")
    trace.allocations = parts


def protect(db, transfer):
    if db.query(models.TransferTrace.id).filter_by(transfer_id=transfer.id, company_id=transfer.company_id).first():
        _conflict("لا يجوز تعديل أو حذف حركة متتبعة. استخدم الرفض أو إلغاء المتبقي أو تحويلاً عكسيًا")
