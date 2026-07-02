# GitHub Actions

## Workflows

| Workflow | 觸發 | 用途 |
| :--- | :--- | :--- |
| [`run-report.yml`](./run-report.yml) | **手動 Run workflow** | 立即產生 ETF 風險報告與市場情緒報告 |
| [`daily_brief.yml`](./daily_brief.yml) | 每天 UTC 00:00、手動 | 每日自動排程，邏輯與 `run-report.yml` 相同 |
| [`report-pipeline.yml`](./report-pipeline.yml) | 被其他 workflow 呼叫 | 共用報告產生步驟 |
| [`ci.yml`](./ci.yml) | push / PR 至 `main` | 驗證 Neon watchlist 與 Python 腳本 |

## 監測名單 (Watch List)

報告 workflow 與 UI/API 共用 **Neon PostgreSQL** 的 `watchlist` 資料表。

1. 在 Cloudflare Pages UI 新增或刪除標的
2. GitHub Actions 執行時透過 `DATABASE_URL` 讀取同一份名單
3. 報告更新後 commit `README.md` 與 `etf-monitor/*.md`

## 必要 Secrets / Variables

| 名稱 | 位置 | 用途 |
| :--- | :--- | :--- |
| `DATABASE_URL` | GitHub Secrets | Python 報告流程 + CI 驗證連線 Neon |
| `WATCHLIST_UI_URL` | GitHub Variables | 根目錄 README 的管理介面連結 |

## 手動執行報告

1. 前往 GitHub **Actions**
2. 選 **Run ETF Report**
3. 點 **Run workflow**
4. 選分支 `main`
5. 決定是否 commit 報告
6. 執行
