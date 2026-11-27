/** API_BASE: الافتراضي للمحاكي + التجاوز من إعداد التطبيق (extra.apiBaseUrl). */
jest.mock("expo-constants", () => ({ __esModule: true, default: { expoConfig: (global as any).__mockExpoConfig ?? null } }));

const loadConfig = (): string => {
  jest.resetModules();
  (global as any).__mockExpoConfig = undefined;
  return (require("../config") as typeof import("../config")).API_BASE;
};

const loadConfigWith = (extra: any): string => {
  jest.resetModules();
  (global as any).__mockExpoConfig = { extra };
  return (require("../config") as typeof import("../config")).API_BASE;
};

describe("config API_BASE", () => {
  test("الافتراضي: عنوان المحاكي 10.0.2.2:8000", () => {
    expect(loadConfig()).toBe("http://10.0.2.2:8000");
  });

  test("extra.apiBaseUrl يتجاوز الافتراضي (إنتاج https)", () => {
    expect(loadConfigWith({ apiBaseUrl: "https://erp.mozad.example" })).toBe("https://erp.mozad.example");
  });

  test("extra بدون apiBaseUrl يرجع للافتراضي", () => {
    expect(loadConfigWith({ something: "else" })).toBe("http://10.0.2.2:8000");
  });
});
