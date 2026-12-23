/** المزامنة: سحب دلتا (bootstrap?since) + دفع طوابير الأوفلاين (أوردرات + CRM) — idempotent. */
import { api } from "./api";
import {
  setMeta, getMeta, upsertProducts, upsertCustomers, replacePriceListItems, upsertLeads, replaceStock,
  listPendingOrders, bumpPendingOrder, acknowledgeOrder,
  listPendingCrmActivities, removePendingCrmActivity,
  listPendingCrmStages, removePendingCrmStage,
} from "./db";

/** حجم دفعة الرفع — حد الـAPI 100 نرسل بنصفه هامشًا، والدفعات تتعاقب حتى نفاد الطابور. */
const PUSH_CHUNK = 50;

export async function pullBootstrap(): Promise<{ products: number; customers: number; leads: number }> {
  const since = getMeta("last_sync");
  const qs = since ? `?since=${encodeURIComponent(since)}` : "";
  const data = await api.get<any>(`/sync/bootstrap${qs}`);
  const warehouse = data.default_warehouse_id;
  if (![data.products, data.customers, data.stock, data.price_lists, data.crm_leads].every(Array.isArray)
      || !data.server_time || !Number.isFinite(Date.parse(data.server_time))
      || (warehouse !== null && (!Number.isSafeInteger(warehouse) || warehouse <= 0))
      || (warehouse === null && data.stock.length)
      || data.price_lists.some((pl: any) => !Array.isArray(pl.items))) {
    throw new Error("بيانات المزامنة غير مكتملة");
  }
  upsertProducts(data.products);
  replaceStock(data.stock, warehouse);
  upsertCustomers(data.customers);
  upsertLeads(data.crm_leads);
  replacePriceListItems(data.price_lists.flatMap((pl: any) =>
    pl.items.map((it: any) => ({ ...it, price_list_id: pl.id }))));
  setMeta("last_sync", data.server_time);
  return { products: data.products?.length ?? 0, customers: data.customers?.length ?? 0, leads: data.crm_leads?.length ?? 0 };
}

export interface PushResult {
  pushed: number;
  failed: number;
  errors: string[];
}

export async function pushPendingOrders(): Promise<PushResult> {
  const pending = listPendingOrders();
  if (!pending.length) return { pushed: 0, failed: 0, errors: [] };

  let pushed = 0, failed = 0;
  const errors: string[] = [];
  // دفعات متتابعة (PUSH_CHUNK) — فشل شبكة يوقف الحلقة والبقية تبقى في الطابور للمزامنة التالية
  for (let i = 0; i < pending.length; i += PUSH_CHUNK) {
    const chunk = pending.slice(i, i + PUSH_CHUNK);
    try {
      const resp = await api.post<{ results: { client_ref: string; status: string; order_id: number | null; error: string | null }[] }>(
        "/sync/orders",
        { orders: chunk.map((p) => JSON.parse(p.payload)) }
      );
      const replies = new Map(resp.results.map(r => [r.client_ref, r]));
      for (const original of chunk) {
        const r = replies.get(original.client_ref);
        if (!r || ((r.status === "created" || r.status === "duplicate") &&
          (!Number.isSafeInteger(r.order_id) || Number(r.order_id) <= 0))) {
          failed++;
          errors.push(`${original.client_ref}: لم يصل تأكيد صالح، سيعاد الإرسال`);
          continue;
        }
        if (r.status === "created" || r.status === "duplicate") {
          const parsed = JSON.parse(original.payload);
          acknowledgeOrder(r.order_id!, original.client_ref, String(parsed.total ?? ""));
          pushed++;
        } else {
          failed++;
          const msg = r.error ?? "خطأ غير معروف";
          errors.push(`${r.client_ref}: ${msg}`);
          bumpPendingOrder(r.client_ref, msg);
        }
      }
    } catch (e: any) {
      failed += chunk.length;
      errors.push(`دفعة ${Math.floor(i / PUSH_CHUNK) + 1} (${chunk.length} أوردر): ${e.message ?? "فشل الشبكة"}`);
      break; // الشبكة ساقطة — لا معنى لمحاولة الدفعات التالية الآن
    }
  }
  return { pushed, failed, errors };
}

/** دورة مزامنة كاملة: دفع المعلق أولاً ثم سحب الجديد. */
export async function fullSync(): Promise<{ push: PushResult; pull: { products: number; customers: number; leads: number } }> {
  const crm = await pushPendingCrm();
  const push = await pushPendingOrders();
  const pull = await pullBootstrap();
  return { push: { pushed: push.pushed + crm.pushed, failed: push.failed + crm.failed, errors: [...crm.errors, ...push.errors] }, pull };
}

/** دفع أنشطة المتابعة وتغييرات المراحل المسجلة أوفلاين (idempotent بالـclient_ref / آخر حالة). */
let activeCrm: Promise<PushResult> | undefined;
export function pushPendingCrm(): Promise<PushResult> {
  return activeCrm ??= flushCrm().finally(() => { activeCrm = undefined; });
}

async function flushCrm(): Promise<PushResult> {
  const errors: string[] = [];
  const activities = listPendingCrmActivities();
  const stages = listPendingCrmStages();
  let pushed = 0;
  for (let i = 0; i < activities.length; i += PUSH_CHUNK) {
    const batch = activities.slice(i, i + PUSH_CHUNK);
    try {
      const res = await api.post<any>("/sync/crm/activities", { activities: batch.map(
        ({ client_ref, lead_id, kind, body }) => ({ client_ref, lead_id, kind, body })) });
      for (const row of batch) {
        const matches = res.results.filter((x: any) => x.client_ref === row.client_ref);
        const ack = matches[0];
        if (matches.length === 1 && ack.ok === true && Number.isSafeInteger(ack.id) && ack.id > 0) {
          removePendingCrmActivity(row.client_ref);
          pushed++;
        } else errors.push(ack?.reason ?? "تعذر تأكيد النشاط");
      }
    } catch {
      errors.push("تعذر رفع الأنشطة، ستبقى في الطابور");
      break;
    }
  }

  // The server acknowledges by lead, so send only one transition per lead per round.
  const queues = new Map<number, typeof stages>();
  for (const row of stages) {
    if (!queues.has(row.lead_id)) queues.set(row.lead_id, []);
    queues.get(row.lead_id)!.push(row);
  }
  while (queues.size) {
    const batch = Array.from(queues.values()).slice(0, PUSH_CHUNK).map(q => q[0]);
    try {
      const res = await api.post<any>("/sync/crm/stages", { updates: batch.map(
        ({ lead_id, status, lost_reason }) => ({ lead_id, status, lost_reason: lost_reason ?? undefined })) });
      for (const row of batch) {
        const matches = res.results.filter((x: any) => x.lead_id === row.lead_id);
        const ack = matches[0];
        if (matches.length !== 1 || ack.ok !== true || ack.status !== row.status) {
          errors.push(ack?.reason ?? "تعذر تأكيد مرحلة العميل " + row.lead_id);
          queues.delete(row.lead_id);
          continue;
        }
        removePendingCrmStage(row.id);
        pushed++;
        const queue = queues.get(row.lead_id)!;
        queue.shift();
        if (!queue.length) queues.delete(row.lead_id);
      }
    } catch {
      errors.push("تعذر رفع المراحل، ستبقى في الطابور");
      break;
    }
  }
  return { pushed, failed: activities.length + stages.length - pushed, errors };
}
