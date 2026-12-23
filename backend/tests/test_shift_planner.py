from datetime import date, timedelta
from tests.test_mfg_upgrades import api, make_order, setup_cycle, ok  # noqa: F401

BASE = "/production-orders/planning/"


def calendar(**params):
    return {"start": (date.today() + timedelta(days=3)).isoformat(), "days": 3, "weekdays": list(range(7)),
            "shifts": [{"name": "AM", "start": "08:00", "end": "12:00"},
                       {"name": "PM", "start": "13:00", "end": "17:00"}], **params}


def line(c, name="L"):
    return ok(c.post("/production-lines", json={"name": name, "capacity_per_hour": 1}), 201)["id"]


def test_line_priority_preview_approval_and_manual_release(api):
    w, _, p, _ = setup_cycle(api)
    lid = line(api)
    request = calendar(line_ids=[lid])
    slow, fast = [make_order(api, p["id"], 6, w["id"], w["id"], priority=n) for n in (8, 1)]
    preview = ok(api.post(BASE + "preview", json=request))
    first, second = preview["proposed"]
    assert first["id"] == fast["id"]
    assert [s["minutes"] for s in first["slots"]] == [240, 120]
    assert second["slots"][0]["start"] == first["slots"][-1]["end"]
    assert second["slots"][-1]["start"][:10] > request["start"]
    path = f"/production-orders/{slow['id']}"
    assert not ok(api.get(path))["scheduled_date"]
    body = dict(request, revision=preview["revision"])
    ok(api.post(BASE + "apply", json=body))
    assert ok(api.get(path))["shift_plan"][0]["start"] == second["slots"][0]["start"]
    assert api.post(BASE + "apply", json=body).status_code == 409
    assert api.put(path + "/schedule", json={"scheduled_date": request["start"]}).status_code == 409
    assert not ok(api.put(path + "/schedule", json={"scheduled_date": None}))["shift_plan"]


def test_machine_sequence_capacity_and_stale_plan(api):
    w, raw, fin, bom = setup_cycle(api)
    centers = [ok(api.post("/work-centers", json={"name": name, "capacity_per_hour": 2}), 201) for name in ("A","B")]
    ok(api.patch(f"/boms/{bom['id']}", json={
        "product_id": fin["id"], "version": "v1", "output_qty": 1, "is_active": True,
        "items": [{"component_id": raw["id"], "qty_per_output": 1}],
        "operations": [{"seq": i+1, "name": wc["name"], "work_center_id": wc["id"],
                        "run_minutes_per_unit": 60 if i == 0 else 0} for i,wc in enumerate(centers)],
    }))
    po = make_order(api, fin["id"], 4, w["id"], w["id"])
    request = calendar()
    preview = ok(api.post(BASE + "preview", json=request))
    slots = preview["proposed"][0]["slots"]
    assert [s["resource"] for s in slots] == ["A","B"]
    assert [s["minutes"] for s in slots] == [240,120]
    assert slots[1]["start"] > slots[0]["end"]
    ok(api.put(f"/production-orders/{po['id']}/schedule", json={"scheduled_date": request["start"]}))
    make_order(api, fin["id"], 2, w["id"], w["id"])
    assert api.post(BASE + "apply", json=dict(request, revision=preview["revision"])).status_code == 409
    assert ok(api.post(BASE + "preview", json=request))["proposed"][0]["slots"][0]["start"][:10] > request["start"]


def test_parallel_lines_night_shift_and_no_partial_booking(api):
    w, _, p, _ = setup_cycle(api)
    ids = [line(api, n) for n in ("first", "second")]
    for qty in (12, 4, 4):
        make_order(api, p["id"], qty, w["id"], w["id"])
    request = calendar(days=1, line_ids=ids, shifts=[{"name":"night","start":"22:00","end":"02:00"}])
    plan = ok(api.post(BASE+"preview", json=request))
    assert len(plan["skipped"]) == 1
    assert [row["line_id"] for row in plan["proposed"]] == ids
    assert plan["proposed"][0]["slots"][0]["end"][:10] > request["start"]
    request["days"] = 2
    request["shifts"].append({"name":"early","start":"01:00","end":"05:00"})
    assert api.post(BASE+"preview", json=request).status_code == 422


def test_downtime_and_cross_week_booking(api):
    w, _, p, _ = setup_cycle(api)
    lid = line(api)
    make_order(api, p["id"], 3, w["id"], w["id"])
    day = date.today() + timedelta(days=3)
    request = calendar(line_ids=[lid], shifts=[{"name": "night", "start": "22:00", "end": "03:00"}])
    from app.exports import LOCAL_TZ
    from datetime import datetime, time
    start = datetime.combine(day, time(22), LOCAL_TZ)
    ok(api.post(f"/production-lines/{lid}/downtimes", json={
        "started_at": start.isoformat(), "minutes": 60, "reason": "maintenance"}), 201)
    data = ok(api.post(BASE + "preview", json=request))
    assert data["proposed"][0]["slots"][0]["start"][11:16] == "23:00"
    ok(api.post(BASE + "apply", json=dict(request, revision=data["revision"])))
    assert len(ok(api.get(BASE + "week", params={"start": str(day + timedelta(days=1))}))) == 1
    assert ok(api.post(BASE + "preview", json=request))["proposed"] == []
