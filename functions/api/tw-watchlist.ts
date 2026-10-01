import { jsonResponse, optionsResponse } from "../_shared/watchlist";
import { createTwWatchlistItem, listTwWatchlist, MAX_ITEMS, type Env } from "../_shared/tw-watchlist";

export const onRequestOptions = optionsResponse;

export const onRequestGet: PagesFunction<Env> = async (context) => {
  try {
    const items = await listTwWatchlist(context.env);
    return jsonResponse({ items, max: MAX_ITEMS });
  } catch (error) {
    return jsonResponse({ error: error instanceof Error ? error.message : "無法讀取台股觀察名單" }, 500);
  }
};

export const onRequestPost: PagesFunction<Env> = async (context) => {
  try {
    const body = (await context.request.json()) as { code?: string; name?: string };
    const item = await createTwWatchlistItem(context.env, body.code ?? "", body.name);
    return jsonResponse(item, 201);
  } catch (error) {
    const message = error instanceof Error ? error.message : "無法新增";
    const status = /已在名單|必填|格式|找不到|最多/.test(message) ? 400 : 500;
    return jsonResponse({ error: message }, status);
  }
};
