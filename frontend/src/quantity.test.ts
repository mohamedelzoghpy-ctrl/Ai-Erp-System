import { describe, expect, it } from "vitest";
import { normalizeQuantityInput } from "./quantity";

describe("normalizeQuantityInput", () => {
  it("accepts Arabic, Persian, and full-width digits", () => {
    expect(normalizeQuantityInput("١٢٣")).toBe("123");
    expect(normalizeQuantityInput("۱۲۳")).toBe("123");
    expect(normalizeQuantityInput("１２３")).toBe("123");
  });

  it("normalizes decimal separators and Arabic grouping marks", () => {
    expect(normalizeQuantityInput("١٢٫٥")).toBe("12.5");
    expect(normalizeQuantityInput("١٬٢٣٤٫٥")).toBe("1234.5");
    expect(normalizeQuantityInput("۱۲,۵")).toBe("12.5");
  });

  it("preserves decimals unless the integer-quantity permission is enabled", () => {
    expect(normalizeQuantityInput("١٢٫٥", true)).toBe("12");
    expect(normalizeQuantityInput("١٢", true)).toBe("12");
  });
});
