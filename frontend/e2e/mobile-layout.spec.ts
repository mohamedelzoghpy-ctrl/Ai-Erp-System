import { expect, test } from "@playwright/test";

test.use({ viewport: { width: 390, height: 844 } });

for (const path of ["/", "/permissions", "/budgets", "/pos", "/products", "/sales-orders", "/transfers"]) {
  test("Mobile layout " + path, async ({ page }) => {
    await page.goto(path, { waitUntil: "networkidle" });
    expect(new URL(page.url()).pathname).toBe(path);
    const menu = page.locator(".mobile-menu");
    await expect(menu).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
    await menu.click();
    await expect(page.locator("aside.sidebar")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.locator("aside.sidebar")).toBeHidden();
  });
}

test("Job posting loads company departments", async ({ page }) => {
  const response = page.waitForResponse(r => new URL(r.url()).pathname === "/api/company/departments");
  await page.goto("/hr/talent");
  expect((await response).status()).toBe(200);
  await page.getByRole("button", { name: /إعلان وظيفة/ }).click();
  await expect(page.getByText("إعلان وظيفة جديد").first()).toBeVisible();
});

for (const [path, width] of [
  ["/permissions", 1024], ["/users", 320], ["/reports/inventory", 360],
  ["/production-reports", 320], ["/reports/sales", 320], ["/reports/exec", 320],
  ["/reports/purchases", 320], ["/reports/inventory", 320],
] as const) {
  test(`Responsive ${path} at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    await page.goto(path, { waitUntil: "networkidle" });
    expect(new URL(page.url()).pathname).toBe(path);
    await expect(page.getByRole("main")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBe(0);
  });
}
