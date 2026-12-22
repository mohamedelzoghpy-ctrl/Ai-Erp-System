/** اختبار حدود الخطأ الجذرية: عطل رسم يعرض رسالة الاسترجاع بدل إفراغ الصفحة
 *  (الشاشة البيضاء عند تسجيل الخروج — عطل 2026-11-29). */
import { describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { RootErrorBoundary } from "./ErrorBoundary";

vi.mock("./api", () => ({
  api: { post: vi.fn().mockResolvedValue({}) },
}));

function Boom(): never {
  throw new Error("Minified React error #426");
}

describe("RootErrorBoundary", () => {
  it("عطل رسم → رسالة استرجاع وزر إعادة تحميل بدل شاشة بيضاء", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    render(
      <RootErrorBoundary>
        <Boom />
      </RootErrorBoundary>,
    );
    expect(screen.getByText("حدث خطأ غير متوقع")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "إعادة تحميل الصفحة" })).toBeInTheDocument();
    spy.mockRestore();
    cleanup();
  });

  it("بلا عطل → الأبناء يُعرضون طبيعيًا", () => {
    render(
      <RootErrorBoundary>
        <div>المحتوى الطبيعي</div>
      </RootErrorBoundary>,
    );
    expect(screen.getByText("المحتوى الطبيعي")).toBeInTheDocument();
    cleanup();
  });
});
