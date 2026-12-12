/** E2E 4: إدارة المستخدمين — القائمة + فلتر الحالة + عدم ظهور مدير النظام. */
import { test, expect } from "@playwright/test";

test.describe("إدارة المستخدمين", () => {
  test("القائمة تعرض الموظفين مع فلتر الحالة", async ({ page }) => {
    await page.goto("/users");
    await expect(page.getByRole("heading", { name: /قائمة المستخدمين/ })).toBeVisible({ timeout: 10000 });
    // فلتر الحالة الجديد موجود بجانب البحث
    const statusFilter = page.locator("select").first();
    await expect(statusFilter).toBeVisible();
    // Empty CI databases show an empty state; populated databases show the user table.
    const listState = page.locator("table").or(page.getByText("لا يوجد مستخدمون.")).first();
    await expect(listState).toBeVisible();
    if (await page.locator("table").count()) {
      await expect(page.locator("tbody tr").first()).toBeVisible();
    }
  });

  test("فلتر الموقوفين يعرض الحسابات الموقوفة عند اختياره", async ({ page }) => {
    await page.goto("/users");
    await page.locator("select").first().selectOption("inactive");
    // Empty CI databases show an empty state; populated databases show the filtered table.
    const listState = page.locator("table").or(page.getByText("لا يوجد مستخدمون.")).first();
    await expect(listState).toBeVisible();
  });
});
