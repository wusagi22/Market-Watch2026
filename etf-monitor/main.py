#!/usr/bin/env python3
# ============================================================
# main.py — ETF 風險監測主程式
# 執行方式：python main.py
# ============================================================

import datetime
import json
import shutil
from pathlib import Path
import yfinance as yf
import pandas as pd
import requests
import xml.etree.ElementTree as ET

from rules import (
    DATA_PERIOD_DAYS,
    calc_annualized_volatility,
    calc_drawdown,
    check_trend,
    assess_risk,
    calc_buy_score,
    calc_volume_score,
    VOLATILITY_HIGH_THRESHOLD,
    VOLATILITY_MED_THRESHOLD,
    DRAWDOWN_HIGH_THRESHOLD,
    DRAWDOWN_MED_THRESHOLD,
    SCORE_BUY_THRESHOLD,
    SCORE_HOLD_THRESHOLD,
    MA_SHORT,
    MA_LONG,
    MA_LONG_TERM,
    calc_long_term_volatility,
    calc_long_term_drawdown,
    calc_range_position,
    is_leveraged
)
from sentiment import calc_sentiment
from defense_rotation import write_defense_rotation_json
from core_satellite import write_core_satellite_json
from spy_market_pulse import build_symbol_market_pulse
from watchlist import (
    load_watchlist,
    load_watchlist_items,
    KNOWN_META,
    format_symbol_label,
    write_root_readme,
    sync_pages_watchlist,
    sync_pages_reports,
)

REPORT_PATH = Path(__file__).parent / "README.md"


CALENDAR_STATUS = "unknown"  # ok | empty | failed


def fetch_economic_calendar() -> list:
    """從開源財經日曆抓取本週重大總經事件 (High Impact)。"""
    url = "https://nfs.faireconomy.media/ff_calendar_thisweek.xml"
    target_currencies = ["USD", "EUR", "JPY", "CNY", "GBP"]
    country_flags = {"USD": "🇺🇸 USD", "EUR": "🇪🇺 EUR", "JPY": "🇯🇵 JPY", "CNY": "🇨🇳 CNY", "GBP": "🇬🇧 GBP"}
    
    global CALENDAR_STATUS
    events = []
    try:
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
        resp = requests.get(url, headers=headers, timeout=10)
        resp.raise_for_status()
        tree = ET.fromstring(resp.content)
        
        for item in tree.findall('event'):
            impact = item.find('impact').text
            country = item.find('country').text
            
            # 只篩選出 "高影響力" 且是 "主要貨幣" 的事件
            if impact == "High" and country in target_currencies:
                date_str = item.find('date').text or ""
                time_str = item.find('time').text or ""
                title = item.find('title').text or ""
                forecast = item.find('forecast').text or "-"
                previous = item.find('previous').text or "-"
                
                # 清洗時間格式 (若整天事件通常標為 All Day)
                time_display = time_str if time_str.strip() else "All Day"
                
                events.append({
                    "date": date_str,
                    "time": time_display,
                    "country": country_flags.get(country, country),
                    "title": title,
                    "forecast": forecast,
                    "previous": previous
                })
        CALENDAR_STATUS = "ok" if events else "empty"
        return events
    except Exception as e:
        CALENDAR_STATUS = "failed"
        print(f"⚠️ 財經日曆抓取失敗: {e}")
        return []

def fetch_prices(symbol: str, days: int) -> pd.DataFrame:
    """透過 yfinance 抓取調整後收盤價與成交量"""
    # yfinance 的 end 是不含當天（exclusive）；end 取明天，才能含進最新已收盤的那一天
    end   = datetime.date.today() + datetime.timedelta(days=1)
    start = end - datetime.timedelta(days=days)
    ticker = yf.Ticker(symbol)
    df = ticker.history(start=str(start), end=str(end))
    if df.empty:
        return pd.DataFrame()
    return df[["Close", "Volume"]].dropna()


def analyze(symbol: str, info: dict) -> dict:
    """對單一 ETF 執行所有風險計算（含情緒分析與價量濾網）"""
    df_data = fetch_prices(symbol, DATA_PERIOD_DAYS)
    
    if df_data.empty:
        return {
            "symbol":       symbol,
            "info":         info,
            "latest_price": "N/A",
            "volatility":   float("nan"),
            "drawdown":     float("nan"),
            "trend_short":  "無法取得資料",
            "trend_long":   "無法取得資料",
            "risk":         "⚠️  無法取得資料",
            "score":        None,
            "vol_analysis": None, 
            "sentiment":    None,
            "long_term":    None,
            "price_last_date": None,
        }

    prices = df_data["Close"]
    # 第 3 步草稿：價格最後日期，供報告標示 as-of，不影響計算
    try:
        price_last_date = str(df_data.index[-1].date())
    except Exception:
        price_last_date = None

    volatility = calc_annualized_volatility(prices)
    drawdown   = calc_drawdown(prices)
    # 第 1 步：長期層只並行計算，不影響 volatility / drawdown / score / verdict
    long_term  = {
        "volatility_60d": calc_long_term_volatility(prices),
        "drawdown_180d":  calc_long_term_drawdown(prices),
        "range_position_180d": calc_range_position(prices),
    }
    trends     = check_trend(prices)
    risk       = assess_risk(volatility, drawdown)
    
    base_score = calc_buy_score(prices)
    # 第 2 步：槓桿產品不進長期買入池。分數數值不改，只改建議文字，
    # 並保留原建議，方便短線觀察時仍看得到原本的技術訊號。
    if is_leveraged(symbol) and base_score:
        base_score = dict(base_score)
        base_score["verdict"] = f"⚠️ 槓桿/波動產品，不進長期買入池（原建議：{base_score['verdict']}）"
    
    vol_analysis = calc_volume_score(df_data) 
    
    if base_score and vol_analysis:
        base_score["total"] += vol_analysis["score"]
        base_score["total"] = max(0, min(base_score["total"], base_score["max"]))

    sentiment  = calc_sentiment(symbol)

    return {
        "symbol":       symbol,
        "info":         info,
        "latest_price": round(prices.iloc[-1], 2),
        "volatility":   volatility,
        "drawdown":     drawdown,
        "trend_short":  trends["short"],
        "trend_long":   trends["long"],
        "risk":         risk,
        "score":        base_score,
        "vol_analysis": vol_analysis,
        "sentiment":    sentiment,
        "long_term":    long_term,
        "price_last_date": price_last_date,
    }


def print_report(results: list[dict], calendar_events: list = None) -> None:
    """格式化輸出終端機監測報告"""
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    separator = "=" * 60

    print(f"\n{separator}")
    print(f"  ETF 風險監測報告  {now}")
    print(separator)

    if calendar_events:
        print("\n  📅 本週重大財經事件 (High Impact)")
        print(f"  {'日期':<12} {'時間':<10} {'地區':<12} {'事件':<35} {'預期':<8} {'前值'}")
        print("  " + "-" * 90)
        for e in calendar_events:
            print(f"  {e['date']:<12} {e['time']:<10} {e['country']:<12} {e['title']:<35} {e['forecast']:<8} {e['previous']}")
    else:
        print("\n  📅 本週財經日曆：抓取失敗（來源：Forex Factory XML），不是本週無事件" if CALENDAR_STATUS == "failed" else "\n  📅 本週財經日曆：本週無 High Impact 事件")

    for r in results:
        vol_str = f"{r['volatility']:.1%}" if r["volatility"] == r["volatility"] else "N/A"
        dd_str  = f"{r['drawdown']:.1%}"   if r["drawdown"]  == r["drawdown"]  else "N/A"
        sc      = r["score"]
        sent    = r["sentiment"]
        info    = r["info"]

        print(f"\n  {format_symbol_label(r['symbol'], info['name'])}  最新收盤：{r['latest_price']}")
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
            _counts = sent.get("counts") or {"news": sent['news']['count'], "stocktwits": sent['twits']['count'], "reddit": sent['reddit']['count']}
            print(f"    樣本數：新聞 {_counts['news']} 則 / StockTwits {_counts['stocktwits']} 則 / Reddit {_counts['reddit']} 則，分母固定 1.0")

    print(f"\n{separator}\n")


def write_readme(results: list[dict], calendar_events: list = None, factors_lines: list = None, reuters_lines: list = None, hyperscaler_lines: list = None, margin_lines: list = None, night_open_lines: list = None) -> None:
    """將風險報告寫入 README.md（含市場簡報、五層框架、情緒總覽、影響台股因素動態快照、路透社頭條與全市場融資餘額）"""
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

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
        "## 全球市場簡報與追蹤標的定位 (Market Briefing)",
        "本監測清單精心挑選了覆蓋全球核心資產、多空情緒與區域經濟的關鍵指標，主要分為四大核心板塊：",
        "",
        "1. **全球核心大盤與基準資產 (Core Benchmarks)**",
        "   - **SPY / VOO**：美股標普 500 指數的黃金標準，代表全球頂尖 500 強企業的集體動能。當這兩檔亮起綠燈，意味著全球權益資產基本面穩健。",
        "   - **0050.TW / 0056.TW**：台灣資產的兩大支柱。0050 聚焦台灣市值前 50 大企業（以半導體權值為主，進攻性強）；0056 則聚焦高股息留存，代表本土防禦與現金流資金的去向。",
        "",
        "2. **科技進攻與產業板塊 (Growth & Sector Focus)**",
        "   - **QQQ / SMH**：科技股的導火線。QQQ 追蹤納斯達克 100 指數，聚焦全球創新巨頭；SMH 則是半導體產業的純度最高代表。這兩者是牛市的衝鋒軍，也是熊市的重災區。",
        "   - **VGH**：高股息與防禦板塊代表。在市場波動劇烈、科技股估值面臨修正時，VGH 通常能發揮避風港與穩定收益的防禦功能。",
        "",
        "3. **高敏感度、多空槓桿與市場情緒 (Sentiment & Leverage)**",
        "   - **SOXL / TQQQ**：分別為半導體與納指的 3 倍正向槓桿 ETF。其波動率極高，主要用來捕捉市場短期極端的多頭爆發力，以及偵測投機資金的瘋狂程度。",
        "   - **UVXY**：短期恐慌指數 (VIX) 期貨做多資產。這是市場的「黑天鵝警報器」，當大盤暴跌或面臨地緣政治風險時，UVXY 會大幅飆升，是極佳的系統性風險避險觀測指標。",
        "",
        "4. **區域金融與實體資產 (.SI 新加坡板塊)**",
        "   - **D05.SI (星展銀行)**：東南亞金融業巨頭，其走勢高度反映亞太區的利率環境與經濟韌性。",
        "   - **CLR.SI / HST.SI**：凱德集團旗下的工業與酒店 REITs，代表實體經濟中「工業物流」與「全球旅遊/商務復甦」的底層現金流強度。",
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
        "### 📘 核心指標新手導讀指南",
        "為了幫助您快速解讀上方參數，以下為各指標的市場經濟含意：",
        "",
        f"1. **均線系統 ({MA_SHORT}D / {MA_LONG}D / {MA_LONG_TERM}D)**：",
        f"   - 均線代表過去一段時間市場的平均持股成本。`{MA_SHORT}日線`代表短線爆發力，`{MA_LONG}日線`是季線（中線生命線），`{MA_LONG_TERM}日線`則是半年線（長線牛熊分界）。",
        "   - 當短線成本高於長線成本（多頭排列）時，代表市場買氣正旺，順勢操作勝率最高。",
        "",
        f"2. **年化波動率 (門檻：{vol_med_str} / {vol_high_str})**：",
        "   - 衡量資產價格上下「盪鞦韆」的劇烈程度。波動率轉入**高風險**，意味著該資產目前正伴隨著極大的市場爭議或投機熱潮（如槓桿 ETF），進場時必須嚴格控制總部位資金。",
        "",
        f"3. **近期最大回撤 (門檻：{dd_med_str} / {dd_high_str})**：",
        "   - 衡量資產從近期最高點跌下來的「重摔程度」。",
        f"   - 回撤在 `{dd_med_str}` 以內屬於健康回檔；一旦跌破 `{dd_high_str}` 則進入**高風險重摔區**，暗示技術面可能已經實質破位，需要注意結構性轉弱的風險。",
    ]

    # ── 影響台股因素動態快照 ──
    if factors_lines:
        lines += ["", *factors_lines, "", "---"]
    else:
        lines += ["", "## 影響台股的因素（每日動態快照）", "本日快照未能取得（來源失敗），以下留白。完整框架見本站「影響因素」頁：[影響台股的因素](../docs/market-factors.html)。", "", "---"]

    # ── 路透社頭條 ──
    if reuters_lines:
        lines += ["", *reuters_lines, "", "---"]
    else:
        lines += ["", "## 📰 路透社頭條（Reuters，GDELT 檢索）", "本日路透社頭條未能取得（來源失敗），以下留白。", "", "---"]

    # ── 超大雲業者資本支出（有變化時才顯示）──
    if hyperscaler_lines:
        lines += ["", *hyperscaler_lines, "", "---"]
    # 無變化或來源失敗時不留段落（Serena 的規則：有變化時才放進報告）

    # ── 全市場融資餘額（每日數字＋固定解讀；取不到就留白，絕不沿用舊數字）──
    if margin_lines:
        lines += ["", *margin_lines, "", "---"]
    else:
        lines += ["", "## 💰 全市場融資餘額（信用交易）", "本日融資餘額未能取得（來源失敗），以下留白。", "", "---"]

    # ── 夜盤開盤分析（每日數字＋固定解讀；取不到就留白，絕不沿用舊數字）──
    if night_open_lines:
        lines += ["", *night_open_lines, "", "---"]
    else:
        lines += ["", "## 🌙 夜盤開盤分析（Night Session → Open）", "本日夜盤開盤分析未能取得（來源失敗），以下留白。", "", "---"]

    # ── 財經日曆事件列 ──
    lines += [
        "",
        "## 📅 本週重大財經事件",
        "",
        "| 日期 | 時間 | 地區 | 事件 | 預期 | 前值 |",
        "|------|------|------|------|------|------|",
    ]

    if calendar_events:
        for e in calendar_events:
            lines.append(
                f"| {e['date']} | {e['time']} | {e['country']} | {e['title']} | {e['forecast']} | {e['previous']} |"
            )
    else:
        lines.append("| — | — | — | 財經日曆抓取失敗（來源：Forex Factory XML），不是本週無事件 | — | — |" if CALENDAR_STATUS == "failed" else "| — | — | — | 本週無 High Impact 事件 | — | — |")

    # ── ETF 綜合評估總覽 ──
    lines += [
        "",
        "---",
        "",
        "## 綜合評估總覽",
        "",
        "| 代碼 | 名稱 | 收盤 | 風險 | 五層評分 | 量價狀態 | 買入建議 | 市場情緒 |",
        "|------|------|------|:----:|:--------:|----------|----------|----------|",
    ]

    for r in results:
        sc   = r["score"]
        sent = r["sentiment"]
        vol  = r.get("vol_analysis") 
        info = r["info"]
        
        score_str   = f"{sc['total']}/{sc['max']}"  if sc   else "N/A"
        verdict_str = sc["verdict"]                 if sc   else "N/A"
        sent_str    = sent["label"]                 if sent else "⚠️ 無資料"

        if vol:
            vol_icon = "✅" if vol["score"] >= 0 else "⚠️"
            vol_str  = f"{vol_icon} {vol['detail']} ({vol['score']}分)"
        else:
            vol_str = "N/A"

        lines.append(
            f"| **{r['symbol']}** | {info['name']} | {r['latest_price']} | {r['risk']} "
            f"| {score_str} | {vol_str} | {verdict_str} | {sent_str} |"
        )

    lines += [
        "",
        "---",
        "",
        "## 五層框架買入評分",
        "",
        "| 代碼 | 名稱 | 1.3 大盤趨勢 | 4.1 均線排列 | 4.2 MACD | 總分 | 建議 |",
        "|------|------|:---:|:---:|:---:|:---:|------|",
    ]

    for r in results:
        sc = r["score"]
        info = r["info"]
        if sc:
            s13 = f"{sc['layer_1_3']['score']}/1 {'✅' if sc['layer_1_3']['pass'] else '❌'}"
            s41 = f"{sc['layer_4_1']['score']}/2 {'✅' if sc['layer_4_1']['pass'] else '❌'}"
            s42 = f"{sc['layer_4_2']['score']}/2 {'✅' if sc['layer_4_2']['pass'] else '❌'}"
            lines.append(
                f"| **{r['symbol']}** | {info['name']} | {s13} | {s41} | {s42} "
                f"| **{sc['total']}/{sc['max']}** | {sc['verdict']} |"
            )
        else:
            lines.append(f"| {r['symbol']} | {info['name']} | N/A | N/A | N/A | N/A | N/A |")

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
        "| 代碼 | 名稱 | 新聞分數 | StockTwits 多/空 | Reddit分數 | 綜合情緒 |",
        "|------|------|:--------:|:----------------:|:----------:|----------|",
    ]

    for r in results:
        sent = r["sentiment"]
        info = r["info"]
        if sent:
            tw = sent["twits"]
            bull_bear = f"{tw['bullish']}/{tw['bearish']}" if tw["count"] > 0 else "—"
            lines.append(
                f"| **{r['symbol']}** | {info['name']} "
                f"| {sent['news']['avg_score']:+.3f} ({sent['news']['count']}則) "
                f"| {bull_bear} ({tw['count']}則) "
                f"| {sent['reddit']['avg_score']:+.3f} ({sent['reddit']['count']}則) "
                f"| **{sent['label']}** ({sent['score']:+.3f}) |"
            )
        else:
            lines.append(f"| {r['symbol']} | {info['name']} | N/A | N/A | N/A | ⚠️ 無資料 |")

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
        dd_str  = f"{r['drawdown']:.1%}"   if r["drawdown"]  == r["drawdown"]  else "N/A"
        sc      = r["score"]
        sent    = r["sentiment"]
        info    = r["info"] 

        lines += [
            f"### {format_symbol_label(r['symbol'], info['name'])}",
            f"> **戰略定位**：[{info['category']}] {info['role']}",
            f"> **天生波動**：{info['vol_profile']} ｜ **牛市預期**：{info['bull_market']} ｜ **熊市預期**：{info['bear_market']}",
            "",
            f"- 最新收盤：**{r['latest_price']}**",
            f"- 短線趨勢（10日 vs 30日）：{r['trend_short']}",
            f"- 長線趨勢（30日 vs 90日）：{r['trend_long']}",
            f"- 年化波動率：{vol_str}",
            f"- 近期回撤：{dd_str}",
            f"- 風險評估：{r['risk']}",
            f"- 價格最後日期：{r.get('price_last_date') or 'N/A'}",
            f"- 長期波動率（60日）：{r['long_term']['volatility_60d']:.1%}" if r.get('long_term') and r['long_term']['volatility_60d'] == r['long_term']['volatility_60d'] else "- 長期波動率（60日）：N/A",
            f"- 長期回撤（180日）：{r['long_term']['drawdown_180d']:.1%}" if r.get('long_term') and r['long_term']['drawdown_180d'] == r['long_term']['drawdown_180d'] else "- 長期回撤（180日）：N/A",
            f"- 180日區間位置：{r['long_term']['range_position_180d']:.0%}" if r.get('long_term') and r['long_term']['range_position_180d'] == r['long_term']['range_position_180d'] else "- 180日區間位置：N/A",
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
                f"  - 綜合分數分母固定為 1.0（新聞 40% + StockTwits 40% + Reddit 20%），零樣本來源貢獻 0，不重新正規化",
            ]

        lines.append("")

    lines += ["---", "*由 AI 自動監控生成的風險邊界。*", ""]
    
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")

    print(f"📄 {REPORT_PATH.name} 已更新")


def _is_recent_watchlist_item(created_at: str | None, symbol: str) -> bool:
    if created_at:
        try:
            raw = created_at.replace("Z", "+00:00")
            dt = datetime.datetime.fromisoformat(raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            age = datetime.datetime.now(datetime.timezone.utc) - dt.astimezone(
                datetime.timezone.utc
            )
            return age.days <= 7
        except (ValueError, TypeError):
            pass
    return symbol.upper() not in KNOWN_META


def write_risk_summary_json(results: list[dict], watchlist_items: list[dict]) -> None:
    """匯出綜合評估 JSON，供 Cloudflare Pages 觀察名單 UI 讀取。"""
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    meta_by_symbol = {
        str(item.get("symbol", "")).upper(): item for item in watchlist_items
    }
    items = []

    for r in results:
        sc = r["score"]
        sent = r["sentiment"]
        vol = r.get("vol_analysis")
        info = r["info"]
        symbol = r["symbol"]
        wl = meta_by_symbol.get(str(symbol).upper(), {})
        category = info.get("category") or "自訂標的"
        created_at = wl.get("createdAt")
        is_new = _is_recent_watchlist_item(created_at, symbol)
        pulse = r.get("pulse")

        items.append(
            {
                "code": symbol,
                "name": info["name"],
                "category": category,
                "addedAt": created_at,
                "isNew": is_new,
                "price": r["latest_price"],
                "priceLastDate": r.get("price_last_date"),
                "risk": r["risk"],
                "score": f"{sc['total']}/{sc['max']}" if sc else None,
                "scoreTotal": sc["total"] if sc else None,
                "verdict": sc["verdict"] if sc else None,
                "volumeStatus": vol["detail"] if vol else None,
                "priceVolume": (
                    vol.get("priceVolume")
                    if vol and vol.get("priceVolume")
                    else (pulse or {}).get("priceVolume")
                ),
                "sentiment": sent["label"] if sent else "⚠️ 無資料",
                "sentimentScore": sent["score"] if sent else None,
                "sentimentCounts": sent.get("counts") if sent else None,
                "pulse": pulse,
            }
        )

    payload = {"version": 2, "updatedAt": now, "items": items}
    summary_path = Path(__file__).parent.parent / "docs" / "reports" / "risk-summary.json"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(
        f"{json.dumps(payload, ensure_ascii=False, indent=2)}\n",
        encoding="utf-8",
    )
    print(f"📄 {summary_path.relative_to(Path(__file__).parent.parent)} 已更新")


def main():
    print("正在抓取市場資料與情緒數據，請稍候...")
    
    # 1. 抓取重大財經日曆
    calendar_events = fetch_economic_calendar()
    
    # 2. 執行 ETF 分析
    watchlist = load_watchlist()
    watchlist_items = load_watchlist_items()
    results = []
    for sym, info in watchlist.items():
        row = analyze(sym, info)
        try:
            print(f"  · 盤面脈搏 {sym}…")
            row["pulse"] = build_symbol_market_pulse(sym)
        except Exception as exc:
            print(f"⚠️ {sym} 盤面脈搏失敗：{exc}")
            row["pulse"] = None
        results.append(row)
    
    # 3. 輸出報告 (將財經日曆傳給報告生成函數)
    print_report(results, calendar_events)
    # 影響台股因素動態快照（失敗不影響主報告）＋統計分析證據表（靜態回測結果）
    factors_lines = None
    try:
        from tw_factors import (build_snapshot, render_snapshot_markdown,
                                render_factor_stats_markdown)
        try:
            factors_lines = render_snapshot_markdown(build_snapshot())
        except Exception as exc:
            print(f"⚠️ 影響因素快照失敗：{exc}")
            factors_lines = ["## 影響台股的因素（每日動態快照）",
                             "本日快照未能取得（來源失敗），以下留白。完整框架見本站「影響因素」頁：[影響台股的因素](../docs/market-factors.html)。"]
        factors_lines = factors_lines + ["", "---", ""] + render_factor_stats_markdown()
    except Exception as exc:
        print(f"⚠️ 影響因素章節失敗：{exc}")
        factors_lines = None
    # 路透社頭條（失敗不影響主報告）
    reuters_lines = None
    try:
        from reuters_daily import build_reuters_lines
        reuters_lines = build_reuters_lines()
    except Exception as exc:
        print(f"⚠️ 路透社頭條失敗：{exc}")
        reuters_lines = None
    # 超大雲業者資本支出（有變化時才顯示；失敗不影響主報告）
    hyperscaler_lines = None
    try:
        from hyperscaler_capex import build_hyperscaler_lines
        hyperscaler_lines = build_hyperscaler_lines()
    except Exception as exc:
        print(f"⚠️ 雲業者資本支出失敗：{exc}")
        hyperscaler_lines = None
    # 全市場融資餘額（每日數字＋固定解讀；失敗不影響主報告，取不到就留白）
    margin_lines = None
    try:
        from margin_summary import build_margin_lines, fetch_margin_summary
        margin_lines = build_margin_lines(fetch_margin_summary())
    except Exception as exc:
        print(f"⚠️ 融資餘額章節失敗：{exc}")
        margin_lines = None
    # 夜盤開盤分析（每日數字＋固定解讀；失敗不影響主報告，取不到就留白；
    # 同時寫 docs/reports/night-open.json 供台灣頁卡片讀取）
    night_open_lines = None
    try:
        from night_open import build_night_open_lines, fetch_night_open, write_night_open_json
        night_open_summary = fetch_night_open()
        night_open_lines = build_night_open_lines(night_open_summary)
        write_night_open_json(night_open_summary)
    except Exception as exc:
        print(f"⚠️ 夜盤開盤分析失敗：{exc}")
        night_open_lines = None
        try:
            from night_open import write_night_open_json
            write_night_open_json(None)
        except Exception:
            pass
    # 臺指選擇權波動率指數（每日收盤＋近 20 日歷史；失敗不影響主報告；
    # 只寫 docs/reports/taiwan-vix.json 供台灣頁卡片讀取，不進日報內文。
    # 取不到（TAIFEX 與 FinMind 都失敗）時不寫 JSON，留著上一份，
    # 絕不用舊數字冒充今日。）
    try:
        from taiwan_vix import fetch_taiwan_vix, write_taiwan_vix_json
        taiwan_vix_summary = fetch_taiwan_vix()
        if taiwan_vix_summary is not None:
            write_taiwan_vix_json(taiwan_vix_summary)
        else:
            print("⚠️ 台灣 VIX 未能取得（TAIFEX 與 FinMind 皆失敗），JSON 留著上一份。")
    except Exception as exc:
        print(f"⚠️ 台灣 VIX 失敗：{exc}")
    write_readme(results, calendar_events, factors_lines, reuters_lines, hyperscaler_lines, margin_lines, night_open_lines)
    write_risk_summary_json(results, watchlist_items)
    write_defense_rotation_json()
    write_core_satellite_json()
    write_root_readme()
    sync_pages_watchlist()
    sync_pages_reports()


if __name__ == "__main__":
    main()
