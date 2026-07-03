import { neon } from "@neondatabase/serverless";

export interface WatchlistItem {
  id: number;
  code: string;
  name: string | null;
  created_at: string | null;
}

export interface Env {
  DATABASE_URL: string;
}

const corsHeaders = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

export function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json",
      ...corsHeaders,
    },
  });
}

export function optionsResponse(): Response {
  return new Response(null, { headers: corsHeaders });
}

export function getSql(env: Env) {
  if (!env.DATABASE_URL) {
    throw new Error("DATABASE_URL 未設定");
  }
  return neon(env.DATABASE_URL);
}

export function normalizeCode(code: string): string {
  return code.trim().toUpperCase();
}

export function normalizeName(name?: string | null): string | null {
  const trimmed = name?.trim();
  return trimmed ? trimmed : null;
}

export async function listWatchlist(env: Env): Promise<WatchlistItem[]> {
  const sql = getSql(env);
  return sql`
    SELECT id, code, name, created_at
    FROM watchlist
    ORDER BY id ASC
  `;
}

export async function createWatchlistItem(
  env: Env,
  code: string,
  name?: string | null,
): Promise<WatchlistItem> {
  const normalizedCode = normalizeCode(code);
  const normalizedName = normalizeName(name);

  if (!normalizedCode) {
    throw new Error("代碼為必填欄位");
  }

  const sql = getSql(env);
  const rows = await sql`
    INSERT INTO watchlist (code, name)
    VALUES (${normalizedCode}, ${normalizedName})
    ON CONFLICT (code) DO NOTHING
    RETURNING id, code, name, created_at
  `;

  if (rows.length === 0) {
    throw new Error(`代碼 ${normalizedCode} 已存在`);
  }

  return rows[0] as WatchlistItem;
}

export async function removeWatchlistItem(
  env: Env,
  code: string,
): Promise<void> {
  const normalizedCode = normalizeCode(code);
  if (!normalizedCode) {
    throw new Error("代碼為必填欄位");
  }

  const sql = getSql(env);
  const rows = await sql`
    DELETE FROM watchlist
    WHERE code = ${normalizedCode}
    RETURNING code
  `;

  if (rows.length === 0) {
    throw new Error(`找不到代碼 ${normalizedCode}`);
  }
}
