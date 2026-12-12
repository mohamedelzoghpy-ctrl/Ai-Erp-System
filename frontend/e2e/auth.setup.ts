/** تجهيز جلسة المدير: دخول عبر API ثم حفظ الـ storageState لكل الاختبارات.
 *  بيانات الدخول من البيئة: E2E_USER (افتراضي admin) + E2E_PASSWORD (إلزامي). */
import { test as setup, expect } from "@playwright/test";

const user = process.env.E2E_USER ?? "admin";
const password = process.env.E2E_PASSWORD ?? "";

setup("تسجيل دخول المدير وحفظ الجلسة", async ({ request }) => {
  if (!password) {
    throw new Error("اضبط E2E_PASSWORD في البيئة (كلمة مرور حساب admin في النظام الحي)");
  }
  const res = await request.post("/api/auth/login", {
    form: { username: user, password },
  });
  expect(res.status(), "تسجيل الدخول فشل — تحقق من E2E_USER/E2E_PASSWORD").toBe(200);
  const { access_token } = await res.json();
  expect(access_token).toBeTruthy();

  const fs = await import("node:fs");
  fs.mkdirSync("e2e/.auth", { recursive: true });
  await request.storageState({ path: "e2e/.auth/admin.json" });

  // حقن التوكن في localStorage — الواجهة تقرأه عند الإقلاع (erp_token)
  // storageState لا يدعم localStorage مباشرة قبل فتح صفحة، لذا نكتبه من صفحة فارغة عبر init script في المشاريع الأخرى:
  // (الحل هنا: حفظه في ملف وقراءته في project use.storageState + init script)
  fs.writeFileSync(
    "e2e/.auth/local-token.json",
    JSON.stringify({
      origins: [
        {
          origin: process.env.E2E_BASE_URL ?? "http://localhost:8080",
          localStorage: [{ name: "erp_token", value: access_token }],
        },
      ],
    }),
  );
});
