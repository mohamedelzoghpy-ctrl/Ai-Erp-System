import {test,expect} from "@playwright/test";
test("مطابقة المخزون مع الدفاتر وتنزيل التقرير", async ({page}) => {
  await page.goto("/accounting");
  await page.getByText("التقارير", {exact:true}).last().click();
  await page.getByRole("button", {name:"مطابقة المخزون",exact:true}).click();
  await expect(page.getByText(/إجمالي الدفاتر/)).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByRole("button", {name:"تصدير المطابقة Excel"}).click();
  expect((await download).suggestedFilename()).toMatch(/^inventory-.*\.xlsx$/);
});

test("مدير المنصة يفتح إدارة الشركات من القائمة", async ({ page }) => {
  await page.goto("/");
  const manage = page.locator(".nav-company-admin");
  await manage.click();
  await expect(page.getByRole("heading", { name: "الشركات المسجلة" })).toBeVisible();
});
