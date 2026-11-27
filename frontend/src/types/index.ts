// Mirrors the backend response schemas. Decimal values arrive from FastAPI as strings.
// (مقسّم إلى موديولات حسب النطاق — إعادة تصدير كل الأسماء يبقى الاستيراد من "./types" كما هو.)

export * from "./platform";
export * from "./inventory";
export * from "./orders";
export * from "./accounting";
export * from "./reports";
export * from "./manufacturing";
export * from "./hr";
export * from "./tax";
