import { asc, eq } from "drizzle-orm";
import { db, watchlistTable } from "@workspace/db";

export interface WatchlistItem {
  code: string;
  name: string;
}

function normalizeCode(code: string): string {
  return code.trim().toUpperCase();
}

function normalizeName(name: string): string {
  return name.trim();
}

export async function listWatchlistItems(): Promise<WatchlistItem[]> {
  const rows = await db
    .select({
      code: watchlistTable.code,
      name: watchlistTable.name,
    })
    .from(watchlistTable)
    .orderBy(asc(watchlistTable.id));

  return rows;
}

export async function addWatchlistItem(
  code: string,
  name: string,
): Promise<WatchlistItem> {
  const normalizedCode = normalizeCode(code);
  const normalizedName = normalizeName(name);

  if (!normalizedCode) {
    throw new WatchlistValidationError("代碼為必填欄位");
  }
  if (!normalizedName) {
    throw new WatchlistValidationError("名稱為必填欄位");
  }

  const existing = await db
    .select({ code: watchlistTable.code })
    .from(watchlistTable)
    .where(eq(watchlistTable.code, normalizedCode))
    .limit(1);

  if (existing.length > 0) {
    throw new WatchlistValidationError(`代碼 ${normalizedCode} 已存在`);
  }

  const [item] = await db
    .insert(watchlistTable)
    .values({
      code: normalizedCode,
      name: normalizedName,
    })
    .returning({
      code: watchlistTable.code,
      name: watchlistTable.name,
    });

  if (!item) {
    throw new Error("無法新增監測標的");
  }

  return item;
}

export async function deleteWatchlistItem(code: string): Promise<void> {
  const normalizedCode = normalizeCode(code);
  if (!normalizedCode) {
    throw new WatchlistValidationError("代碼為必填欄位");
  }

  const deleted = await db
    .delete(watchlistTable)
    .where(eq(watchlistTable.code, normalizedCode))
    .returning({ code: watchlistTable.code });

  if (deleted.length === 0) {
    throw new WatchlistNotFoundError(`找不到代碼 ${normalizedCode}`);
  }
}

export class WatchlistValidationError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "WatchlistValidationError";
  }
}

export class WatchlistNotFoundError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "WatchlistNotFoundError";
  }
}
