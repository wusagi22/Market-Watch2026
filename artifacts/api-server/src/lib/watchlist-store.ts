import { asc, eq } from "drizzle-orm";
import { db, watchlistTable } from "@workspace/db";

export interface WatchlistItem {
  id: number;
  code: string;
  name: string | null;
  createdAt: Date | null;
}

function normalizeCode(code: string): string {
  return code.trim().toUpperCase();
}

function normalizeName(name?: string | null): string | null {
  const trimmed = name?.trim();
  return trimmed ? trimmed : null;
}

export async function listWatchlistItems(): Promise<WatchlistItem[]> {
  return db
    .select({
      id: watchlistTable.id,
      code: watchlistTable.code,
      name: watchlistTable.name,
      createdAt: watchlistTable.createdAt,
    })
    .from(watchlistTable)
    .orderBy(asc(watchlistTable.id));
}

export async function addWatchlistItem(
  code: string,
  name?: string | null,
): Promise<WatchlistItem> {
  const normalizedCode = normalizeCode(code);
  const normalizedName = normalizeName(name);

  if (!normalizedCode) {
    throw new WatchlistValidationError("代碼為必填欄位");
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
    .values({ code: normalizedCode, name: normalizedName })
    .returning({
      id: watchlistTable.id,
      code: watchlistTable.code,
      name: watchlistTable.name,
      createdAt: watchlistTable.createdAt,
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
