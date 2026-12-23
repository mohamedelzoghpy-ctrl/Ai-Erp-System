"""Read-only inventory evidence from a saved JSON dump, never a day-end backfill."""
from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from .exports import LOCAL_TZ, build_tables_xlsx


def snapshot_xlsx(payload, company_id):
    if payload["format"] != "mozad-backup-1" or not company_id:
        raise ValueError("Invalid format or company")
    tables = payload["tables"]
    stamp = datetime.fromisoformat(payload["generated_at"])
    if stamp.tzinfo is None:
        raise ValueError("Missing timezone")
    company = next((c for c in tables["companies"] if c["id"] == company_id), None)
    if not company:
        raise ValueError("Company not present")

    def rows(table):
        return (r for r in tables[table] if r["company_id"] == company_id)

    stock = defaultdict(Decimal)
    for row in rows("product_stock"):
        stock[row["product_id"]] += Decimal(str(row["quantity"]))
    lines = []
    value = Decimal(0)
    discrepancies = 0
    for product in sorted(rows("products"), key=lambda r: r["sku"]):
        if not product["is_active"]:
            continue
        qty = stock[product["id"]]
        delta = Decimal(str(product["quantity"])) - qty
        discrepancies += int(delta != 0)
        cost = Decimal(str(product["cost_price"]))
        amount = (qty * cost).quantize(Decimal("0.01"))
        value += amount
        lines.append([("text", product["sku"]), ("text", product["name"]), ("quantity", qty),
                      ("money", cost), ("money", amount), ("quantity", delta)])

    accounts = {a["id"]: a["code"] for a in rows("chart_accounts")}
    entries = {e["id"] for e in rows("journal_entries")}
    balances = defaultdict(Decimal)
    for item in rows("journal_items"):
        if item["entry_id"] not in entries:
            raise ValueError("Missing journal")
        balances[accounts[item["account_id"]]] += Decimal(str(item["debit"])) - Decimal(str(item["credit"]))
    total = sum(balances[c] for c in ("1101", "1103", "1130"))
    return build_tables_xlsx(
        "المخزون عند حفظ النسخة · " + company["name"],
        stamp.astimezone(LOCAL_TZ).isoformat(timespec="seconds") + " · لقطة وقتية تشمل القيود المحفوظة وليست إقفال يوم",
        [("الملخص", ["البند", "القيمة"], [
            [("text", "الأصناف النشطة"), ("quantity", len(lines))],
            [("text", "أصناف تختلف كمياتها عن المخازن"), ("quantity", discrepancies)],
            [("text", "قيمة المخزون"), ("money", value)],
            [("text", "الدفاتر 1101 و1103 و1130"), ("money", total)],
            [("text", "الفرق"), ("money", value - total)],
        ]), ("الأصناف", ["الكود", "الصنف", "رصيد المخازن", "التكلفة", "القيمة", "فرق الكمية"], lines)],
    )
