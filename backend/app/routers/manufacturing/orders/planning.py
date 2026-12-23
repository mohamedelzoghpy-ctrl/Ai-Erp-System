"""Finite resource planning. Preview never mutates production orders."""
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
import json
from math import ceil

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, selectinload

from .common import production_orders, models, audit, get_current_user, get_db
from ....exports import LOCAL_TZ


class Shift(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    start: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class Calendar(BaseModel):
    start: date
    days: int = Field(ge=1, le=90)
    weekdays: list[int] = Field(min_length=1, max_length=7)
    shifts: list[Shift] = Field(min_length=1, max_length=6)
    line_ids: list[int] = Field(default_factory=list, max_length=100)


class Approval(Calendar):
    revision: str = Field(min_length=64, max_length=64)


def _utc(moment):
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment.astimezone(timezone.utc)


def _stamp(moment):
    return moment.astimezone(LOCAL_TZ).isoformat(timespec="minutes")


def windows(calendar, now):
    if not set(calendar.weekdays) <= set(range(7)) or calendar.start < now.astimezone(LOCAL_TZ).date():
        raise HTTPException(422, "راجع أيام العمل وتاريخ بداية الخطة")
    if calendar.start.year >= 9999:
        raise HTTPException(422, "تاريخ خارج النطاق")
    names = {s.name.strip() for s in calendar.shifts}
    if "" in names or len(names) != len(calendar.shifts):
        raise HTTPException(422, "أسماء الورديات مطلوبة وغير مكررة")
    result = []
    for i in range(calendar.days):
        day = calendar.start + timedelta(days=i)
        if day.weekday() not in calendar.weekdays:
            continue
        for shift in calendar.shifts:
            if shift.start == shift.end:
                raise HTTPException(422, "بداية الوردية ونهايتها متطابقتان")
            start = datetime.combine(day, time.fromisoformat(shift.start), LOCAL_TZ)
            end = datetime.combine(day + timedelta(days=int(shift.end < shift.start)), time.fromisoformat(shift.end), LOCAL_TZ)
            for point in (start, end):
                if _utc(point).astimezone(LOCAL_TZ) != point:
                    raise HTTPException(422, "توقيت غير متاح بسبب تغيير الساعة")
            result.append((_utc(start), _utc(end), shift.name.strip()))
    result.sort()
    if any(a[1] > b[0] for a, b in zip(result, result[1:])):
        raise HTTPException(422, "الورديات متداخلة")
    result = [w for w in result if w[0] >= now]
    if not result:
        raise HTTPException(422, "لا توجد ورديات لم تبدأ بعد ضمن الفترة")
    return result


def allocate(periods, busy, tasks, line, earliest):
    """Try a complete order on a private timeline; never reserve a partial route."""
    slots = []
    for label, center, minutes, operation_id in tasks:
        keys = ([("line", line.id)] if line else []) + ([("center", center.id)] if center else [])
        blocks = sorted(interval for key in keys for interval in busy[key])
        for start, end, shift in periods:
            cursor = max(start, earliest)
            if cursor >= end:
                continue
            for left, right in blocks + [(end, end)]:
                if right <= cursor:
                    continue
                space = int((min(left, end) - cursor).total_seconds() // 60)
                if space > 0:
                    used = min(minutes, space)
                    finish = cursor + timedelta(minutes=used)
                    slots.append(dict(operation=label, operation_id=operation_id, center_id=center.id if center else None,
                                      resource=center.name if center else line.name, shift=shift,
                                      start=_stamp(cursor), end=_stamp(finish), minutes=used))
                    earliest = finish
                    minutes -= used
                cursor = max(cursor, right)
                if not minutes or cursor >= end:
                    break
            if not minutes:
                break
        if minutes:
            return []
    return slots


def _reserve(busy, slots, line_id):
    for slot in slots:
        bounds = tuple(_utc(datetime.fromisoformat(slot[key])) for key in ("start", "end"))
        if line_id:
            busy["line", line_id].append(bounds)
        if slot["center_id"]:
            busy["center", slot["center_id"]].append(bounds)


def _tasks(order, centers, line):
    if not order.operations:
        if not line or not line.capacity_per_hour or line.capacity_per_hour <= 0:
            return []
        return [("إنتاج", None, ceil(order.qty_planned * 60 / line.capacity_per_hour), None)]
    result = []
    for op in order.operations:
        center = centers.get(op.work_center_id)
        if not center or not center.is_active:
            return []
        duration = op.run_minutes_per_unit
        if duration and duration > 0:
            minutes = ceil(order.qty_planned * duration)
        elif center.capacity_per_hour and center.capacity_per_hour > 0:
            minutes = ceil(order.qty_planned * 60 / center.capacity_per_hour)
        else:
            return []
        result.append((op.name, center, minutes, op.id))
    return result


def plan(db, payload, user, apply=False):
    company_id = db.info["company_id"]
    order = models.ProductionOrder
    query = (db.query(order).options(selectinload(order.operations))
             .filter(order.company_id == company_id, order.status.in_(["draft", "in_progress"]))
             .order_by(order.priority, order.id))
    if apply:
        db.query(models.Company.id).filter(models.Company.id == company_id).with_for_update().one()
        query = query.with_for_update()
    orders = query.all()
    periods = windows(payload, datetime.now(timezone.utc))
    lines = {x.id: x for x in db.query(models.ProductionLine).filter_by(company_id=company_id, is_active=True)}
    centers = {x.id: x for x in db.query(models.WorkCenter).filter_by(company_id=company_id)}
    if set(payload.line_ids) - lines.keys():
        raise HTTPException(422, "راجع خطوط الإنتاج المختارة")
    busy = defaultdict(list)
    for stop in db.query(models.ProductionDowntime).filter_by(company_id=company_id):
        begin = _utc(stop.started_at)
        end = (_utc(stop.ended_at) if stop.ended_at else
               begin + timedelta(minutes=stop.minutes) if stop.minutes else periods[-1][1])
        if end > begin:
            busy["line", stop.line_id].append((begin.replace(second=0, microsecond=0),
                                               (end + timedelta(seconds=59, microseconds=999999)).replace(second=0, microsecond=0)))
    children = defaultdict(list)
    finishes = {}
    proposed, skipped, saved = [], [], []
    allowed = set(db.info.get("warehouse_ids") or ())
    for po in orders:
        if po.parent_order_id:
            children[po.parent_order_id].append(po.id)
        if po.shift_plan:
            _reserve(busy, po.shift_plan, po.production_line_id)
            finishes[po.id] = _utc(datetime.fromisoformat(po.shift_plan[-1]["end"]))
            if finishes[po.id] > periods[0][0] or po.status == "draft":
                continue
            # Re-plan only after the operator resolves overdue work still running.
        if po.scheduled_date or po.status == "in_progress":
            if po.scheduled_date and not po.shift_plan:
                start = datetime.combine(po.scheduled_date, time(), LOCAL_TZ)
                left, right = _utc(start), _utc(start + timedelta(days=1))
                if right <= periods[0][0] and po.status == "in_progress":
                    left, right = periods[0][0], periods[-1][1]
                else:
                    finishes[po.id] = right
            else:
                finishes.pop(po.id, None)
                left, right = periods[0][0], periods[-1][1]
            if po.production_line_id:
                busy["line", po.production_line_id].append((left, right))
            for op in po.operations:
                if op.work_center_id:
                    busy["center", op.work_center_id].append((left, right))

    pending = {po.id: po for po in orders if po.status == "draft" and not po.scheduled_date and not po.shift_plan}
    booked_parents = {po.id for po in orders if po.scheduled_date or po.status != "draft"}
    while pending:
        po = next((row for row in pending.values() if not any(i in pending for i in children[row.id])), None)
        if not po:
            raise HTTPException(409, "توجد حلقة في تبعيات أوامر الإنتاج")
        del pending[po.id]
        if not {po.raw_warehouse_id, po.output_warehouse_id} <= allowed:
            continue
        reason = ""
        if po.parent_order_id in booked_parents:
            reason = "راجع موعد الأمر الأب المحجوز أولًا"
        elif po.subcontractor_id:
            reason = "تصنيع خارجي"
        elif any(i not in finishes for i in children[po.id]):
            reason = "بانتظار جدولة أمر فرعي"
        elif po.production_line_id and po.production_line_id not in lines:
            reason = "خط الإنتاج موقوف"
        choices = []
        if not reason:
            earliest = max([periods[0][0]] + [finishes[i] for i in children[po.id]])
            if po.production_line_id or po.operations:
                candidates = [lines.get(po.production_line_id)]
            else:
                candidates = [lines[i] for i in sorted(set(payload.line_ids))]
            reason = "حدد خطًا بسعة أو اربط المراحل بماكينات نشطة بزمن تشغيل"
            for line in candidates:
                tasks = _tasks(po, centers, line)
                if not tasks:
                    continue
                slots = allocate(periods, busy, tasks, line, earliest)
                if slots:
                    choices.append((line, slots))
                else:
                    reason = "الوقت المتاح لا يكفي لإتمام الأمر"
        if not choices:
            skipped.append(dict(code=po.code, reason=reason))
            continue
        line, slots = min(choices, key=lambda item: _utc(datetime.fromisoformat(item[1][-1]["end"])))
        line_id = line.id if line else None
        _reserve(busy, slots, line_id)
        finishes[po.id] = _utc(datetime.fromisoformat(slots[-1]["end"]))
        proposed.append(dict(id=po.id, code=po.code, priority=po.priority, quantity=str(po.qty_planned),
                             line_id=line_id, line=line.name if line else None, slots=slots))
        saved.append((po, slots, line_id))
    revision = sha256(json.dumps([company_id, proposed, skipped], sort_keys=True).encode()).hexdigest()
    if apply:
        if payload.revision != revision or not proposed:
            raise HTTPException(409, "تغيرت الخطة أو لم تعد هناك أوامر متاحة. أعد المعاينة")
        for po, slots, line_id in saved:
            po.shift_plan = [dict(slot, original_line_id=po.production_line_id) for slot in slots]
            po.scheduled_date = date.fromisoformat(slots[0]["start"][:10])
            po.production_line_id = line_id
            audit(db, user, "update", "production_schedule", po, f"جدولة آلية {po.code} · {len(slots)} فترات")
        db.commit()
    return dict(proposed=proposed, skipped=skipped, revision=revision, timezone=str(LOCAL_TZ))


@production_orders.post("/planning/preview")
def preview(payload: Calendar, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return plan(db, payload, user)


@production_orders.post("/planning/apply")
def approve(payload: Approval, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return plan(db, payload, user, apply=True)


@production_orders.get("/planning/week")
def week(start: date, db: Session = Depends(get_db), user=Depends(get_current_user)):
    """Show continuations even when the production order started in an earlier week."""
    if start.year >= 9999:
        raise HTTPException(422, "تاريخ خارج النطاق")
    end = start + timedelta(days=7)
    order = models.ProductionOrder
    allowed = set(db.info.get("warehouse_ids") or ())
    result = []
    for po in db.query(order).filter(order.company_id == db.info["company_id"], order.shift_plan.isnot(None),
                                     order.scheduled_date < end, order.status != "cancelled"):
        if not {po.raw_warehouse_id, po.output_warehouse_id} <= allowed:
            continue
        for slot in po.shift_plan or []:
            if slot["start"][:10] < end.isoformat() and slot["end"][:16] > start.isoformat() + "T00:00":
                result.append(dict(slot, code=po.code, order_id=po.id))
    return sorted(result, key=lambda row: (row["start"], row["resource"], row["order_id"]))
