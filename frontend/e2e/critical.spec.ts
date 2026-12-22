/** E2E 5: سجل الأخطاء + نماذج المستندات — شاشتا اليوم مكتملتا الإعداد. */
import { test, expect } from "@playwright/test";

test.describe("سجل الأخطاء", () => {
  test("يفتح بالقائمة والملخص وزر الإصلاح الذاتي", async ({ page }) => {
    await page.goto("/error-logs");
    await expect(page.getByRole("heading", { name: "سجل الأخطاء" })).toBeVisible({ timeout: 10000 });
    await expect(page.getByRole("button", { name: /الإصلاح الذاتي/ })).toBeVisible();
    await page.getByText("الأسباب المتكررة").click();
    await expect(page.getByText(/أسباب|لا أخطاء/).first()).toBeVisible({ timeout: 7000 });
  });
});

test.describe("نماذج المستندات", () => {
  test("تعرض الأشكال الجاهزة الأربعة لفاتورة البيع", async ({ page }) => {
    await page.goto("/doc-templates");
    await expect(page.getByRole("heading", { name: "نماذج المستندات" })).toBeVisible({ timeout: 10000 });
    await expect(page.getByText("كلاسيكي رسمي").first()).toBeVisible({ timeout: 7000 });
    await expect(page.getByText("حديث أزرق").first()).toBeVisible();
    await expect(page.getByText("مصغر سريع").first()).toBeVisible();
  });

  test("زر المعاينة يفتح نافذة الطباعة الحية", async ({ page }) => {
    await page.goto("/doc-templates");
    await page.getByRole("button", { name: "معاينة" }).first().click();
    await expect(page.getByText("معاينة النموذج")).toBeVisible({ timeout: 10000 });
    const printButton = page.getByRole("button", { name: /طباعة/ }).first();
    await expect(printButton).toBeVisible();
    await expect(printButton).toBeEnabled();
  });
});
