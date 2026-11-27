import { describe, expect, it } from "vitest";
import { EN_FOR_ARABIC_KEYS } from "./i18n.arkeys.en";

describe("Production floor and company-switch translations", () => {
  it("provides English text for every Arabic key used by the updated pages", () => {
    const keys = [
      "اختيار الشركة", "اختيار", "الشركة", "الرمز", "الحالة", "رجوع", "لا توجد شركات.",
      "الرقم", "المنتج", "المخطط", "المنتج حتى الآن", "الهالك", "المتبقي", "إجراءات",
      "الدفعة", "لأمر", "غير قيد التنفيذ الآن", "امسح باركود الدفعة:",
      "امسح أو اكتب رقم الدفعة ثم Enter", "بحث", "تسجيل إنتاج", "تسجيل الإنتاج", "جارٍ التسجيل…",
      "إلغاء", "لا توجد أوامر قيد التنفيذ حاليًا.", "اسم المشغّل",
      "يُحفظ على الجهاز للدفعات القادمة", "اسم العامل على الخط", "كمية الدفعة المنتجة",
    ];

    for (const key of keys) {
      expect(EN_FOR_ARABIC_KEYS[key], `missing English translation for ${key}`).toBeTruthy();
      expect(EN_FOR_ARABIC_KEYS[key]).not.toBe(key);
    }
  });
});
