import { Router, type IRouter } from "express";

const router: IRouter = Router();

router.post("/reports/trigger", async (_req, res) => {
  try {
    const token = process.env.REPORT_TRIGGER_TOKEN?.trim();
    if (!token) {
      res.status(500).json({
        error: "REPORT_TRIGGER_TOKEN 未設定（請在 .env 新增）",
      });
      return;
    }

    const repo = process.env.GITHUB_REPO?.trim() || "wusagi22/Market-Watch2026";
    const [owner, repoName] = repo.split("/");
    if (!owner || !repoName) {
      res.status(500).json({ error: "GITHUB_REPO 格式錯誤，應為 owner/repo" });
      return;
    }

    const response = await fetch(
      `https://api.github.com/repos/${owner}/${repoName}/actions/workflows/run-report.yml/dispatches`,
      {
        method: "POST",
        headers: {
          Authorization: `Bearer ${token}`,
          Accept: "application/vnd.github+json",
          "Content-Type": "application/json",
          "X-GitHub-Api-Version": "2022-11-28",
          "User-Agent": "Market-Watch2026-API-Server",
        },
        body: JSON.stringify({
          ref: "main",
          inputs: {
            commit_reports: "true",
          },
        }),
      },
    );

    if (!response.ok) {
      const detail = await response.text();
      res.status(500).json({
        error: `GitHub Actions 觸發失敗 (${response.status}): ${detail}`,
      });
      return;
    }

    res.json({
      ok: true,
      message: "已觸發 ETF 風險報告 workflow，約 2–5 分鐘後完成。",
      actionsUrl: `https://github.com/${owner}/${repoName}/actions/workflows/run-report.yml`,
    });
  } catch (error) {
    res.status(500).json({
      error:
        error instanceof Error
          ? error.message
          : "無法觸發風險報告 workflow",
    });
  }
});

export default router;
