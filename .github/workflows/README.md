# GitHub Actions

## Workflows

| Workflow | 觸發 | 用途 |
| :--- | :--- | :--- |
| [`daily_brief.yml`](./daily_brief.yml) | 每天 UTC 00:00、手動 | 執行市場情緒與 ETF 風險分析，更新報告並 push |
| [`ci.yml`](./ci.yml) | push / PR 至 `main` | 驗證 `watchlist.json` 與 Python 腳本可編譯 |

## 監測名單 (Watch List)

每日排程會讀取 [`etf-monitor/data/watchlist.json`](../../etf-monitor/data/watchlist.json)。

1. 在本機 UI（`/watchlist`）新增或刪除標的
2. 點 **一鍵 Commit watchlist.json**
3. `git push` 到 `main` 後，下次排程就會使用新名單

若 `watchlist.json` 為空或格式錯誤，workflow 會在分析前失敗。

## 報告輸出

排程成功後會 commit 以下檔案：

- `README.md`
- `etf-monitor/README.md`
- `etf-monitor/MARKET_BUZZ.md`
