/** E2E 2: فاتورة البيع — القائمة تعرض مسودات، ونافذة البيع الجديد تفتح بحقولها. */
import { test, expect } from "@playwright/test";

test.describe("فاتورة البيع", () => {
  test("قائمة المبيعات تفتح وتعرض الجدول", async ({ page }) => {
    await page.goto("/sales-orders");
    await expect(page.getByRole("heading", { name: /مسودة المبيعات|المبيعات/ })).toBeVisible({ timeout: 10000 });
    await expect(page.getByRole("button", { name: /بيع جديد|جديد/ }).first()).toBeVisible();
    const main = page.getByRole("main");
    await expect(main.locator("tbody tr").first().or(main.getByText("لا توجد أوامر.", { exact: true }))).toBeVisible();
  });

  test("نافذة بيع جديد تفتح بحقل العميل والبنود", async ({ page }) => {
    await page.goto("/sales-orders");
    await page.getByRole("button", { name: /بيع جديد|جديد/ }).first().click();
    await expect(page.getByText(/بيانات الفاتورة|اسم العميل|العميل/).first()).toBeVisible({ timeout: 10000 });
    // إغلاق النافذة بلا حفظ — اختبار عرض لا كتابة
    const cancel = page.getByRole("button", { name: /إلغاء/ }).first();
    if (await cancel.isVisible()) await cancel.click();
  });
});
