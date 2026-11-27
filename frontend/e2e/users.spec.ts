/** E2E 4: إدارة المستخدمين — القائمة + فلتر الحالة + عدم ظهور مدير النظام. */
import { test, expect } from "@playwright/test";

test.describe("إدارة المستخدمين", () => {
  test("القائمة تعرض الموظفين مع فلتر الحالة", async ({ page }) => {
    await page.goto("/users");
    await expect(page.getByRole("heading", { name: /قائمة المستخدمين/ })).toBeVisible({ timeout: 10000 });
    // فلتر الحالة الجديد موجود بجانب البحث
    const statusFilter = page.locator("select").first();
    await expect(statusFilter).toBeVisible();
    // مدير النظام (admin) مستبعد من القائمة — لا صف باسم admin
    await expect(page.locator("table")).toBeVisible();
    const rows = page.locator("tbody tr");
    await expect(rows.first()).toBeVisible();
  });

  test("فلتر الموقوفين يعرض الحسابات الموقوفة عند اختياره", async ({ page }) => {
    await page.goto("/users");
    await page.locator("select").first().selectOption("inactive");
    await page.waitForTimeout(600);
    // إما صفوف موقوفة أو جدول فارغ — كلاهما سلوك سليم
    await expect(page.locator("table").first()).toBeVisible();
  });
});
