import { useState } from "react";
import { toast } from "../toast";
import { api } from "../api";
import { useI18n } from "../i18n";
import { money, num } from "../format";
import { useFetch, usePagedList } from "../hooks";
import type { Product, Warehouse } from "../types";
import { Alert, Empty, Field, Loading, PageHeader, Pager } from "../ui";
import { useAuth } from "../auth";

export default function WarehouseBalances() {
  const { can } = useAuth();
  const canViewCost = can("inventory.product.cost_view");
  const { t } = useI18n();
  const warehouses = useFetch(() => api.get<Warehouse[]>("/warehouses?is_active=true&limit=500"), "wb-wh");
  const [warehouseId, setWarehouseId] = useState("");
  const [stockedOnly, setStockedOnly] = useState(true);

  // ترقيم صفحات كامل مثل صفحة المنتجات — بلا حد 1000 صف، ولا جلب قبل اختيار المخزن
  const products = usePagedList<Product>(
    "/products",
    { stock_warehouse_id: warehouseId || undefined, is_active: true, min_qty: stockedOnly ? 1 : undefined },
    warehouseId !== "",
  );

  const rows = products.data ?? [];
  const [minEdits, setMinEdits] = useState<Record<number, string>>({});
  const [maxEdits, setMaxEdits] = useState<Record<number, string>>({});
  const saveMin = async (productId: number) => {
    const raw = minEdits[productId];
    if (raw === undefined) return;
    try {
      await api.post(`/products/${productId}/min-level`, {
        warehouse_id: Number(warehouseId),
        min_level: raw === "" ? null : raw,
      });
      setMinEdits((m) => { const n = { ...m }; delete n[productId]; return n; });
      products.reload();
    } catch (e) { toast((e as Error).message, "error"); }
  };
  const saveMax = async (productId: number) => {
    const raw = maxEdits[productId];
    if (raw === undefined) return;
    try {
      await api.post(`/products/${productId}/min-level`, {
        warehouse_id: Number(warehouseId),
        max_level: raw === "" ? null : raw,
      });
      setMaxEdits((m) => { const n = { ...m }; delete n[productId]; return n; });
      products.reload();
    } catch (e) { toast((e as Error).message, "error"); }
  };
  // الإجماليات من الخادم (المجموعة المصفّاة كاملة عبر رؤوس X-Stock-*) لا الصفحة الحالية
  const stockTotals = products.stockTotals;
  const totalQty = stockTotals ? stockTotals.qty : rows.reduce((s, p) => s + (p.warehouse_quantity ?? 0), 0);
  const totalCost = stockTotals ? stockTotals.cost : rows.reduce((s, p) => s + (p.warehouse_quantity ?? 0) * Number(p.cost_price), 0);
  const totalSale = stockTotals ? stockTotals.sale : rows.reduce((s, p) => s + (p.warehouse_quantity ?? 0) * Number(p.sale_price), 0);

  const selWarehouse = warehouses.data?.find((w) => String(w.id) === warehouseId);

  return (
    <>
      <PageHeader title={t("warehouseBalances.title")}>
        {warehouseId && rows.length > 0 && (
          <button className="btn-print pill-lg" onClick={() => {
            void (async () => {
              // الطباعة تعرض كل الصفوف المصفّاة لا الصفحة الحالية فقط
              const all: Product[] = [];
              try {
                for (let skip = 0; skip < products.total; skip += 1000) {
                  const pg = await api.getPage<Product>(`/products?stock_warehouse_id=${warehouseId}&limit=1000&is_active=true${stockedOnly ? "&min_qty=1" : ""}&skip=${skip}`);
                  all.push(...pg.items);
                }
              } catch (e) { toast((e as Error).message, "error"); return; }
              const f = document.createElement("iframe"); f.style.cssText = "position:fixed;right:0;bottom:0;border:0;width:0;height:0;"; document.body.appendChild(f); const w = f.contentWindow;
              if (!w) return;
              const rowsHtml = all.map((p) => {
              const q = p.warehouse_quantity ?? 0;
              return `<tr>
                <td>${p.sku}</td>
                <td>${p.name}</td>
                <td>${num(q)}</td>
                ${canViewCost ? `<td>${money(p.cost_price)}</td><td>${money(q * Number(p.cost_price))}</td>` : ""}
                <td>${money(p.sale_price)}</td>
                <td>${money(q * Number(p.sale_price))}</td>
              </tr>`;
            }).join("");
            w.document.write(`<!doctype html><html lang="ar" dir="rtl"><head><meta charset="UTF-8"><title>${t("warehouseBalances.title")}</title>
              <style>
                body { font-family: Tahoma, Arial, sans-serif; padding: 16px; }
                h1 { text-align: center; }
                table { width: 100%; border-collapse: collapse; }
                th, td { border: 1px solid #999; padding: 6px 8px; text-align: center; }
                th { background: #eee; }
                tfoot td { font-weight: bold; background: #f3f4f6; }
              </style></head><body>
              <h1>${t("warehouseBalances.title")} — ${selWarehouse?.name ?? ""}</h1>
              <table>
                <thead><tr>
                  <th>${t("warehouseBalances.code")}</th><th>${t("warehouseBalances.productName")}</th><th>${t("warehouseBalances.qty")}</th><th>${t("warehouseBalances.costPrice")}</th><th>${t("warehouseBalances.salePrice")}</th><th>${t("warehouseBalances.costValue")}</th><th>${t("warehouseBalances.saleValue")}</th>
                </tr></thead>
                <tbody>${rowsHtml}</tbody>
                <tfoot><tr>
                  <td colspan="2" style="text-align:end;font-weight:bold;">${t("warehouseBalances.total")}</td>
                  <td>${num(totalQty)}</td>
                  <td>—</td>
                  <td>—</td>
                  <td>${money(totalCost)}</td>
                  <td>${money(totalSale)}</td>
                </tr></tfoot>
              </table>
              </body></html>`);
            w.document.close(); w.focus(); setTimeout(() => { try { w.print(); } catch { /* ignore */ } }, 400); w.addEventListener("afterprint", () => setTimeout(() => f.remove(), 500)); setTimeout(() => f.remove(), 120000);
            })();
          }}>
            طباعة
          </button>
        )}
      </PageHeader>
      <Alert>{products.error || warehouses.error}</Alert>

      <div className="card" style={{ padding: 20, marginBottom: 16 }}>
        <div className="form-grid">
          <Field label={t("common.warehouse")}>
            <select value={warehouseId} onChange={(e) => setWarehouseId(e.target.value)} aria-label={t("common.warehouse")}>
              <option value="">— {t("warehouseBalances.selectWarehouse")} —</option>
              {warehouses.data?.map((w) => (
                <option key={w.id} value={w.id}>{w.name} ({w.code})</option>
              ))}
            </select>
          </Field>
          <Field label={t("الأصناف المتوفر منها فقط")}>
            <label style={{ display: "flex", alignItems: "center", gap: 8, cursor: "pointer" }}>
              <input type="checkbox" checked={stockedOnly} onChange={(e) => setStockedOnly(e.target.checked)} />
              <span>{t("كمية ١ أو أكثر")}</span>
            </label>
          </Field>
        </div>
        {selWarehouse && (
          <p className="muted" style={{ marginTop: 8, marginBottom: 0 }}>
            {selWarehouse.name} · {selWarehouse.location || "—"}
          </p>
        )}
      </div>

      {warehouseId && (
        <div className="card table-wrap">
          {products.loading && !products.data ? (
            <Loading />
          ) : rows.length > 0 ? (
            <table>
              <thead>
                <tr>
                  <th>{t("warehouseBalances.code")}</th>
                  <th>{t("warehouseBalances.productName")}</th>
                  <th className="num">{t("warehouseBalances.qty")}</th>
                  <th className="num" title={t("حد الطلب الأدنى لهذا المخزن — يتجاوز العام للمنتج عند ضبطه")}>{t("حد أدنى (خاص)")}</th>
                  <th className="num" title={t("مع الحد الأقصى: اقتراح الشراء يطلب حتى امتلاء المخزن لهذا الصنف")}>{t("حد أقصى (خاص)")}</th>
                  <th className="num">{t("warehouseBalances.costPrice")}</th>
                  <th className="num">{t("warehouseBalances.salePrice")}</th>
                  <th className="num">{t("warehouseBalances.costValue")}</th>
                  <th className="num">{t("warehouseBalances.saleValue")}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((p) => {
                  const q = p.warehouse_quantity ?? 0;
                  return (
                    <tr key={p.id}>
                      <td dir="ltr">{p.sku}</td>
                      <td>{p.name}</td>
                      <td className="num">{num(q)}</td>
                      <td className="num">
                        <input
                          dir="ltr" type="number" min="0" step="1" style={{ width: 76, textAlign: "end" }}
                          value={minEdits[p.id] ?? (p.warehouse_min_level != null ? String(p.warehouse_min_level) : "")}
                          placeholder="عام"
                          onChange={(e) => setMinEdits((m) => ({ ...m, [p.id]: e.target.value }))}
                          onBlur={() => saveMin(p.id)}
                        />
                      </td>
                      <td className="num">
                        <input
                          dir="ltr" type="number" min="0" step="1" style={{ width: 76, textAlign: "end" }}
                          value={maxEdits[p.id] ?? (p.warehouse_max_level != null ? String(p.warehouse_max_level) : "")}
                          placeholder="—"
                          onChange={(e) => setMaxEdits((m) => ({ ...m, [p.id]: e.target.value }))}
                          onBlur={() => saveMax(p.id)}
                        />
                      </td>
                      {canViewCost && <td className="num">{money(p.cost_price)}</td>}
                      <td className="num">{money(p.sale_price)}</td>
                      {canViewCost && <td className="num">{money(q * Number(p.cost_price))}</td>}
                      <td className="num">{money(q * Number(p.sale_price))}</td>
                    </tr>
                  );
                })}
                <tr style={{ fontWeight: 700, background: "#f7f9fb" }}>
                  <td colSpan={2}>{t("warehouseBalances.total")}</td>
                  <td className="num">{num(totalQty)}</td>
                  <td className="num">—</td>
                  <td className="num">—</td>
                  <td className="num">—</td>
                  <td className="num">{money(totalCost)}</td>
                  <td className="num">{money(totalSale)}</td>
                </tr>
              </tbody>
            </table>
          ) : (
            <Empty>{t("warehouseBalances.noProducts")}</Empty>
          )}
          {rows.length > 0 && <Pager list={products} />}
        </div>
      )}
    </>
  );
}