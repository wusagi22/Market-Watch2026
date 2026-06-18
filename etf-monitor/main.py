#!/usr/bin/env python3
# ============================================================
# main.py — ETF 風險監測主程式
# 執行方式：python main.py
# ============================================================

import datetime
import yfinance as yf
import pandas as pd

from rules import (
    ETF_SYMBOLS,
    DATA_PERIOD_DAYS,
    calc_annualized_volatility,
    calc_drawdown,
    check_trend,
    assess_risk,
    calc_buy_score,
    calc_volume_score, # 新增：匯入價量計算模組
# 新增匯入以下門檻參數
    VOLATILITY_HIGH_THRESHOLD,
    VOLATILITY_MED_THRESHOLD,
    DRAWDOWN_HIGH_THRESHOLD,
    DRAWDOWN_MED_THRESHOLD,
    SCORE_BUY_THRESHOLD,
    SCORE_HOLD_THRESHOLD,
    MA_SHORT,
    MA_LONG,
    MA_LONG_TERM
)
from sentiment import calc_sentiment


def fetch_prices(symbol: str, days: int) -> pd.DataFrame:
    """透過 yfinance 抓取調整後收盤價與成交量"""
    end   = datetime.date.today()
    start = end - datetime.timedelta(days=days)
    ticker = yf.Ticker(symbol)
    df = ticker.history(start=str(start), end=str(end))
    if df.empty:
        return pd.DataFrame()
    # 同時保留收盤價與成交量，並清除缺失值
    return df[["Close", "Volume"]].dropna()


def analyze(symbol: str, description: str = dict) -> dict:
    """對單一 ETF 執行所有風險計算（含情緒分析與價量濾網）"""
    # 1. 接收包含 Close 與 Volume 的 DataFrame
    df_data = fetch_prices(symbol, DATA_PERIOD_DAYS)
    
    if df_data.empty:
        return {
            "symbol":       symbol,
            "info":         info, # 儲存完整的屬性字典
            "description":  description, # ✅ 確保這裡有加上
            "latest_price": "N/A",
            "volatility":   float("nan"),
            "drawdown":     float("nan"),
            "trend_short":  "無法取得資料",
            "trend_long":   "無法取得資料",
            "risk":         "⚠️  無法取得資料",
            "score":        None,
            "vol_analysis": None, 
            "sentiment":    None,
        }

    # 2. 資料分流：獨立抽出收盤價，餵給原有的技術指標函數避免報錯
    prices = df_data["Close"]
    volatility = calc_annualized_volatility(prices)
    drawdown   = calc_drawdown(prices)
    trends     = check_trend(prices)
    risk       = assess_risk(volatility, drawdown)
    base_score = calc_buy_score(prices)
    vol_analysis = calc_volume_score(df_data)
    
    # 3. 執行原有的技術面評分 (只吃價格)
    base_score = calc_buy_score(prices)
    
    # ==========================================
    # 4. 新增區塊：價量濾網計算與總分整合
    # ==========================================
    # 執行價量分析模組，傳入完整的 df_data (含價格與成交量)
    vol_analysis = calc_volume_score(df_data) 
    
    # 動態調整總分：將價量的加扣分整合進原有的五層框架總分中
    if base_score and vol_analysis:
        base_score["total"] += vol_analysis["score"]
        # 建立邊界保護：確保總分不會超過滿分，也不會變成負數
        base_score["total"] = max(0, min(base_score["total"], base_score["max"]))
    # ==========================================

    sentiment  = calc_sentiment(symbol)

    return {
        "symbol":       symbol,
        "info":         info, # 儲存完整的屬性字典
        "description":  description, # ✅ 確保這裡有加上
        "latest_price": round(prices.iloc[-1], 2),
        "volatility":   volatility,
        "drawdown":     drawdown,
        "trend_short":  trends["short"],
        "trend_long":   trends["long"],
        "risk":         risk,
        "score":        base_score,
        "vol_analysis": vol_analysis,
        "sentiment":    sentiment,
    }


def print_report(results: list[dict]) -> None:
    """格式化輸出監測報告"""
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    separator = "=" * 60

    print(f"\n{separator}")
    print(f"  ETF 風險監測報告  {now}")
    print(separator)

    for r in results:
        vol_str = f"{r['volatility']:.1%}" if r["volatility"] == r["volatility"] else "N/A"
        dd_str  = f"{r['drawdown']:.1%}"   if r["drawdown"]  == r["drawdown"]   else "N/A"
        sc      = r["score"]
        sent    = r["sentiment"]

        print(f"\n  [{r['symbol']}]  最新收盤：{r['latest_price']}")
        print(f"    短線趨勢   : 10日 vs 30日  {r['trend_short']}")
        print(f"    長線趨勢   : 30日 vs 90日  {r['trend_long']}")
        print(f"    年化波動率 : {vol_str}")
        print(f"    近期回撤   : {dd_str}")
        print(f"    風險評估   : {r['risk']}")

        if sc:
            print(f"    ── 五層框架評分 ──────────────────────────")
            print(f"    1.3 大盤趨勢 ({sc['layer_1_3']['score']}/1) : {sc['layer_1_3']['detail']}")
            print(f"    4.1 均線排列 ({sc['layer_4_1']['score']}/2) : {sc['layer_4_1']['detail']}")
            print(f"    4.2 MACD     ({sc['layer_4_2']['score']}/2) : {sc['layer_4_2']['detail']}")
            print(f"    總分 {sc['total']}/{sc['max']}  →  {sc['verdict']}")

        if sent:
            tw = sent["twits"]
            bull_bear = f"多{tw['bullish']}/空{tw['bearish']}" if tw["count"] > 0 else "N/A"
            print(f"    ── 情緒分析師 ────────────────────────────")
            print(f"    新聞       : {sent['news']['count']} 則  分數 {sent['news']['avg_score']:+.3f}")
            print(f"    StockTwits : {tw['count']} 則  {bull_bear}  分數 {tw['avg_score']:+.3f}")
            print(f"    Reddit     : {sent['reddit']['count']} 則  分數 {sent['reddit']['avg_score']:+.3f}")
            print(f"    市場情緒   : {sent['label']}  (綜合分數 {sent['score']:+.3f})")

    print(f"\n{separator}\n")


def write_readme(results: list[dict]) -> None:
    """將風險報告寫入 README.md（含五層框架 + 情緒總覽表格）"""
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # 將參數轉為百分比字串以便閱讀
    vol_high_str = f"{VOLATILITY_HIGH_THRESHOLD:.0%}"
    vol_med_str  = f"{VOLATILITY_MED_THRESHOLD:.0%}"
    dd_high_str  = f"{DRAWDOWN_HIGH_THRESHOLD:.0%}"
    dd_med_str   = f"{DRAWDOWN_MED_THRESHOLD:.0%}"
    
    lines = [
        "# ETF 風險簡報系統",
        f"最後更新時間：{now}",
        "",
        "---",
        "",
        "## ⚙️ 系統當前判定參數 (System Rules)",
        "本報告之燈號與風險評級，皆根據以下預設之量化門檻自動判定：",
        "",
        f"- **短/中/長線均線 (MA)**：`{MA_SHORT}日` / `{MA_LONG}日` / `{MA_LONG_TERM}日`",
        f"- **風險警示門檻 (波動率)**：高風險 > `{vol_high_str}` ｜ 中風險 > `{vol_med_str}`",
        f"- **風險警示門檻 (最大回撤)**：高風險 < `{dd_high_str}` ｜ 中風險 < `{dd_med_str}`",
        f"- **五層框架買入標準 (滿分 5 分)**：積極買入 ≥ `{SCORE_BUY_THRESHOLD}分` ｜ 觀望等待 ≥ `{SCORE_HOLD_THRESHOLD}分`",
        "",
        "---",
        "",
        "## 綜合評估總覽",
        "",
        "| ETF (標的說明) | 收盤 | 風險 | 五層評分 | 量價狀態 | 買入建議 | 市場情緒 |",
        "|----------------|------|:----:|:--------:|----------|----------|----------|",
    ]

    for r in results:
        sc   = r["score"]
        sent = r["sentiment"]
        vol  = r.get("vol_analysis") # 取得價量分析結果
        
        score_str   = f"{sc['total']}/{sc['max']}"  if sc   else "N/A"
        verdict_str = sc["verdict"]                  if sc   else "N/A"
        sent_str    = sent["label"]                  if sent else "⚠️ 無資料"

        # 修改 2：處理量價狀態的視覺化呈現
        if vol:
            vol_icon = "✅" if vol["score"] >= 0 else "⚠️"
            vol_str  = f"{vol_icon} {vol['detail']} ({vol['score']}分)"
        else:
            vol_str = "N/A"

        # 將量價狀態字串 (vol_str) 加入表格
     # 修改這裡：讀取 info 字典內的 name
        lines.append(
            f"| **{r['symbol']}**<br>_{r['info']['name']}_ | {r['latest_price']} | {r['risk']} "
            f"| {score_str} | {vol_str} | {verdict_str} | {sent_str} |"
        )

    lines += [
        "",
        "---",
        "",
        "## 五層框架買入評分",
        "",
        "| ETF | 1.3 大盤趨勢 | 4.1 均線排列 | 4.2 MACD | 總分 | 建議 |",
        "|-----|:---:|:---:|:---:|:---:|------|",
    ]

    for r in results:
        sc = r["score"]
        if sc:
            s13 = f"{sc['layer_1_3']['score']}/1 {'✅' if sc['layer_1_3']['pass'] else '❌'}"
            s41 = f"{sc['layer_4_1']['score']}/2 {'✅' if sc['layer_4_1']['pass'] else '❌'}"
            s42 = f"{sc['layer_4_2']['score']}/2 {'✅' if sc['layer_4_2']['pass'] else '❌'}"
            lines.append(
                f"| {r['symbol']} | {s13} | {s41} | {s42} "
                f"| **{sc['total']}/{sc['max']}** | {sc['verdict']} |"
            )
        else:
            lines.append(f"| {r['symbol']} | N/A | N/A | N/A | N/A | N/A |")

    lines += [
       "",
        "### 💡 如何解讀「五層框架買入評分」？",
        "此框架是一個純技術面的「進場濾網」，滿分為 5 分，用於判斷當前資產是否具備高勝率的買入條件：",
        "",
        "* **1.3 大盤/資產趨勢 (1分)**：判斷價格是否站穩短期生命線（如 20 日均線）。這能確認「短期大方向」是否偏多，避免在明確的跌勢中盲目接刀。",
        "* **4.1 均線排列 (2分)**：檢查短、中、長期均線是否呈現多頭排列（例如：短期 > 中期 > 長期均線）。這代表資產的「結構性體質」非常健康，上漲阻力較小。",
        "* **4.2 MACD 動能 (2分)**：判斷 MACD 指標是否出現金叉或動能柱增強。這是用來抓取「精準進場時機」與短期爆發力的關鍵。",
        "",
        "> **🎯 投資動作裁決指南：**",
        "> * **4–5 分【積極買入】**：趨勢、結構、動能三者皆亮綠燈，此時進場勝率最高。",
        "> * **2–3 分【觀望等待】**：訊號衝突（例如：長線偏多但短線正在回檔），建議等待籌碼沉澱，勿急於出手。",
        "> * **0–1 分【謹慎迴避】**：技術面全面破線轉弱，此時屬於空頭格局，切勿隨意抄底。",
        "",
        "---",
        "",
        "## 情緒分析師",
        "",
        "| ETF | 新聞分數 | StockTwits 多/空 | Reddit分數 | 綜合情緒 |",
        "|-----|:--------:|:----------------:|:----------:|----------|",
    ]

    for r in results:
        sent = r["sentiment"]
        if sent:
            tw = sent["twits"]
            bull_bear = f"{tw['bullish']}/{tw['bearish']}" if tw["count"] > 0 else "—"
            lines.append(
                f"| {r['symbol']} "
                f"| {sent['news']['avg_score']:+.3f} ({sent['news']['count']}則) "
                f"| {bull_bear} ({tw['count']}則) "
                f"| {sent['reddit']['avg_score']:+.3f} ({sent['reddit']['count']}則) "
                f"| **{sent['label']}** ({sent['score']:+.3f}) |"
            )
        else:
            lines.append(f"| {r['symbol']} | N/A | N/A | N/A | ⚠️ 無資料 |")

    lines += [
        "",
        "### 💡 如何解讀「情緒分析師」？",
        "市場情緒通常作為市場動能的同步或領先指標。本系統每日追蹤三大散戶與機構焦點渠道，並依據 **新聞 (40%) + StockTwits (40%) + Reddit (20%)** 的權重公式，計算出介於 `-1.000`（極度看空）至 `+1.000`（極度看多）之間的綜合情緒分數：",
        "",
        "* **新聞分數 (40%)**：分析 yfinance 即時財經新聞標題。這代表了媒體與機構法人的客觀解讀，分數偏高代表市場利多消息頻傳。",
        "* **StockTwits 多/空 (40%)**：美股散戶大本營。系統抓取討論流中用戶自主標記的「多 (Bullish)」與「空 (Bearish)」比例。這能精準捕捉短期日內（Intraday）散戶資金的真實情緒。",
        "* **Reddit 分數 (20%)**：分析大型美股社群討論版的文章情緒。通常代表網路社群的長尾效應與散戶的跟風狂熱度。",
        "",
        "> **📊 綜合情緒標籤對照指南：**",
        "> * **綜合分數 ≥ +0.200【😊 看多】**：多方佔據絕對優勢，群眾情緒高漲，有利於價格進一步推升。",
        "> * **綜合分數 介於 -0.200 至 +0.200【😐 中性】**：市場意見分歧、多空拉鋸，或缺乏足以打破僵局的重大消息。",
        "> * **綜合分數 ≤ -0.200【😨 看空】**：悲觀或恐慌情緒蔓延，市場避險意識提高，需警惕潛在的連續拋售潮。",
        "",
        "---",
        "",
        "## 各 ETF 詳細資料",
        "",
    ]

    for r in results:
        vol_str = f"{r['volatility']:.1%}" if r["volatility"] == r["volatility"] else "N/A"
        dd_str  = f"{r['drawdown']:.1%}"   if r["drawdown"]  == r["drawdown"]   else "N/A"
        sc      = r["score"]
        sent    = r["sentiment"]
        info    = r["info"] # 取出屬性字典
        
        lines += [
            f"### {r['symbol']} ({info['name']})",
            f"> **戰略定位**：[{info['category']}] {info['role']}",
            f"> **天生波動**：{info['vol_profile']} ｜ **牛市預期**：{info['bull_market']} ｜ **熊市預期**：{info['bear_market']}",
            "",
            f"### {r['symbol']}",
            f"- 最新收盤：**{r['latest_price']}**",
            f"- 短線趨勢（10日 vs 30日）：{r['trend_short']}",
            f"- 長線趨勢（30日 vs 90日）：{r['trend_long']}",
            f"- 年化波動率：{vol_str}",
            f"- 近期回撤：{dd_str}",
            f"- 風險評估：{r['risk']}",
        ]

        if sc:
            lines += [
                f"- **五層框架評分：{sc['total']}/{sc['max']} → {sc['verdict']}**",
                f"  - 1.3 大盤趨勢（{sc['layer_1_3']['score']}/1）：{sc['layer_1_3']['detail']}",
                f"  - 4.1 均線排列（{sc['layer_4_1']['score']}/2）：{sc['layer_4_1']['detail']}",
                f"  - 4.2 MACD（{sc['layer_4_2']['score']}/2）：{sc['layer_4_2']['detail']}",
            ]

        if sent:
            lines += [
                f"- **市場情緒：{sent['label']} ({sent['score']:+.3f})**",
                f"  - 新聞 {sent['news']['count']} 則，分數 {sent['news']['avg_score']:+.3f}",
                f"  - StockTwits {sent['twits']['count']} 則，多{sent['twits']['bullish']}/空{sent['twits']['bearish']}",
                f"  - Reddit {sent['reddit']['count']} 則，分數 {sent['reddit']['avg_score']:+.3f}",
            ]

        lines.append("")

    lines += ["---", "*由 AI 自動監控生成的風險邊界。*", ""]
    
    with open("etf-monitor/README.md", "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    print("📄 README.md 已更新")


def main():
    print("正在抓取市場資料與情緒數據，請稍候...")
    results = [analyze(sym, desc) for sym, desc in ETF_SYMBOLS.items()]
    print_report(results)
    write_readme(results)


if __name__ == "__main__":
    main()
