export interface WatchlistItem {
  code: string;
  name: string;
}

const API_BASE = import.meta.env.VITE_API_URL?.replace(/\/$/, "") ?? "/api";

async function parseError(response: Response): Promise<string> {
  try {
    const data = (await response.json()) as { error?: string };
    return data.error ?? `HTTP ${response.status}`;
  } catch {
    return `HTTP ${response.status}`;
  }
}

export async function fetchWatchlist(): Promise<WatchlistItem[]> {
  const response = await fetch(`${API_BASE}/watchlist`);
  if (!response.ok) {
    throw new Error(await parseError(response));
  }
  const data = (await response.json()) as { items: WatchlistItem[] };
  return data.items;
}

export async function createWatchlistItem(
  code: string,
  name: string,
): Promise<WatchlistItem> {
  const response = await fetch(`${API_BASE}/watchlist`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code, name }),
  });
  if (!response.ok) {
    throw new Error(await parseError(response));
  }
  const data = (await response.json()) as { item: WatchlistItem };
  return data.item;
}

export async function removeWatchlistItem(code: string): Promise<void> {
  const response = await fetch(
    `${API_BASE}/watchlist/${encodeURIComponent(code)}`,
    { method: "DELETE" },
  );
  if (!response.ok) {
    throw new Error(await parseError(response));
  }
}
