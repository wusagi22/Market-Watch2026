# GitHub Actions

## Workflows

| Workflow | 觸發 | 用途 |
| :--- | :--- | :--- |
| [`run-report.yml`](./run-report.yml) | **手動 Run workflow** | 立即產生 ETF 風險報告與市場情緒報告 |
| [`daily_brief.yml`](./daily_brief.yml) | 每天 UTC 00:00、手動 | 每日自動排程，邏輯與 `run-report.yml` 相同 |
| [`report-pipeline.yml`](./report-pipeline.yml) | 被其他 workflow 呼叫 | 共用報告產生步驟 |
| [`deploy-pages.yml`](./deploy-pages.yml) | push 至 `main`（`docs/` 變更）、手動 | 部署 GitHub Pages 管理介面 |

## 監測名單 (Watch List)

報告 pipeline 會優先從 **Neon `watchlist` 資料表**（`DATABASE_URL` secret）同步名單，再寫回 [`etf-monitor/data/watchlist.json`](../../etf-monitor/data/watchlist.json)。

1. 在 UI（`/watchlist`）用 **新增觀察股** 新增或刪除標的（寫入 Neon）
2. 點 **更新風險數據**（或等每日排程）
3. workflow 會把 Neon 名單同步到 JSON，再產生風險報告

若 Neon 連線失敗，會回退讀取本地 `watchlist.json`。名單為空或格式錯誤時，workflow 會在分析前失敗。

## FinGPT / OpenRouter（市場情緒）

`market_buzz.py` 可選用 OpenRouter（FinGPT 指令風格）。在 repo 設定：

1. [Settings → Secrets and variables → Actions](https://github.com/wusagi22/Market-Watch2026/settings/secrets/actions)
2. 新增 secret：`OPENROUTER_API_KEY`（從 https://openrouter.ai/keys 取得）
3. （可選）Variables 新增 `FINGPT_MODEL`，例如 `openai/gpt-4o-mini`

未設定 key 時會自動退回 VADER，不影響整條 pipeline。

## 手動執行報告

1. 前往 GitHub **Actions**
2. 選 **Run ETF Report** → **Run workflow**（branch: `main`）
3. 等待完成；報告會 commit 回 `main` 並觸發 Pages 部署

**注意：** 請用 **Run workflow** 建立新 run，不要 **Re-run** 舊的 failed job——Re-run 會沿用觸發當時的 commit 與舊版 workflow，push 修正可能不會生效。
2. 選 **Run ETF Report**
3. 點 **Run workflow**
4. 選分支（通常為 `main`）
5. 決定是否勾選 **Commit and push updated report files**
6. 點綠色 **Run workflow** 按鈕

排程 workflow **Daily ETF Risk Brief** 也可從 Actions 頁手動觸發，效果相同。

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
