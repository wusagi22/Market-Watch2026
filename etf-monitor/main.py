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
)


def fetch_prices(symbol: str, days: int) -> pd.Series:
    """透過 yfinance 抓取調整後收盤價"""
    end   = datetime.date.today()
    start = end - datetime.timedelta(days=days)
    ticker = yf.Ticker(symbol)
    df = ticker.history(start=str(start), end=str(end))
    if df.empty:
        return pd.Series(dtype=float)
    return df["Close"].dropna()


def analyze(symbol: str) -> dict:
    """對單一 ETF 執行所有風險計算"""
    prices = fetch_prices(symbol, DATA_PERIOD_DAYS)
    if prices.empty:
        return {
            "symbol":       symbol,
            "latest_price": "N/A",
            "volatility":   float("nan"),
            "drawdown":     float("nan"),
            "trend_short":  "無法取得資料",
            "trend_long":   "無法取得資料",
            "risk":         "⚠️  無法取得資料",
            "score":        None,
        }

    volatility = calc_annualized_volatility(prices)
    drawdown   = calc_drawdown(prices)
    trends     = check_trend(prices)
    risk       = assess_risk(volatility, drawdown)
    score      = calc_buy_score(prices)

    return {
        "symbol":       symbol,
        "latest_price": round(prices.iloc[-1], 2),
        "volatility":   volatility,
        "drawdown":     drawdown,
        "trend_short":  trends["short"],
        "trend_long":   trends["long"],
        "risk":         risk,
        "score":        score,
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

    print(f"\n{separator}\n")


def write_readme(results: list[dict]) -> None:
    """將風險報告寫入 README.md（含五層框架摘要表格）"""
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    lines = [
        "# ETF 風險簡報系統",
        f"最後更新時間：{now}",
        "",
        "---",
        "",
        "## 五層框架買入評分總覽",
        "",
        "| ETF | 收盤 | 1.3 大盤趨勢 | 4.1 均線排列 | 4.2 MACD | 總分 | 建議 |",
        "|-----|------|:---:|:---:|:---:|:---:|------|",
    ]

    for r in results:
        sc = r["score"]
        if sc:
            s13 = f"{sc['layer_1_3']['score']}/1 {'✅' if sc['layer_1_3']['pass'] else '❌'}"
            s41 = f"{sc['layer_4_1']['score']}/2 {'✅' if sc['layer_4_1']['pass'] else '❌'}"
            s42 = f"{sc['layer_4_2']['score']}/2 {'✅' if sc['layer_4_2']['pass'] else '❌'}"
            total_str = f"**{sc['total']}/{sc['max']}**"
            verdict   = sc["verdict"]
        else:
            s13 = s41 = s42 = total_str = "N/A"
            verdict = "⚠️ 無資料"

        lines.append(
            f"| {r['symbol']} | {r['latest_price']} | {s13} | {s41} | {s42} | {total_str} | {verdict} |"
        )

    lines += [
        "",
        "> 評分說明：1.3=1分（MA20趨勢）、4.1=2分（均線多頭排列）、4.2=2分（MACD金叉）",
        "> 4–5分：積極買入 ／ 2–3分：觀望等待 ／ 0–1分：謹慎迴避",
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

        lines += [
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

        lines.append("")

    lines += ["---", "*由 AI 自動監控生成的風險邊界。*", ""]

    with open("README.md", "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    print("📄 README.md 已更新")


def main():
    print("正在抓取市場資料，請稍候...")
    results = [analyze(sym) for sym in ETF_SYMBOLS]
    print_report(results)
    write_readme(results)


if __name__ == "__main__":
    main()
