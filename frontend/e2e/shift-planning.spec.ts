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

test("schedule fetches all priority pages for both the week and queue", async ({page}) => {
  await page.route("**/api/production-orders?**", async route => {
    const params = new URL(route.request().url()).searchParams;
    if (params.get("sort") !== "priority") return route.continue();
    const week = params.get("scheduled_from");
    const total = week ? 1001 : 301;
    const skip = Number(params.get("skip"));
    const size = Math.min(Number(params.get("limit")), total - skip);
    const rows = Array.from({length:size},(_,i)=>({
      id:skip+i+1, code:(week?"WK":"Q")+(skip+i), qty_planned:1, status:"draft",
      priority:skip+i===0?1:5, scheduled_date:week, product_name:"Demo"
    }));
    await route.fulfill({json:rows, headers:{"X-Total-Count":String(total)}});
  });
  await page.goto("/production-orders");
  await page.getByRole("button",{name:/📅 الجدولة/}).click();
  const pool = page.locator(".sched-pool .sched-chip");
  await expect(pool).toHaveCount(301);
  await expect(pool.first()).toContainText("Q0");
  await expect(page.locator(".sched-grid .sched-chip")).toHaveCount(1001);
  await page.getByLabel("بحث في انتظار الجدولة").fill("Q300");
  await expect(pool).toHaveCount(1);
});
