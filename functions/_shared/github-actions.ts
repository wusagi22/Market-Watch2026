export interface GitHubEnv {
  REPORT_TRIGGER_TOKEN?: string;
  GITHUB_REPO?: string;
}

const corsHeaders = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

export function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json",
      ...corsHeaders,
    },
  });
}

export function optionsResponse(): Response {
  return new Response(null, { headers: corsHeaders });
}

export async function triggerEtfReport(env: GitHubEnv) {
  return triggerWorkflow(env, "run-report.yml", { commit_reports: "true" },
    "已觸發 ETF 風險報告 workflow，約 2–5 分鐘後完成。");
}

export async function triggerWorkflow(
  env: GitHubEnv,
  workflowFile: string,
  inputs: Record<string, string>,
  successMessage: string,
) {
  const token = env.REPORT_TRIGGER_TOKEN?.trim();
  if (!token) {
    const keys = Object.keys(env).filter((key) => key !== "REPORT_TRIGGER_TOKEN");
    throw new Error(
      `REPORT_TRIGGER_TOKEN 未設定。請在 GitHub Secrets 新增 REPORT_TRIGGER_TOKEN（GitHub PAT），重新部署後會自動同步到 Cloudflare。目前可用 env：${keys.join(", ") || "（無）"}`,
    );
  }

  const repo = env.GITHUB_REPO?.trim() || "wusagi22/Market-Watch2026";
  const [owner, repoName] = repo.split("/");
  if (!owner || !repoName) {
    throw new Error("GITHUB_REPO 格式錯誤，應為 owner/repo");
  }

  const response = await fetch(
    `https://api.github.com/repos/${owner}/${repoName}/actions/workflows/${workflowFile}/dispatches`,
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: "application/vnd.github+json",
        "Content-Type": "application/json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "Market-Watch2026-Cloudflare-Pages",
      },
      body: JSON.stringify({
        ref: "main",
        inputs,
      }),
    },
  );

  if (!response.ok) {
    const detail = await response.text();
    throw new Error(`GitHub Actions 觸發失敗 (${response.status}): ${detail}`);
  }

  return {
    ok: true,
    message: successMessage,
    actionsUrl: `https://github.com/${owner}/${repoName}/actions/workflows/${workflowFile}`,
  };
}
