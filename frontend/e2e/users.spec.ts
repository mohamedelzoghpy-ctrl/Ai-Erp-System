/** E2E 4: إدارة المستخدمين — القائمة + فلتر الحالة + عدم ظهور مدير النظام. */
import { test, expect } from "@playwright/test";

test.describe("إدارة المستخدمين", () => {
  test("القائمة تعرض الموظفين مع فلتر الحالة", async ({ page }) => {
    await page.goto("/users");
    await expect(page.getByRole("heading", { name: /قائمة المستخدمين/ })).toBeVisible({ timeout: 10000 });
    // فلتر الحالة الجديد موجود بجانب البحث
    const statusFilter = page.locator("select").first();
    await expect(statusFilter).toBeVisible();
    await expect(page.locator("main tbody tr").first().or(page.getByText("لا يوجد مستخدمون.", { exact: true }))).toBeVisible();
    await expect(page.getByRole("cell", { name: "admin", exact: true })).toHaveCount(0);
  });

  test("فلتر الموقوفين يعرض الحسابات الموقوفة عند اختياره", async ({ page }) => {
    await page.goto("/users");
    const filter = page.getByRole("combobox", { name: "الحالة", exact: true });
    const response = page.waitForResponse(r => r.url().includes("/auth/users?status=inactive"));
    await filter.selectOption("inactive");
    const result = await response;
    expect(result.ok()).toBeTruthy();
    const rows = await result.json();
    expect(rows.every((u: { is_active: boolean }) => !u.is_active)).toBeTruthy();
    if (rows.length) {
      await expect(page.locator("main tbody tr").first()).toBeVisible();
    } else {
      await expect(page.getByText("لا يوجد مستخدمون.", { exact: true })).toBeVisible();
    }
  });
});
