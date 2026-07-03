import {
  jsonResponse,
  optionsResponse,
  removeWatchlistItem,
  type Env,
} from "../../_shared/watchlist";

export const onRequestOptions = optionsResponse;

export const onRequestDelete: PagesFunction<Env> = async (context) => {
  try {
    const rawCode = context.params.code;
    const code = decodeURIComponent(Array.isArray(rawCode) ? rawCode[0] : rawCode ?? "");
    await removeWatchlistItem(context.env, code);
    return new Response(null, { status: 204 });
  } catch (error) {
    const message =
      error instanceof Error ? error.message : "無法刪除監測標的";
    const status = message.startsWith("找不到") ? 404 : 400;
    return jsonResponse({ error: message }, status);
  }
};
