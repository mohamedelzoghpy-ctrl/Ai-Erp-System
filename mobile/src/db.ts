/** قاعدة محلية (SQLite): كاش المزامنة + طابور الأوردرات الأوفلاين. */
import * as SQLite from "expo-sqlite";

export const db = SQLite.openDatabaseSync("mozad.db");

export function initDb() {
  db.execSync(`
    PRAGMA journal_mode = WAL;
    CREATE TABLE IF NOT EXISTS products (
      id INTEGER PRIMARY KEY, sku TEXT, name TEXT, unit TEXT,
      sale_price TEXT, updated_at TEXT
    );
    CREATE TABLE IF NOT EXISTS customers (
      id INTEGER PRIMARY KEY, name TEXT, phone TEXT,
      credit_limit TEXT, price_list_id INTEGER, balance TEXT, updated_at TEXT
    );
    CREATE TABLE IF NOT EXISTS price_list_items (
      price_list_id INTEGER, product_id INTEGER, unit_price TEXT,
      PRIMARY KEY (price_list_id, product_id)
    );
    CREATE TABLE IF NOT EXISTS pending_orders (
      client_ref TEXT PRIMARY KEY, payload TEXT NOT NULL,
      created_at TEXT NOT NULL, attempts INTEGER DEFAULT 0, last_error TEXT
    );
    CREATE TABLE IF NOT EXISTS synced_orders (
      order_id INTEGER PRIMARY KEY, client_ref TEXT, total TEXT,
      status TEXT, synced_at TEXT
    );
    CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
  `);
  // المتاح بالمخزن الافتراضي (2026-11-14): عمود مضاف لاحقًا — SQLite يقبل إضافته مرة واحدة
  try {
    db.execSync("ALTER TABLE products ADD COLUMN stock TEXT");
  } catch {
    /* العمود موجود بالفعل */
  }
  initCrmDb();
}

export function getMeta(key: string): string | null {
  const rows = db.getAllSync("SELECT value FROM meta WHERE key = ?", [key]) as { value: string }[];
  return rows.length ? rows[0].value : null;
}

export function setMeta(key: string, value: string) {
  db.runSync("INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", [key, value]);
}

/** كتابة دفعات داخل معاملات منفصلة — كتالوج كبير لا يعلق الإقلاع بمعاملة عملاقة. */
const UPSERT_BATCH = 500;

export interface ProductRow {
  id: number; sku: string; name: string; unit: string; sale_price: string;
  stock?: number | null; // المتاح بمخزن المندوب الافتراضي
}

export function upsertProducts(rows: (ProductRow & { updated_at: string })[]) {
  for (let i = 0; i < rows.length; i += UPSERT_BATCH) {
    const batch = rows.slice(i, i + UPSERT_BATCH);
    db.withTransactionSync(() => {
      for (const p of batch) {
        db.runSync(
          `INSERT INTO products (id, sku, name, unit, sale_price, stock, updated_at) VALUES (?,?,?,?,?,?,?)
           ON CONFLICT(id) DO UPDATE SET sku=excluded.sku, name=excluded.name, unit=excluded.unit,
           sale_price=excluded.sale_price, stock=excluded.stock, updated_at=excluded.updated_at`,
          [p.id, p.sku, p.name, p.unit, p.sale_price, p.stock != null ? String(p.stock) : null, p.updated_at]
        );
      }
    });
  }
}

export function replaceStock(rows: { product_id: number; quantity: number }[], warehouse: number | null) {
  db.withTransactionSync(() => {
    db.runSync("UPDATE products SET stock = ?", [warehouse === null ? null : "0"]);
    for (const s of rows) {
      db.runSync("UPDATE products SET stock = ? WHERE id = ?", [String(s.quantity), s.product_id]);
    }
    setMeta("default_warehouse_id", warehouse === null ? "" : String(warehouse));
  });
}

export function upsertCustomers(rows: any[]) {
  for (let i = 0; i < rows.length; i += UPSERT_BATCH) {
    const batch = rows.slice(i, i + UPSERT_BATCH);
    db.withTransactionSync(() => {
      for (const c of batch) {
        db.runSync(
          `INSERT INTO customers (id, name, phone, credit_limit, price_list_id, balance, updated_at)
           VALUES (?,?,?,?,?,?,?)
           ON CONFLICT(id) DO UPDATE SET name=excluded.name, phone=excluded.phone,
           credit_limit=excluded.credit_limit, price_list_id=excluded.price_list_id,
           balance=excluded.balance, updated_at=excluded.updated_at`,
          [c.id, c.name, c.phone ?? null, c.credit_limit ?? null, c.price_list_id ?? null, c.balance ?? "0", c.updated_at]
        );
      }
    });
  }
}

export function replacePriceListItems(items: any[]) {
  db.withTransactionSync(() => {
    db.runSync("DELETE FROM price_list_items");
    for (const it of items) {
      db.runSync(
        `INSERT INTO price_list_items (price_list_id, product_id, unit_price) VALUES (?,?,?)
         ON CONFLICT(price_list_id, product_id) DO UPDATE SET unit_price=excluded.unit_price`,
        [it.price_list_id, it.product_id, it.unit_price]
      );
    }
  });
}

export function listProducts(term: string): ProductRow[] {
  if (term.trim()) {
    return db.getAllSync(
      "SELECT * FROM products WHERE name LIKE ? OR sku LIKE ? ORDER BY name LIMIT 300",
      [`%${term}%`, `%${term}%`]
    ) as ProductRow[];
  }
  return db.getAllSync("SELECT * FROM products ORDER BY name LIMIT 300") as ProductRow[];
}

export function listCustomers(term: string): any[] {
  if (term.trim()) {
    return db.getAllSync(
      "SELECT * FROM customers WHERE name LIKE ? OR phone LIKE ? ORDER BY name LIMIT 300",
      [`%${term}%`, `%${term}%`]
    );
  }
  return db.getAllSync("SELECT * FROM customers ORDER BY name LIMIT 300");
}

/** سعر فعلي للعرض: قائمة أسعار العميل إن وُجدت وإلا سعر البيع. */
export function priceFor(product: ProductRow, priceListId: number | null): string {
  if (priceListId) {
    const rows = db.getAllSync(
      "SELECT unit_price FROM price_list_items WHERE price_list_id = ? AND product_id = ?",
      [priceListId, product.id]
    ) as { unit_price: string }[];
    if (rows.length) return rows[0].unit_price;
  }
  return product.sale_price;
}

export function queueOrder(clientRef: string, payload: object) {
  db.runSync(
    "INSERT INTO pending_orders (client_ref, payload, created_at, attempts, last_error) VALUES (?,?,?,0,NULL)",
    [clientRef, JSON.stringify(payload), new Date().toISOString()]
  );
}

/** سقف محاولات الرفع — بعده ينتقل الأوردر إلى «متعذر نهائيًا» ويخرج من الدوران (dead-letter). */
export const MAX_SYNC_ATTEMPTS = 5;

/** الأوردرات القابلة للرفع: ما لم يستنفد سقف المحاولات. */
export function listPendingOrders(): { client_ref: string; payload: string; attempts: number; last_error: string | null }[] {
  return db.getAllSync(
    "SELECT client_ref, payload, attempts, last_error FROM pending_orders WHERE attempts < ? ORDER BY created_at",
    [MAX_SYNC_ATTEMPTS]
  );
}

/** الأوردرات المتعذرة نهائيًا — تظهر للمناديب بزر إعادة محاولة يدوية. */
export function listDeadOrders(): { client_ref: string; payload: string; attempts: number; last_error: string | null }[] {
  return db.getAllSync(
    "SELECT client_ref, payload, attempts, last_error FROM pending_orders WHERE attempts >= ? ORDER BY created_at",
    [MAX_SYNC_ATTEMPTS]
  );
}

/** صفّر المحاولات وإعادة إدراج المتعذرة في دوران المزامنة (زر يدوي من الرئيسية). */
export function retryDeadOrders(): number {
  const r = db.runSync("UPDATE pending_orders SET attempts = 0, last_error = NULL WHERE attempts >= ?", [MAX_SYNC_ATTEMPTS]);
  return r.changes ?? 0;
}

export function removePendingOrder(clientRef: string) {
  db.runSync("DELETE FROM pending_orders WHERE client_ref = ?", [clientRef]);
}

export function bumpPendingOrder(clientRef: string, error: string) {
  db.runSync(
    "UPDATE pending_orders SET attempts = attempts + 1, last_error = ? WHERE client_ref = ?",
    [error, clientRef]
  );
}

export function recordSyncedOrder(orderId: number, clientRef: string, total: string, status: string) {
  db.runSync(
    "INSERT OR REPLACE INTO synced_orders (order_id, client_ref, total, status, synced_at) VALUES (?,?,?,?,?)",
    [orderId, clientRef, total, status, new Date().toISOString()]
  );
}

export function acknowledgeOrder(orderId: number, clientRef: string, total: string) {
  db.withTransactionSync(() => {
    recordSyncedOrder(orderId, clientRef, total, "draft");
    removePendingOrder(clientRef);
  });
}

export function listSyncedOrders(): any[] {
  return db.getAllSync("SELECT * FROM synced_orders ORDER BY synced_at DESC LIMIT 200");
}

// ---------------- CRM الميداني (المرحلة 3) ----------------
export function initCrmDb() {
  db.runSync(
    "CREATE TABLE IF NOT EXISTS crm_leads (" +
      "id INTEGER PRIMARY KEY, code TEXT, name TEXT, company_name TEXT, phone TEXT," +
      "address TEXT, source TEXT, status TEXT, expected_value TEXT," +
      "next_follow_up_at TEXT, notes TEXT, updated_at TEXT)"
  );
  // مراحل CRM: مفتاح تلقائي يسمح بتتابع تحديثات نفس القائد أوفلاين (بالأقدم أولاً) —
  // ترقية من المخطط القديم ذي المفتاح lead_id (2026-11-14)
  const stageCols = db.getAllSync("PRAGMA table_info(pending_crm_stages)") as { name: string }[];
  if (stageCols.length && !stageCols.some((c) => c.name === "id")) {
    db.runSync("ALTER TABLE pending_crm_stages RENAME TO pending_crm_stages_old");
    db.runSync(
      "CREATE TABLE pending_crm_stages (id INTEGER PRIMARY KEY AUTOINCREMENT, lead_id INTEGER, status TEXT, lost_reason TEXT)"
    );
    db.runSync("INSERT INTO pending_crm_stages (lead_id, status, lost_reason) SELECT lead_id, status, lost_reason FROM pending_crm_stages_old");
    db.runSync("DROP TABLE pending_crm_stages_old");
  } else if (stageCols.length === 0) {
    db.runSync(
      "CREATE TABLE IF NOT EXISTS pending_crm_stages (id INTEGER PRIMARY KEY AUTOINCREMENT, lead_id INTEGER, status TEXT, lost_reason TEXT)"
    );
  }
  db.runSync(
    "CREATE TABLE IF NOT EXISTS pending_crm_activities (" +
      "client_ref TEXT PRIMARY KEY, lead_id INTEGER, kind TEXT, body TEXT, created_at TEXT)"
  );
}

export function upsertLeads(rows: any[]) {
  for (const l of rows) {
    db.runSync(
      "INSERT OR REPLACE INTO crm_leads (id, code, name, company_name, phone, address, source, status, expected_value, next_follow_up_at, notes, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
      [l.id, l.code, l.name, l.company_name ?? null, l.phone ?? null, l.address ?? null, l.source ?? null, l.status, String(l.expected_value ?? "0"), l.next_follow_up_at ?? null, l.notes ?? null, l.updated_at]
    );
  }
}

export function listLeads(term: string): any[] {
  const q = term.trim();
  if (!q) return db.getAllSync("SELECT * FROM crm_leads ORDER BY id DESC");
  return db.getAllSync("SELECT * FROM crm_leads WHERE name LIKE ? OR company_name LIKE ? OR phone LIKE ? ORDER BY id DESC", [`%${q}%`, `%${q}%`, `%${q}%`]);
}

export function getLead(id: number): any | null {
  return db.getFirstSync("SELECT * FROM crm_leads WHERE id = ?", [id]) ?? null;
}

export function updateLeadLocalStatus(id: number, status: string, lostReason?: string | null) {
  db.runSync("UPDATE crm_leads SET status = ? WHERE id = ?", [status, id]);
}

export function queueCrmActivity(clientRef: string, leadId: number, kind: string, body: string) {
  db.runSync(
    "INSERT OR REPLACE INTO pending_crm_activities (client_ref, lead_id, kind, body, created_at) VALUES (?,?,?,?,?)",
    [clientRef, leadId, kind, body, new Date().toISOString()]
  );
}

export function listPendingCrmActivities(): { client_ref: string; lead_id: number; kind: string; body: string; created_at: string }[] {
  return db.getAllSync("SELECT client_ref, lead_id, kind, body, created_at FROM pending_crm_activities ORDER BY created_at");
}

export function removePendingCrmActivity(clientRef: string) {
  db.runSync("DELETE FROM pending_crm_activities WHERE client_ref = ?", [clientRef]);
}

export function queueCrmStage(leadId: number, status: string, lostReason?: string | null) {
  db.runSync("INSERT OR REPLACE INTO pending_crm_stages (lead_id, status, lost_reason) VALUES (?,?,?)", [leadId, status, lostReason ?? null]);
}

export function listPendingCrmStages(): { id: number; lead_id: number; status: string; lost_reason: string | null }[] {
  return db.getAllSync("SELECT id, lead_id, status, lost_reason FROM pending_crm_stages ORDER BY id");
}

export function removePendingCrmStage(id: number) {
  db.runSync("DELETE FROM pending_crm_stages WHERE id = ?", [id]);
}

export function countPendingCrm(): number {
  const a = (db.getFirstSync("SELECT COUNT(*) c FROM pending_crm_activities") as any)?.c ?? 0;
  const s = (db.getFirstSync("SELECT COUNT(*) c FROM pending_crm_stages") as any)?.c ?? 0;
  return a + s;
}
