export interface WatchlistItem {
  code: string;
  name: string;
}

// Cloudflare Pages 同網域走 /api；本地 dev 可設 VITE_API_URL
const API_BASE =
  import.meta.env.VITE_API_URL?.replace(/\/$/, "") ?? "/api";

async function parseJsonResponse<T>(response: Response): Promise<T> {
  const contentType = response.headers.get("content-type") ?? "";
  if (!contentType.includes("application/json")) {
    const preview = (await response.text()).slice(0, 80);
    throw new Error(
      `API 回傳非 JSON（可能打到靜態 404 HTML）。Content: ${preview}`,
    );
  }
  return (await response.json()) as T;
}

async function parseError(response: Response): Promise<string> {
  try {
    const data = await parseJsonResponse<{ error?: string }>(response);
    return data.error ?? `HTTP ${response.status}`;
  } catch {
    return `HTTP ${response.status}`;
  }
}

export async function fetchWatchlist(): Promise<WatchlistItem[]> {
  const response = await fetch(`${API_BASE}/watchlist`, {
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw new Error(await parseError(response));
  }
  const data = await parseJsonResponse<{ items: WatchlistItem[] }>(response);
  return data.items;
}

export async function createWatchlistItem(
  code: string,
  name: string,
): Promise<WatchlistItem> {
  const response = await fetch(`${API_BASE}/watchlist`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify({ code, name }),
  });
  if (!response.ok) {
    throw new Error(await parseError(response));
  }
  const data = await parseJsonResponse<{ item: WatchlistItem }>(response);
  return data.item;
}

export async function removeWatchlistItem(code: string): Promise<void> {
  const response = await fetch(
    `${API_BASE}/watchlist/${encodeURIComponent(code)}`,
    {
      method: "DELETE",
      headers: { Accept: "application/json" },
    },
  );
  if (!response.ok) {
    throw new Error(await parseError(response));
  }
}
