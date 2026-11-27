#!/usr/bin/env python3
"""عدّادة حملة type: ignore (2026-11-20):

تقيس عدد تعليقات `# type: ignore` لكل ملف وتقارنها بالخط الأساس
(scripts/type-ignore-baseline.json). تفشل (exit 1) فقط عند **النمو** —
الانخفاض مرحب به ويطالب بتحديث الخط الأساس.

الاستخدام:
    python3 scripts/type_ignore_ratchet.py            # فحص
    python3 scripts/type_ignore_ratchet.py --update   # اعتماد العدد الحالي خطًا أساسًا جديدًا
    python3 scripts/type_ignore_ratchet.py --report   # تقرير أعلى الملفات فقط
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "app"
BASELINE = Path(__file__).resolve().parent / "type-ignore-baseline.json"
PATTERN = re.compile(r"#\s*type:\s*ignore")


def count_all() -> dict[str, int]:
    out: dict[str, int] = {}
    for f in sorted(ROOT.rglob("*.py")):
        rel = str(f.relative_to(ROOT.parent))
        n = len(PATTERN.findall(f.read_text(encoding="utf-8")))
        if n:
            out[rel] = n
    return out


def main() -> int:
    current = count_all()
    total = sum(current.values())
    args = sys.argv[1:]

    if "--report" in args or "--update" in args:
        print(f"الإجمالي: {total} تجاهلًا في {len(current)} ملفًا")
        for rel, n in sorted(current.items(), key=lambda kv: -kv[1])[:12]:
            print(f"  {n:4d}  {rel}")
    if "--update" in args:
        BASELINE.write_text(json.dumps(current, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"✓ تم اعتماد {total} كخط أساس جديد في {BASELINE.name}")
        return 0

    if not BASELINE.exists():
        print(f"✗ لا يوجد خط أساس — شغّل: python3 scripts/type_ignore_ratchet.py --update")
        return 1

    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    baseline_total = sum(baseline.values())

    grew = []
    for rel in sorted(set(baseline) | set(current)):
        old, new = baseline.get(rel, 0), current.get(rel, 0)
        if new > old:
            grew.append(f"  +{new - old:3d}  {rel} ({old} → {new})")

    if total > baseline_total:
        print(f"✗ الحملة تراجعت: {baseline_total} → {total} تجاهلًا. ممنوع إضافة type: ignore جديدة:")
        for line in grew:
            print(line)
        print("أصلح النوع فعليًا أو اطلب استثناء موثقًا بدل تجاهل جديد.")
        return 1

    if total < baseline_total:
        print(f"✓ تقدم في الحملة: {baseline_total} → {total} — حدّث الخط الأساس بـ --update")
    else:
        print(f"✓ مستقر عند {total} تجاهلًا — لا نمو")
    return 0


if __name__ == "__main__":
    sys.exit(main())
