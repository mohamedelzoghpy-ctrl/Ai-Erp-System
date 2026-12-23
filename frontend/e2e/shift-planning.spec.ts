import { test, expect } from "@playwright/test";

test("changing shift hours invalidates a scheduling preview", async ({ page }) => {
  await page.goto("/production-orders");
  await page.getByRole("button", { name: /📅 الجدولة/ }).click();
  await page.getByRole("button", { name: "جدولة تلقائية" }).click();
  await page.getByRole("button", { name: "معاينة الخطة" }).click();
  const preview = page.getByRole("heading", { name: /معاينة ·/ });
  await expect(preview).toBeVisible();
  await page.locator('input[type="time"]').first().fill("08:15");
  await expect(preview).toHaveCount(0);
});
