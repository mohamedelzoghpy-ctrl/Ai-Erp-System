import { defineConfig, devices } from "@playwright/test";

/** E2E ضد الحزمة العاملة (nginx + FastAPI + Postgres):
 *  المحلي:  docker compose up (الحزمة تعمل) ثم npm run test:e2e
 *  CI:      يشغّل حزمة معزولة ثم نفس الأمر (توثيق لاحقًا في الأسبوع الثاني)
 *  بيانات الدخول: E2E_USER (افتراضي admin) + E2E_PASSWORD (من .env أو البيئة) */

const BASE_URL = process.env.E2E_BASE_URL ?? "http://localhost:8080";

export default defineConfig({
  testDir: "./e2e",
  timeout: 45_000,
  expect: { timeout: 7_000 },
  fullyParallel: false, // الحزمة الحية — تسلسل آمن
  retries: process.env.CI ? 1 : 0,
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: BASE_URL,
    trace: "retain-on-failure",
    locale: "ar",
  },
  projects: [
    {
      name: "setup",
      testMatch: /auth\.setup\.ts/,
    },
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        // local-token.json يحمل origins + localStorage (erp_token) — الواجهة تدخل مسجلة
        storageState: "e2e/.auth/local-token.json",
      },
      dependencies: ["setup"],
    },
  ],
});
