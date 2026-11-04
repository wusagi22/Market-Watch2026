# 台指期回測（TX Backtest）

2024-01-02～2026-11-03、684 個交易日的台指期策略回測，附權益曲線、最大回撤、勝率、獲利因子、年化 Sharpe，
以及專門處理到期結算與連續合約拼接的轉倉模組。儀表板見 `docs/tx-backtest-dashboard.html`（繁體中文）。

## 定位

純研究。不是交易建議，沒有接台積電 2,300 分批規則、沒有接任何部位、也不構成交易決策。

## 策略

- **基準長期持有**：持有連續 TX 契約，每日損益＝持有契約收盤對收盤的點數變化。不計每日交易成本；轉倉成本忽略。
- **缺口順勢（研究用）**：用 ADR＋夜盤 OLS 模型（只用 2021–2023 年配適，對 2024–2026 年是樣本外）預測加權缺口，
  預估缺口 > 0 就在日盤開盤做多、收盤出場；< 0 就開盤放空、收盤回補；等於 0 空手。每趟成本 1 點。
- **缺口逆勢（研究用）**：與缺口順勢反向，持有區間與成本相同。

## 假設

- 每點 NT$200；每口名目本金 NT$200,000（Sharpe 與回撤 % 的分母）；日內策略每趟成本 1 點（手續費＋滑價）。
- Sharpe：每日報酬＝每日損益（NT$）／NT$200,000，年化 × √252。
- 只有日資料（沒有盤中成交、沒有買賣價差、沒有超過假設 1 點的滑價）；沒有模擬追繳保證金、沒有假設成本以外的稅費。

## 轉倉規則（`rollover.py`）

- 近月＝當天有正常收盤價的最小 6 位數月到期契約；價差契約（非 6 位數代碼）排除。
- 到期日當天到期契約還在交易，持有到收盤；轉倉在下一個交易日。本區間共 35 次轉倉。
- 每天的報酬與點數損益一律在同一契約內計算；持有新契約的第一天，基期用新契約自己的前一日收盤，
  價差永遠不會被相減，權益曲線不會出現轉倉跳空。
- 期交所檔案裡到期契約的 `settlement` 欄位在到期日當天是 0.0（本區間 34 個到期日全部驗證過），
  因此永遠不用結算價算報酬，只用實際成交收盤價。
- 轉倉日期跟著資料走：2026 年 2 月在 2026-02-24 才轉倉（202602 最後交易日 2026-02-23，春節休市週）。

## 如何重跑

1. `data/tx_daily.csv`：期交所每日交易行情表（日盤）的 TX 列，2023-01-03～2026-11-03。
   本檔案已隨分支附上；原始檔案來自期交所下載頁與開放資料端點。
2. `python rollover.py` → 產生 `data/continuous.csv`（連續合約）。
3. 先到 `etf-monitor/gap_validation/` 跑 `validate_night.py`，產生 `data/aligned_dataset_night.csv`
   （依該模組設計，aligned 檔不進 repo，要先產生）。
4. `python backtest.py` → 產生 `data/equity_curves.csv`、`data/backtest_results.json`。
5. `python build_dashboard_zh.py` → 重新產生 `docs/tx-backtest-dashboard.html`。

## 檔案

- `docs/tx-backtest-dashboard.html`：儀表板（已建好的輸出）。
- `rollover.py`、`backtest.py`、`build_dashboard_zh.py`：引擎。
- `data/tx_daily.csv`、`data/continuous.csv`、`data/equity_curves.csv`、`data/backtest_results.json`：資料與結果。
