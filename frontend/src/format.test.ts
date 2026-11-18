import { describe, it, expect, beforeEach, afterEach } from "vitest";
import {
  discountedUnitPrice,
  money,
  num,
  balanceNote,
  roleLabel,
  statusLabel,
  reasonLabel,
  methodLabel,
  chequeStatusLabel,
  dateOnly,
  dayLabel,
  setFormatLang,
} from "./format";

describe("format helpers", () => {
  it("money formats with 2 decimals and currency", () => {
    expect(money(12.5)).toMatch(/12\.50/);
    expect(money(12.5)).toContain("ج.م"); // العربية الافتراضية
    expect(money(null)).toContain("0.00");
  });
  it("num formats integers", () => {
    expect(num(1000)).toBeTruthy();
  });
  it("balanceNote describes customer debt", () => {
    expect(balanceNote("customer", 5)).toBe("مستحق على العميل");
    expect(balanceNote("customer", -3)).toBe("رصيد دائن للعميل");
    expect(balanceNote("customer", 0)).toBe("مسدّد");
  });
  it("english labels when lang=en", () => {
    expect(balanceNote("customer", 5, "en")).toBe("Due from customer");
    expect(roleLabel("admin", "en")).toBe("Admin");
    expect(roleLabel("staff")).toBe("موظف");
  });
  it("discountedUnitPrice applies line discount percent", () => {
    expect(discountedUnitPrice(100, 10)).toBe(90);
    expect(discountedUnitPrice("100", "25")).toBe(75);
    expect(discountedUnitPrice(33.5, 15)).toBe(28.48); // تقريب منزلتين
  });
  it("discountedUnitPrice clamps and tolerates bad input", () => {
    expect(discountedUnitPrice(100, 0)).toBe(100);
    expect(discountedUnitPrice(100, 100)).toBe(0);
    expect(discountedUnitPrice(100, 150)).toBe(0);   // فوق 100 → قص
    expect(discountedUnitPrice(100, -20)).toBe(100); // تحت 0 → قص
    expect(discountedUnitPrice(100, "abc")).toBe(100);
    expect(discountedUnitPrice(null, 10)).toBe(0);
  });
});

describe("العملة حسب اللغة", () => {
  afterEach(() => setFormatLang("ar"));
  it("ar → ج.م وen → EGP", () => {
    setFormatLang("en");
    expect(money(5)).toContain("EGP");
    expect(money(5)).not.toContain("ج.م");
    setFormatLang("ar");
    expect(money(5)).toContain("ج.م");
  });
  it("num مع قيم null/نصية لا يرمي", () => {
    expect(num(null)).toBe("0");
    expect(num("1234")).toBeTruthy();
  });
});

describe("تسميات الحالات والطرق", () => {
  it("حالات أمر البيع بالعربية", () => {
    expect(statusLabel("draft")).toBe("مسودة");
    expect(statusLabel("confirmed")).toBe("مؤكد");
    expect(statusLabel("partial")).toBe("استلام جزئي");
    expect(statusLabel("cancelled", "en")).toBe("Cancelled");
  });
  it("طرق الدفع وحالات الشيكات", () => {
    expect(methodLabel("cash")).toBe("نقداً");
    expect(methodLabel("cheque", "en")).toBe("Cheque");
    expect(chequeStatusLabel("returned")).toBe("مرتد");
    expect(chequeStatusLabel("under_collection", "en")).toBe("Under collection");
  });
  it("reasonLabel يرمي الرمز غير المعروف كما هو بدل undefined", () => {
    expect(reasonLabel("sale")).toBe("بيع");
    expect(reasonLabel("transfer_in_transit")).toBe("تحويل (إلى العابر)");
    expect(reasonLabel("unknown_reason")).toBe("unknown_reason");
  });
  it("balanceNote للموردين بالاتجاهين", () => {
    expect(balanceNote("supplier", 5)).toBe("مستحق للمورد");
    expect(balanceNote("supplier", -3)).toBe("رصيد مدين لدى المورد");
    expect(balanceNote("supplier", -3, "en")).toBe("Supplier debit balance");
  });
});

describe("التواريخ بلا انزياح منطقة زمنية", () => {
  beforeEach(() => setFormatLang("en"));
  afterEach(() => setFormatLang("ar"));
  it("dateOnly يعرض نفس اليوم التقويمي مهما كانت المنطقة", () => {
    // الظهيرة UTC تمنع انزياح اليوم في أي منطقة زمنية واقعية
    expect(dateOnly("2026-11-18")).toContain("Nov");
    expect(dateOnly("2026-11-18")).toContain("18");
    expect(dateOnly("2026-11-18")).not.toContain("19");
    expect(dateOnly("2026-11-18")).not.toContain("17");
  });
  it("dayLabel يعرض اليوم والشهر فقط", () => {
    const label = dayLabel("2026-10-23");
    expect(label).toContain("23");
    expect(label).toContain("Oct");
    expect(label).not.toContain("2026");
  });
});
