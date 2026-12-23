import {test, expect} from "@playwright/test";

test("MRP filters proposals and invalidates outdated calculations", async ({page}) => {
  await page.route("**/api/mrp?*", route => route.fulfill({json: {
    generated_at: "2026-12-20T08:00:00Z", include_safety: false,
    summary: {direct_shortages:1, component_shortages:1, purchase_count:1, produce_count:1},
    rows: ["purchase","produce"].map((action,i) => ({
      action, product_id:i+1, level:i, sku:"PART"+i, name:"Item "+i, gross:5, on_hand:2,
      net:3, suggested_qty:3, supplier_name:i ? null : "Factory A"
    }))
  }}));
  await page.goto("/mrp");
  const calculate = page.getByRole("button",{name:"احسب الاحتياجات"});
  await calculate.click();
  await page.getByLabel(/نوع المقترح/).selectOption("purchase");
  await expect(page.locator(".mrp-table tbody tr")).toHaveCount(1);
  await expect(page.locator(".mrp-table")).toContainText("Factory A");
  await page.getByLabel(/بحث بالصنف/).fill("part1");
  await expect(page.getByText("لا توجد نتائج مطابقة للتصفية")).toBeVisible();
  await page.getByRole("radio",{name:/أوامر بيع مسودات/}).click();
  await expect(page.locator(".mrp-table")).toHaveCount(0);
  await calculate.click();
  await expect(page.locator(".mrp-table tbody tr")).toHaveCount(2);
  await page.getByLabel(/احتساب حد إعادة الطلب/).check();
  await expect(page.locator(".mrp-table")).toHaveCount(0);
});

test("work center exceptions respond to available hours", async ({page}) => {
  await page.route("**/api/production-orders/reports/work-centers", route => route.fulfill({json:{
    rows:[], loads:[60,540].map((minutes,i) => ({work_center_id:i+1, name:"Center"+i,
      day:"2026-12-20", remaining_minutes:minutes, order_codes:["WO"+i], unknown_durations:0, active:true}))
  }}));
  await page.goto("/work-centers");
  await page.getByLabel(/الحالات التي تحتاج مراجعة/).check();
  await expect(page.getByText("WO0")).toHaveCount(0);
  await expect(page.getByText("WO1")).toBeVisible();
  await page.getByLabel(/ساعات العمل المتاحة/).fill("10");
  await expect(page.getByText("لا توجد أحمال مطابقة للتصفية")).toBeVisible();
});
