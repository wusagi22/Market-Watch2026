import {
  jsonResponse,
  optionsResponse,
  triggerEtfReport,
  type GitHubEnv,
} from "../../_shared/github-actions";

export const onRequestOptions = optionsResponse;

export const onRequestPost: PagesFunction<GitHubEnv> = async (context) => {
  try {
    const result = await triggerEtfReport(context.env);
    return jsonResponse(result);
  } catch (error) {
    return jsonResponse(
      {
        error:
          error instanceof Error ? error.message : "無法觸發風險報告 workflow",
      },
      500,
    );
  }
};
