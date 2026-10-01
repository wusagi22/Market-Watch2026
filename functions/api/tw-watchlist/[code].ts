import { jsonResponse, optionsResponse } from "../../_shared/watchlist";
import { removeTwWatchlistItem, type Env } from "../../_shared/tw-watchlist";

export const onRequestOptions = optionsResponse;

export const onRequestDelete: PagesFunction<Env> = async (context) => {
  try {
    const raw = context.params.code;
    const code = decodeURIComponent(Array.isArray(raw) ? raw[0] : raw ?? "");
    await removeTwWatchlistItem(context.env, code);
    return new Response(null, { status: 204 });
  } catch (error) {
    const message = error instanceof Error ? error.message : "無法刪除";
    return jsonResponse({ error: message }, message.startsWith("找不到") ? 404 : 400);
  }
};
