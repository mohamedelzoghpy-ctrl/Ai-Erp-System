/** مشتركات شاشة الأوامر — نوع الاتجاه وإعداداته ودالة إرسال الفاتورة على واتساب (مقسّم من Orders.tsx). */
import { api } from "../../api";
import { toast } from "../../toast";
import { dateTime, money, num } from "../../format";
import type { OrderStatus } from "../../types";

export type Kind = "purchase" | "sales";


export interface KindConfig {
  title: string;
  /** singular word for one document, used across headings and confirmations */
  orderWord: string;
  path: string;
  partyPath: string;
  partyField: "supplier_id" | "customer_id";
  partyLabel: string;
  priceField: "unit_cost" | "unit_price";
  priceLabel: string;
  newLabel: string;
  /** the transition that moves stock */
  commit: { path: string; label: string; confirmText: string };
  /** status after commit */
  doneStatus: OrderStatus;
  /** fallback file name prefix for downloads */
  docPrefix: string;
  returnPath: string;
  returnWord: string;
  refundLabel: string;
}


// ==== إرسال الفاتورة للعميل على واتساب (wa.me deep-link — بدون أي API مدفوع) ====
function normalizeWaPhone(phone: string | null | undefined): string | null {
  if (!phone) return null;
  let digits = phone.replace(/[^\d]/g, "");
  if (digits.startsWith("0020")) digits = digits.slice(2);
  else if (digits.startsWith("+20")) digits = "20" + digits.slice(3);
  else if (digits.startsWith("0")) digits = "20" + digits.slice(1);
  return digits.length >= 10 ? digits : null;
}

function invoiceWhatsAppText(order: any, partyName: string, orderWord: string): string {
  const cur = "ج.م";
  const lines = (order.items ?? [])
    .map((it: any) => `• ${it.product_name ?? ""} × ${num(it.quantity)} = ${money(Number(it.quantity) * Number(it.unit_price))} ${cur}`)
    .join("\n");
  const paid = Number(order.paid_amount ?? 0);
  const balance = Number(order.balance_due ?? 0);
  return [
    `🧾 ${orderWord} #${order.id}`,
    `📅 ${dateTime(order.created_at)}`,
    `👤 ${partyName}`,
    "━━━━━━━━━━━━━━",
    lines,
    "━━━━━━━━━━━━━━",
    `💰 الإجمالي: ${money(order.total_amount)} ${cur}`,
    paid > 0 ? `✅ المدفوع: ${money(paid)} ${cur}` : "",
    balance > 0 ? `⏳ المتبقي: ${money(balance)} ${cur}` : "",
    "",
    "شكرًا لتعاملكم معنا 🌟",
  ].filter(Boolean).join("\n");
}

export async function sendInvoiceWhatsApp(cfg: KindConfig, orderId: number, partyName?: string) {
  // التاب يُفتح فورًا داخل الحدث (قبل أي await) حتى لا يمنعه حاجب النوافذ المنبثقة، ثم يُوجَّه لواتساب
  const w = window.open("", "_blank");
  try {
    const order: any = await api.get(`${cfg.path}/${orderId}`);
    let phone: string | null = null;
    if (order.customer_id) {
      const c = await api.get<{ phone: string | null }>(`/${cfg.partyPath}/${order.customer_id}`);
      phone = normalizeWaPhone(c?.phone);
    }
    if (!w) {
      toast("تم منع فتح نافذة واتساب — اسمح بالنوافذ المنبثقة لهذا الموقع");
      return;
    }
    if (!phone) {
      w.close();
      toast("لا يوجد رقم هاتف صالح للعميل — أضف الرقم في ملف العميل (بصيغة 01xxxxxxxxx)");
      return;
    }
    const msg = invoiceWhatsAppText(order, partyName ?? order.party_name ?? "", cfg.orderWord);
    w.location.href = `https://wa.me/${phone}?text=${encodeURIComponent(msg)}`;
  } catch (e) {
    try { w?.close(); } catch { /* ignore */ }
    toast((e as Error).message, "error");
  }
}

