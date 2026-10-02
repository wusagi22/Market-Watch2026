# price_action.py — Al Brooks 價格行為 + 右側確認進場濾網

參考 [AxisJu/price-action-skills](https://github.com/AxisJu/price-action-skills) 的概念，在 `etf-monitor/` 重新實作（未複製其程式碼）。

## 1. 原專案檢視（commit `ca6fab0`）

| 項目 | 狀況 | 影響 |
|---|---|---|
| 擺盪點 `find_swing_points` | 用到 i 之後 3 根的高低點，但直接標在第 i 根 | **未來函數**：回測／即時訊號會提早 3 根看到頂底 |
| 楔形 `detect_wedges` | 任意 3 個遞降擺盪低點、40 根內即成立；無趨勢前提、無中間高點檢查；觸發日標在第 3 個低點本身 | 同上的未來函數；重疊視窗大量重複 |
| H1/H2 計數 | 收盤一跌破 EMA20 就清零 | Brooks 最常見的 H2 正是回檔測 EMA，這些會被漏掉 |
| 趨勢棒 | 註解寫 50%/30%，程式用 45%/25%；沒看收盤位置 | 收在中間的長實體棒也算強勢棒 |
| 市場週期 | 只數近 15 根有幾根在 EMA 上 | README 說能分 Spike/Channel/TR，實際沒有 Spike 判斷 |
| 雙重頂底、突破回測、MTR | **沒有實作** | README/SKILL 有提到但程式碼裡沒有 |
| 資料來源 | 只有東方財富 A 股 API（README 說支援 AAPL/QQQ，實際不支援） | 與本專案無關，改用 FinMind／yfinance 的 DataFrame |
| 授權 | README 寫 MIT，但 repo 沒有 LICENSE 檔 | 所以這裡是概念重寫，不是移植程式碼 |

## 2. Brooks 概念 → 程式規則

所有判斷只用到「當根收完為止」的資料；擺盪點（左右各 2 根）要等右側 2 根收完才算成立。

| 概念 | 規則 |
|---|---|
| 強勢趨勢棒 | 實體 ≥ 50% 全長，且收盤在區間上 25%（空方：下 25%） |
| Doji | 實體 < 30% |
| Spike | 近 3 根中 ≥ 2 根同向強勢棒，且 3 根淨移動 ≥ 2 ATR |
| Channel | 近 20 根 ≥ 70% 收在 EMA20 之上，且 EMA 斜率 > 0.05 ATR/根 |
| 趨勢方向 | Spike 或 Channel 給方向，消失後沿用 10 根（回檔期間不歸零） |
| H1/H2（L1/L2） | 多頭中出現較低高點 = 回檔開始；之後某根高點越過前一根 = H1，再一次 = H2；創新高重置 |
| 雙重底／頂 | 兩個擺盪低點差 ≤ 0.5 ATR、相隔 ≥ 5 根、中間反彈 ≥ 1 ATR；目標 = 頸線 + 型態高度 |
| 楔形 | 三推創新低（高），40 根內，中間兩個反彈高點也遞降，且期間曾為空頭（多頭）趨勢；目標 = 楔形起點 |
| 突破回測 BO-PB | 強勢多方棒收盤站上前 20 根最高；之後 10 根內回檔不跌破突破點 0.5 ATR，出現回檔後的觸價 |
| MTR 主要趨勢反轉 | 空頭趨勢低點 → 反彈收盤站上前一個下降高點且站上 EMA（趨勢線被破）→ 回測形成更高低點或差不多的低點 |

## 3. 右側確認進場濾網

型態只代表「在對的位置」；進場一律要過這四關：

1. **訊號棒**（觸價前一根）：收盤在區間上 40% 以上（空方相反）；長度不超過近 20 根均幅 2.5 倍（避開高潮棒）。
2. **觸價**：下一根高點越過訊號棒高點（buy stop）。跳空開高就以開盤價成交。
3. **脈絡否決**：不在反向 Spike 中進場；趨勢中逆勢的 DB/DT/楔形預設不做（Brooks：趨勢中第一次反轉多半失敗），只保留 MTR。`allow_counter=True` 可放寬。
4. **風險上限**：進場到停損 ≤ 2.5 ATR。停損：H/L 計數用訊號棒另一端，型態用型態極值。

輸出欄位 `signal_quality`（0–3：收盤位置、K 棒方向、長度正常）與 `close_confirm`（觸價棒收盤也站穩訊號棒高點），可當更嚴格的二次濾網。

**注意：** `close_confirm` 要等觸價棒收完才知道，所以用它篩選時只能以**收盤價**進場（`evaluate(close_confirm=True)` 會自動改用收盤價）。若仍用觸價價格進場、事後再用收盤篩選，就是未來函數——在無優勢的隨機漫步上會憑空變出 +0.26R（t=4.4），`test_no_edge_on_random_walk` 專門擋這個。

## 4. 用法

```bash
cd etf-monitor
python price_action.py --stock 2330              # 日 K；--freq weekly / monthly
python -m pytest test_price_action.py
```

```python
from price_action import analyze, evaluate, snapshot
res = analyze(df)                        # df: open/high/low/close，index 為日期
res["signals"]                           # 每筆進場訊號
snapshot(res)                            # 給報表／前端：目前脈絡、等待中的型態、最近訊號
evaluate(res, close_confirm=True)        # R 倍數統計（保守撮合）
```

`test_price_action.py` 的 `test_no_lookahead_signals_identical_on_prefix` 是核心保證：把資料截斷後重跑，截斷點之前的訊號、型態、特徵必須完全一樣。

## 5. 回測

長期回測見 `backtest/price_action_bt.py`（2010 起、美／台／星 38 檔、扣成本、對照隨機進場），由 `.github/workflows/price-action-bt.yml` 在 GitHub 上跑，結果寫入 `PRICE_ACTION_BT.md`。

先前用 9 檔、130 根日 K 算出的「收盤確認後 +0.50R」含有上述未來函數，已作廢。
