export interface WatchlistItem {
  id?: number;
  code: string;
  name: string | null;
  createdAt?: string | null;
  created_at?: string | null;
}

function resolveApiBase(): string {
  const configured = import.meta.env.VITE_API_URL?.replace(/\/$/, "");
  if (!configured) return "/api";
  return configured.endsWith("/api") ? configured : `${configured}/api`;
}

const API_BASE = resolveApiBase();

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

function normalizeItem(item: WatchlistItem): WatchlistItem {
  return {
    id: item.id,
    code: item.code,
    name: item.name ?? null,
    createdAt: item.createdAt ?? item.created_at ?? null,
  };
}

export async function fetchWatchlist(): Promise<WatchlistItem[]> {
  const response = await fetch(`${API_BASE}/watchlist`, {
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw new Error(await parseError(response));
  }
  const data = await parseJsonResponse<{ items: WatchlistItem[] }>(response);
  return data.items.map(normalizeItem);
}

export async function createWatchlistItem(
  code: string,
  name?: string,
): Promise<WatchlistItem> {
  const response = await fetch(`${API_BASE}/watchlist`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify({
      code,
      name: name?.trim() ? name.trim() : undefined,
    }),
  });
  if (!response.ok) {
    throw new Error(await parseError(response));
  }
  return normalizeItem(await parseJsonResponse<WatchlistItem>(response));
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
