import { describe, expect, it } from "vitest";
import { escapeHtml } from "./html";

describe("escapeHtml", () => {
  it("escapes HTML-significant characters in untrusted values", () => {
    expect(escapeHtml(`<img src=x onerror='alert("x")'>&`)).toBe(
      "&lt;img src=x onerror=&#39;alert(&quot;x&quot;)&#39;&gt;&amp;",
    );
  });

  it("renders nullish values as empty text", () => {
    expect(escapeHtml(null)).toBe("");
    expect(escapeHtml(undefined)).toBe("");
  });
});
