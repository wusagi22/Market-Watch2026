# GitHub Actions

## Workflows

| Workflow | 觸發 | 用途 |
| :--- | :--- | :--- |
| [`pattern-search.yml`](./pattern-search.yml) | **手動 Run workflow**、UI 觸發 | 型態相似度搜尋（STUMPY MASS） |
| [`run-report.yml`](./run-report.yml) | **手動 Run workflow** | 立即產生 ETF 風險報告與市場情緒報告 |
| [`daily_brief.yml`](./daily_brief.yml) | 每天 UTC 00:00、手動 | 每日自動排程，邏輯與 `run-report.yml` 相同 |
| [`report-pipeline.yml`](./report-pipeline.yml) | 被其他 workflow 呼叫 | 共用報告產生步驟 |
| [`deploy-pages.yml`](./deploy-pages.yml) | push 至 `main`（`docs/` 變更）、手動 | 部署 GitHub Pages 管理介面 |

## 監測名單 (Watch List)

每日排程會讀取 [`etf-monitor/data/watchlist.json`](../../etf-monitor/data/watchlist.json)。

1. 在本機 UI（`/watchlist`）新增或刪除標的
2. 點 **一鍵 Commit watchlist.json**
3. `git push` 到 `main` 後，下次排程就會使用新名單

若 `watchlist.json` 為空或格式錯誤，workflow 會在分析前失敗。

## 手動執行報告

1. 前往 GitHub **Actions**
2. 選 **Run ETF Report**
3. 點 **Run workflow**
4. 選分支（通常為 `main`）
5. 決定是否勾選 **Commit and push updated report files**
6. 點綠色 **Run workflow** 按鈕

排程 workflow **Daily ETF Risk Brief** 也可從 Actions 頁手動觸發，效果相同。

## 型態相似度搜尋

1. 開啟 UI [`/pattern-search.html`](../docs/pattern-search.html) 填寫代碼與 Query 起訖日
2. 點 **搜尋相似型態**（觸發 GitHub Actions）
3. 約 1–3 分鐘後重新整理頁面，讀取 `docs/reports/pattern-matches.json`

測試分支請在 URL 加 `?ref=feature/pattern-search`，或至 Actions 選 **Pattern Search** 手動 Run workflow。

## GitHub Pages 管理介面

報告 workflow 執行後會更新根目錄 `README.md` 的監測名單表格，並同步 `docs/data/watchlist.json`。

Pages 部署後，UI 網址為：

`https://<username>.github.io/Market-Watch2026/`

首次使用請至 **Settings → Pages → Build and deployment → Source** 確認為 **GitHub Actions**。

## 報告輸出

排程成功後會 commit 以下檔案：

- `README.md`
- `etf-monitor/README.md`
- `etf-monitor/MARKET_BUZZ.md`
