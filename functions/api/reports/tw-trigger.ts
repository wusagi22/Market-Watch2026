import { jsonResponse, optionsResponse, triggerWorkflow, type GitHubEnv } from "../../_shared/github-actions";

export const onRequestOptions = optionsResponse;

export const onRequestPost: PagesFunction<GitHubEnv> = async (context) => {
  try {
    const result = await triggerWorkflow(context.env, "tw-semis.yml", { commit_report: "true" },
      "已觸發台股更新，約 2–4 分鐘後完成並自動部署。");
    return jsonResponse(result);
  } catch (error) {
    return jsonResponse({ error: error instanceof Error ? error.message : "無法觸發台股 workflow" }, 500);
  }
};
