import fs from "fs/promises";
import path from "path";
import { fileURLToPath } from "url";

export interface WatchlistItem {
  symbol: string;
  name: string;
}

interface WatchlistFile {
  version: number;
  items: WatchlistItem[];
}

const WATCHLIST_PATH = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "../../../../etf-monitor/data/watchlist.json",
);

function normalizeSymbol(symbol: string): string {
  return symbol.trim().toUpperCase();
}

function normalizeName(name: string): string {
  return name.trim();
}

async function readFile(): Promise<WatchlistFile> {
  try {
    const raw = await fs.readFile(WATCHLIST_PATH, "utf-8");
    const parsed = JSON.parse(raw) as WatchlistFile;
    return {
      version: parsed.version ?? 1,
      items: Array.isArray(parsed.items) ? parsed.items : [],
    };
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") {
      return { version: 1, items: [] };
    }
    throw error;
  }
}

async function writeFile(data: WatchlistFile): Promise<void> {
  await fs.mkdir(path.dirname(WATCHLIST_PATH), { recursive: true });
  const tempPath = `${WATCHLIST_PATH}.tmp`;
  await fs.writeFile(tempPath, `${JSON.stringify(data, null, 2)}\n`, "utf-8");
  await fs.rename(tempPath, WATCHLIST_PATH);
}

export async function listWatchlistItems(): Promise<WatchlistItem[]> {
  const data = await readFile();
  const seen = new Set<string>();
  const items: WatchlistItem[] = [];

  for (const item of data.items) {
    const symbol = normalizeSymbol(item.symbol ?? "");
    const name = normalizeName(item.name ?? "");
    if (!symbol || !name || seen.has(symbol)) {
      continue;
    }
    seen.add(symbol);
    items.push({ symbol, name });
  }

  return items;
}

export async function addWatchlistItem(
  symbol: string,
  name: string,
): Promise<WatchlistItem> {
  const normalizedSymbol = normalizeSymbol(symbol);
  const normalizedName = normalizeName(name);

  if (!normalizedSymbol) {
    throw new WatchlistValidationError("代碼為必填欄位");
  }
  if (!normalizedName) {
    throw new WatchlistValidationError("名稱為必填欄位");
  }

  const data = await readFile();
  const items = await listWatchlistItems();

  if (items.some((item) => item.symbol === normalizedSymbol)) {
    throw new WatchlistValidationError(`代碼 ${normalizedSymbol} 已存在`);
  }

  const nextItem: WatchlistItem = {
    symbol: normalizedSymbol,
    name: normalizedName,
  };

  await writeFile({
    version: data.version,
    items: [...items, nextItem],
  });

  return nextItem;
}

export async function deleteWatchlistItem(symbol: string): Promise<void> {
  const normalizedSymbol = normalizeSymbol(symbol);
  if (!normalizedSymbol) {
    throw new WatchlistValidationError("代碼為必填欄位");
  }

  const data = await readFile();
  const items = await listWatchlistItems();
  const nextItems = items.filter((item) => item.symbol !== normalizedSymbol);

  if (nextItems.length === items.length) {
    throw new WatchlistNotFoundError(`找不到代碼 ${normalizedSymbol}`);
  }

  await writeFile({
    version: data.version,
    items: nextItems,
  });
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
