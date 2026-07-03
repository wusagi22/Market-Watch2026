import {
  createWatchlistItem,
  jsonResponse,
  listWatchlist,
  optionsResponse,
  type Env,
} from "../_shared/watchlist";

export const onRequestOptions = optionsResponse;

export const onRequestGet: PagesFunction<Env> = async (context) => {
  try {
    const items = await listWatchlist(context.env);
    return jsonResponse({ items });
  } catch (error) {
    return jsonResponse(
      {
        error:
          error instanceof Error ? error.message : "無法讀取 Neon 監測名單",
      },
      500,
    );
  }
};

export const onRequestPost: PagesFunction<Env> = async (context) => {
  try {
    const body = (await context.request.json()) as {
      code?: string;
      name?: string;
    };
    const item = await createWatchlistItem(
      context.env,
      body.code ?? "",
      body.name,
    );
    return jsonResponse(item, 201);
  } catch (error) {
    const message =
      error instanceof Error ? error.message : "無法新增監測標的";
    const status =
      message.includes("已存在") || message.includes("必填") ? 400 : 500;
    return jsonResponse({ error: message }, status);
  }
};
