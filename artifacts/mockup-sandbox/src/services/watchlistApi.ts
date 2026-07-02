export interface WatchlistItem {
  symbol: string;
  name: string;
}

export interface WatchlistCommitResult {
  committed: boolean;
  commitHash?: string;
  message: string;
}

const API_BASE = "/api";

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
  symbol: string,
  name: string,
): Promise<WatchlistItem> {
  const response = await fetch(`${API_BASE}/watchlist`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ symbol, name }),
  });
  if (!response.ok) {
    throw new Error(await parseError(response));
  }
  const data = (await response.json()) as { item: WatchlistItem };
  return data.item;
}

export async function removeWatchlistItem(symbol: string): Promise<void> {
  const response = await fetch(
    `${API_BASE}/watchlist/${encodeURIComponent(symbol)}`,
    { method: "DELETE" },
  );
  if (!response.ok) {
    throw new Error(await parseError(response));
  }
}

export async function commitWatchlist(): Promise<WatchlistCommitResult> {
  const response = await fetch(`${API_BASE}/watchlist/commit`, {
    method: "POST",
  });
  if (!response.ok) {
    throw new Error(await parseError(response));
  }
  return (await response.json()) as WatchlistCommitResult;
}
