/** E2E 3: التحويل المخزني — القائمة + نافذة إنشاء التحويل. */
import { test, expect } from "@playwright/test";

test.describe("التحويل المخزني", () => {
  test("قائمة التحويلات تفتح بفلاترها", async ({ page }) => {
    await page.goto("/transfers");
    await expect(page.getByRole("heading", { name: /تحويل|التحويلات/ })).toBeVisible({ timeout: 10000 });
    await expect(page.getByRole("button", { name: /جديد/ }).first()).toBeVisible();
  });

  test("نافذة إنشاء التحويل تفتح", async ({ page }) => {
    await page.goto("/transfers");
    await page.getByRole("button", { name: /جديد/ }).first().click();
    await expect(page.getByText(/من مخزن|إلى مخزن|المخزن/).first()).toBeVisible({ timeout: 10000 });
    const cancel = page.getByRole("button", { name: /إلغاء/ }).first();
    if (await cancel.isVisible()) await cancel.click();
  });
});
