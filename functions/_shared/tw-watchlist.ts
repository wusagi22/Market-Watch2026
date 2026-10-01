import { neon } from "@neondatabase/serverless";

// 台股觀察名單：與 ETF 的 watchlist 表分開，互不影響
export interface TwWatchlistItem {
  id: number;
  code: string;
  name: string | null;
  created_at: string | null;
}

export interface Env {
  DATABASE_URL: string;
}

// 每檔每次更新約 11 次 FinMind 請求；免費額度 300–600 次/小時，留安全空間
export const MAX_ITEMS = 15;

function getSql(env: Env) {
  if (!env.DATABASE_URL) throw new Error("DATABASE_URL 未設定");
  return neon(env.DATABASE_URL);
}

async function ensureTable(sql: ReturnType<typeof neon>) {
  await sql`
    CREATE TABLE IF NOT EXISTS tw_watchlist (
      id SERIAL PRIMARY KEY,
      code TEXT NOT NULL UNIQUE,
      name TEXT,
      created_at TIMESTAMPTZ DEFAULT NOW()
    )
  `;
  // 名單永遠至少一檔；空的時候放入台積電
  await sql`
    INSERT INTO tw_watchlist (code, name)
    SELECT '2330', '台積電'
    WHERE NOT EXISTS (SELECT 1 FROM tw_watchlist)
  `;
}

export function normalizeTwCode(code: string): string {
  // 接受 "2330"、"2330.TW"、"2330 台積電" 等寫法，只取代號
  return code.trim().toUpperCase().replace(/\.(TW|TWO)$/, "").split(/\s+/)[0] ?? "";
}

/** 向 FinMind 查股票名稱；查不到代表代號不存在。網路失敗時回傳 undefined（不擋新增）。 */
async function lookupName(code: string): Promise<string | null | undefined> {
  try {
    const url = `https://api.finmindtrade.com/api/v4/data?dataset=TaiwanStockInfo&data_id=${encodeURIComponent(code)}`;
    const res = await fetch(url, { headers: { "User-Agent": "Market-Watch2026" } });
    if (!res.ok) return undefined;
    const body = (await res.json()) as { data?: { stock_name?: string }[] };
    const row = body.data?.find((r) => r.stock_name);
    return row?.stock_name ?? null;
  } catch {
    return undefined;
  }
}

export async function listTwWatchlist(env: Env): Promise<TwWatchlistItem[]> {
  const sql = getSql(env);
  await ensureTable(sql);
  return (await sql`
    SELECT id, code, name, created_at FROM tw_watchlist ORDER BY id ASC
  `) as TwWatchlistItem[];
}

export async function createTwWatchlistItem(env: Env, rawCode: string, rawName?: string | null): Promise<TwWatchlistItem> {
  const code = normalizeTwCode(rawCode);
  if (!code) throw new Error("代號為必填欄位");
  if (!/^[0-9]{4,6}[A-Z]?$/.test(code)) throw new Error(`代號格式不正確：${code}（例如 2330、2454、00878）`);

  const sql = getSql(env);
  await ensureTable(sql);
  const [{ count }] = (await sql`SELECT COUNT(*)::int AS count FROM tw_watchlist`) as { count: number }[];
  if (count >= MAX_ITEMS) throw new Error(`最多追蹤 ${MAX_ITEMS} 檔（FinMind 免費流量限制），請先刪除一檔`);

  let name = rawName?.trim() || null;
  const found = await lookupName(code);
  if (found === null) throw new Error(`找不到台股代號 ${code}`);
  if (found) name = found;

  const rows = (await sql`
    INSERT INTO tw_watchlist (code, name) VALUES (${code}, ${name})
    ON CONFLICT (code) DO NOTHING
    RETURNING id, code, name, created_at
  `) as TwWatchlistItem[];
  if (rows.length === 0) throw new Error(`代號 ${code} 已在名單中`);
  return rows[0];
}

export async function removeTwWatchlistItem(env: Env, rawCode: string): Promise<void> {
  const code = normalizeTwCode(rawCode);
  if (!code) throw new Error("代號為必填欄位");
  const sql = getSql(env);
  await ensureTable(sql);
  const [{ count }] = (await sql`SELECT COUNT(*)::int AS count FROM tw_watchlist`) as { count: number }[];
  if (count <= 1) throw new Error("名單至少要保留一檔");
  const rows = await sql`DELETE FROM tw_watchlist WHERE code = ${code} RETURNING code`;
  if (rows.length === 0) throw new Error(`找不到代號 ${code}`);
}
