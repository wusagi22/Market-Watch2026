import {
  jsonResponse,
  optionsResponse,
  triggerPatternSearch,
  type GitHubEnv,
  type PatternSearchParams,
} from "../../_shared/github-actions";

export const onRequestOptions = optionsResponse;

interface PatternTriggerBody {
  symbol?: string;
  queryStart?: string;
  queryEnd?: string;
  name?: string;
  transform?: string;
  historyYears?: number;
  topK?: number;
  ref?: string;
}

export const onRequestPost: PagesFunction<GitHubEnv> = async (context) => {
  try {
    let body: PatternTriggerBody = {};
    try {
      body = (await context.request.json()) as PatternTriggerBody;
    } catch {
      throw new Error("Request body 須為 JSON");
    }

    const params: PatternSearchParams = {
      symbol: body.symbol ?? "",
      queryStart: body.queryStart ?? "",
      queryEnd: body.queryEnd ?? "",
      name: body.name,
      transform: body.transform,
      historyYears: body.historyYears,
      topK: body.topK,
      ref: body.ref,
    };

    const result = await triggerPatternSearch(context.env, params);
    return jsonResponse(result);
  } catch (error) {
    return jsonResponse(
      {
        error:
          error instanceof Error ? error.message : "無法觸發型態搜尋 workflow",
      },
      500,
    );
  }
};
