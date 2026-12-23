"""Offline only: python -m app.upgrade_backup source.json.gz new.json.gz.

Supports the immediate predecessor of hist2026122301. Never edits the input
or connects to the application database. Rehearse restoration in isolation.
"""
import argparse
import gzip
import json
from datetime import datetime
from pathlib import Path

from app import models  # noqa: F401
from app.database import Base
from app.exports import LOCAL_TZ


def local_day(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("Timestamp must include timezone")
    return stamp.astimezone(LOCAL_TZ).date().isoformat()


def upgrade(data):
    tables = data["tables"]
    expected = set(Base.metadata.tables) - {"inventory_days", "transfer_traces"}
    if data["format"] != "mozad-backup-1" or set(tables) != expected:
        raise ValueError("Expected a complete pre-history backup")
    for name, rows in tables.items():
        keys = set(Base.metadata.tables[name].columns.keys())
        if name == "production_orders":
            keys.discard("shift_plan")
        if not isinstance(rows, list) or any(not isinstance(r, dict) or set(r) != keys for r in rows):
            raise ValueError(f"Unexpected schema: {name}")
    if any(r["status"] == "in_transit" for r in tables["stock_transfers"]):
        raise ValueError("Resolve open transfers on the original version first")
    day = local_day(data["generated_at"])
    history = []
    for i, row in enumerate(tables["products"], 1):
        start = local_day(row["created_at"])
        if start > day:
            raise ValueError("Product created after backup")
        history.append(dict(id=i, product_id=row["id"], company_id=row["company_id"],
                            day=day, legacy_start=start, sku=row["sku"], name=row["name"],
                            cost_price=row["cost_price"], quantity=row["quantity"], active=row["is_active"]))
    return {**data, "tables": {**tables, "inventory_days": history, "transfer_traces": []}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    with gzip.open(args.source, "rt", encoding="utf-8") as stream:
        payload = upgrade(json.load(stream))
    with args.target.open("xb") as dest:
        args.target.chmod(0o600)
        with gzip.open(dest, "wt", encoding="utf-8") as output:
            json.dump(payload, output, ensure_ascii=False)
