"""us_daily.py — 每日美股日報（選擇性整合版）

只做三件事，不做其他事：
1. 指數、核心 ETF、11 大板塊的收盤價與漲跌（yfinance 日線）。
2. 等權重與市值加權的利差（RSP 對 VOO），作為市場廣度的代理指標。
3. 宏觀事件「結果」：只有在呼叫時傳入附來源的事件才會列出，
   否則該節留白，絕不以未核實的外部數字硬補。

明確不做（與長期持有紀律一致）：
- 不改 5 分評分、長期層、槓桿分流、情緒分數、回測門檻。
- 不含期權未平倉牆（OI Wall）、Gamma、情境機率、日內 VWAP 進場規則。
- 不輸出買賣建議、進場價、停損價。
- 成交量一律取 yfinance 日線量，不沿用外部日報的量能欄
  （2026-10-29 外部日報的 ETF 量能欄經抽查多檔與 yfinance 差異過大，
  例如 VOO 報告寫 1.07M、yfinance 為 5.10M）。

執行方式（在 etf-monitor 目錄下）：
    python us_daily.py [--out US_DAILY.md]

輸出：回傳 dict，並將 Markdown 報告寫入 --out（預設 US_DAILY.md）。
資料日期預設為 yfinance 回傳的最後一個交易日。
"""

from __future__ import annotations

import argparse
import datetime
import math
from pathlib import Path

import pandas as pd
import yfinance as yf

INDICES = {
    "^GSPC": "S&P 500",
    "^DJI": "道瓊工業指數",
    "^IXIC": "Nasdaq Composite",
    "^NDX": "Nasdaq-100",
    "^RUT": "Russell 2000",
    "^VIX": "Cboe VIX",
}

CORE_ETFS = {
    "VOO": "Vanguard S&P 500 ETF",
    "QQQ": "Invesco QQQ Trust",
    "RSP": "Invesco S&P 500 Equal Weight",
    "VTV": "Vanguard Value ETF",
    "SOXX": "iShares Semiconductor ETF",
    "IWM": "iShares Russell 2000 ETF",
    "TLT": "iShares 20+ Year Treasury",
}

SECTOR_ETFS = {
    "XLV": "醫療保健",
    "XLRE": "房地產",
    "XLP": "必需消費",
    "XLU": "公用事業",
    "XLF": "金融",
    "XLB": "原物料",
    "XLI": "工業",
    "XLY": "非必需消費",
    "XLE": "能源",
    "XLK": "科技",
    "XLC": "通訊服務",
}


def adr_implied_tw_price(adr_close: float, fx_rate: float, ratio: int = 5) -> float:
    """台積電 ADR 折合台股每股價（新台幣）。

    公式：ADR 收盤價（美元）× 匯率 ÷ 一單位 ADR 表彰股數（台積電為 5 股）。
    注意：絕對不要把 ADR 價直接當成台股價，也不要除錯倍數。
    例如 431.81 美元 × 約 32 ÷ 5 ≈ 2,764 元，對台股收盤 2,415 元
    約為 14–15% 溢價；寫成 1,420 元是錯誤的。
    匯率必須由呼叫方提供並註明來源，本函式不預設匯率。
    """
    if ratio <= 0 or fx_rate <= 0:
        raise ValueError("ratio 與 fx_rate 必須為正數")
    return float(adr_close) * float(fx_rate) / float(ratio)


def _fetch(symbols: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for sym in symbols:
        try:
            df = yf.download(sym, period="10d", interval="1d", progress=False, auto_adjust=False)
        except Exception as exc:  # noqa: BLE001
            out[sym] = {"error": str(exc)}
            continue
        if df is None or df.empty or len(df) < 2:
            out[sym] = {"error": "資料不足"}
            continue
        # yfinance 多層欄位：(欄位, 代號)
        try:
            last = df.iloc[-1]
            prev = df.iloc[-2]
            close = float(last[("Close", sym)])
            prev_close = float(prev[("Close", sym)])
            out[sym] = {
                "date": str(df.index[-1].date()),
                "open": float(last[("Open", sym)]),
                "high": float(last[("High", sym)]),
                "low": float(last[("Low", sym)]),
                "close": close,
                "prev_close": prev_close,
                "change": close - prev_close,
                "change_pct": (close / prev_close - 1) * 100 if prev_close else float("nan"),
                "volume": int(last[("Volume", sym)]),
            }
        except Exception as exc:  # noqa: BLE001
            out[sym] = {"error": str(exc)}
    return out


def build_report(macro_events: list[dict] | None = None) -> dict:
    indices = _fetch(list(INDICES))
    core = _fetch(list(CORE_ETFS))
    sectors = _fetch(list(SECTOR_ETFS))
    dates = {v["date"] for v in list(indices.values()) + list(core.values()) + list(sectors.values()) if "date" in v}
    data_date = sorted(dates)[-1] if dates else None

    # 廣度代理：RSP 對 VOO 利差
    spread = None
    if "change_pct" in core.get("RSP", {}) and "change_pct" in core.get("VOO", {}):
        spread = core["RSP"]["change_pct"] - core["VOO"]["change_pct"]
    sector_up = sum(1 for v in sectors.values() if v.get("change_pct", 0) > 0)
    sector_down = sum(1 for v in sectors.values() if v.get("change_pct", 0) < 0)

    # 宏觀事件：只列出附來源的事件，否則留白
    macro = [e for e in (macro_events or []) if e.get("source")]
    return {
        "data_date": data_date,
        "source": "yfinance 日線（指數、ETF、板塊）",
        "indices": indices,
        "core_etfs": core,
        "sector_etfs": sectors,
        "breadth": {
            "rsp_minus_voo_pct_points": round(spread, 2) if spread is not None and not math.isnan(spread) else None,
            "sector_up": sector_up,
            "sector_down": sector_down,
        },
        "macro_events": macro,
        "notes": [
            "成交量為 yfinance 日線量，不沿用外部日報的量能欄；指數不列成交量。",
            "注意：2026-10-29 外部日報的 NDX（29,468.20）與 VIX（16.50）與 yfinance ^NDX（29,402.51）、^VIX（17.20）不一致，本報告以 yfinance 為準，外部該兩數不予採用。",
            "本報告不含期權未平倉、Gamma、情境機率與日內進場規則。",
            "本報告不改 5 分評分與任何門檻，不構成買賣建議。",
        ],
    }


def render_markdown(report: dict) -> str:
    def rows(data: dict, names: dict, is_index: bool = False) -> str:
        lines = ["| 代號 | 名稱 | 收盤 | 漲跌 | 漲跌幅 | 成交量 |", "|---|---|---|---|---|---|"]
        for sym, name in names.items():
            v = data.get(sym, {})
            if "close" not in v:
                lines.append(f"| {sym} | {name} | 留白（{v.get('error', '未取得')}） | | | |")
            else:
                # 指數沒有成交量：yfinance 回傳的指數「量」是市場總量或 0，
                # 寫出來會誤導，故一律顯示為「—」。
                vol = "—" if is_index else f"{v['volume']:,}"
                lines.append(
                    f"| {sym} | {name} | {v['close']:,.2f} | {v['change']:+,.2f} | "
                    f"{v['change_pct']:+.2f}% | {vol} |"
                )
        return "\n".join(lines)

    b = report["breadth"]
    md = [f"# 每日美股日報 — 資料日期 {report['data_date']}", "", f"資料來源：{report['source']}。", ""]
    md += ["## 指數", "", rows(report["indices"], INDICES, is_index=True), ""]
    md += ["## 核心 ETF", "", rows(report["core_etfs"], CORE_ETFS), ""]
    md += ["## 11 大板塊", "", rows(report["sector_etfs"], SECTOR_ETFS), ""]
    md += [
        "## 廣度",
        "",
        f"- RSP 對 VOO 利差：{b['rsp_minus_voo_pct_points']} 個百分點（正值代表等權重跑贏市值加權）",
        f"- 板塊上漲 {b['sector_up']} 個，下跌 {b['sector_down']} 個",
        "",
    ]
    md += ["## 宏觀事件結果（僅列附來源者，否則留白）", ""]
    if report["macro_events"]:
        for e in report["macro_events"]:
            md.append(f"- {e.get('date', '')} {e.get('event', '')}：實際 {e.get('actual', '')}，預期 {e.get('expected', '')}，來源：{e.get('source', '')}")
    else:
        md.append("- 留白：本次未傳入附來源的宏觀事件數值，不以未核實數字硬補。")
    md += ["", "## 說明", ""]
    md += [f"- {n}" for n in report["notes"]]
    md.append("")
    md.append("不是投資建議。")
    return "\n".join(md) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="US_DAILY.md")
    args = parser.parse_args()
    report = build_report()
    out = Path(args.out)
    out.write_text(render_markdown(report), encoding="utf-8")
    print(f"資料日期：{report['data_date']}")
    print(f"寫入：{out}")
    print(f"廣度：RSP-VOO 利差 {report['breadth']['rsp_minus_voo_pct_points']} 個百分點，"
          f"板塊 {report['breadth']['sector_up']} 漲 / {report['breadth']['sector_down']} 跌")


if __name__ == "__main__":
    main()
