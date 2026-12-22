/** E2E 1: جولة دخول — الصفحة الرئيسية تعرض لوحة التحكم للمسجل، وصفحة الدخول للغير. */
import { test, expect } from "@playwright/test";

test.describe("الجلسة المصادقة", () => {
  test("المسجل يدخل لوحة التحكم مباشرة", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByRole("heading", { name: /لوحة|Dashboard|نظرة/ })).toBeVisible({ timeout: 10000 });
    // القائمة الجانبية موجودة (مجموعة المستخدمون ظاهرة للمدير)
    const users = page.getByRole("button", { name: /^المستخدمون/ });
    await expect(users).toBeVisible();
    await users.click();
    await expect(page.locator('a[href="/users"]')).toBeVisible();
  });

  test("صفحة الدخول تعرض النموذج عند إنهاء الجلسة", async ({ page }) => {
    // جلسة غير مسجلة: امسح التوكن ثم افتح /login
    await page.goto("/");
    await page.evaluate(() => localStorage.removeItem("erp_token"));
    await page.goto("/login");
    await expect(page.getByRole("button", { name: /دخول|تسجيل الدخول|login/i })).toBeVisible();
  });
});
