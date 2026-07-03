export interface GitHubEnv {
  REPORT_TRIGGER_TOKEN?: string;
  GITHUB_REPO?: string;
}

export interface PatternSearchParams {
  symbol: string;
  queryStart: string;
  queryEnd: string;
  name?: string;
  transform?: string;
  historyYears?: number;
  topK?: number;
  ref?: string;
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

function resolveRepo(env: GitHubEnv): { owner: string; repoName: string; token: string } {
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

  return { owner, repoName, token };
}

async function dispatchWorkflow(
  env: GitHubEnv,
  workflowFile: string,
  ref: string,
  inputs: Record<string, string | boolean>,
): Promise<{ owner: string; repoName: string }> {
  const { owner, repoName, token } = resolveRepo(env);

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
      body: JSON.stringify({ ref, inputs }),
    },
  );

  if (!response.ok) {
    const detail = await response.text();
    throw new Error(`GitHub Actions 觸發失敗 (${response.status}): ${detail}`);
  }

  return { owner, repoName };
}

export async function triggerEtfReport(env: GitHubEnv) {
  const { owner, repoName } = await dispatchWorkflow(env, "run-report.yml", "main", {
    commit_reports: true,
  });

  return {
    ok: true,
    message: "已觸發 ETF 風險報告 workflow，約 2–5 分鐘後完成。",
    actionsUrl: `https://github.com/${owner}/${repoName}/actions/workflows/run-report.yml`,
  };
}

export async function triggerPatternSearch(env: GitHubEnv, params: PatternSearchParams) {
  const symbol = params.symbol?.trim();
  const queryStart = params.queryStart?.trim();
  const queryEnd = params.queryEnd?.trim();

  if (!symbol) throw new Error("symbol 為必填");
  if (!queryStart || !/^\d{4}-\d{2}-\d{2}$/.test(queryStart)) {
    throw new Error("queryStart 格式須為 YYYY-MM-DD");
  }
  if (!queryEnd || !/^\d{4}-\d{2}-\d{2}$/.test(queryEnd)) {
    throw new Error("queryEnd 格式須為 YYYY-MM-DD");
  }
  if (queryStart > queryEnd) {
    throw new Error("queryStart 不可晚於 queryEnd");
  }

  const transform = params.transform === "price" ? "price" : "returns";
  const historyYears = String(params.historyYears ?? 5);
  const topK = String(params.topK ?? 3);
  const ref = params.ref?.trim() || "main";

  const { owner, repoName } = await dispatchWorkflow(env, "pattern-search.yml", ref, {
    symbol,
    query_start: queryStart,
    query_end: queryEnd,
    name: params.name?.trim() || "",
    transform,
    history_years: historyYears,
    top_k: topK,
    commit_results: true,
  });

  return {
    ok: true,
    message: "已觸發型態搜尋 workflow，約 1–3 分鐘後完成。完成後請重新整理此頁。",
    actionsUrl: `https://github.com/${owner}/${repoName}/actions/workflows/pattern-search.yml`,
    symbol,
    queryStart,
    queryEnd,
    transform,
  };
}
