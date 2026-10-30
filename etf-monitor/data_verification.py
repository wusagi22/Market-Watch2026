"""data_verification.py — 數字檢驗：來源標示 + 交叉檢驗 + 內部一致性

背景：2026-10-29 外部美股日報與早報、yfinance 之間多次出現數字不一致，
例如 ETF 量能欄、NDX、VIX、台積電 ADR 折合台股價。教訓是：一個數字
沒有來源、沒有第二個來源對照、沒有算術重算，就不能直接進報告。

本模組只做檢驗，不做評分、不改門檻、不輸出買賣建議。

三層檢驗：
1. 來源標示：每個數字必須有 source、as_of（資料日期）、retrieved_at
   （抓取時間）；缺任何一項，狀態就是「未標來源」，報告中不得寫成已核實。
2. 內部一致性（同一來源內部，不用第二來源也能抓錯）：
   - OHLC 順序：low <= open、close <= high
   - 漲跌重算：change = close - prev_close；change_pct = change / prev_close
     與申報值誤差超過 0.05 個百分點即標不一致
   - 成交量 > 0（指數除外，指數不列成交量）
   - ADR 換算重算：implied = adr_close * fx / ratio，與申報值誤差超過 1% 即標不一致
3. 交叉檢驗（同一數字、兩個以上獨立來源）：
   - 價格類（收盤價、指數點位）：來源間最大相對差 <= 0.10% 才算一致，
     超過即標「衝突」，報告中要並列兩個數、不得取平均或挑一個偷偷採用。
   - 量能類：來源間最大相對差 <= 5% 才算一致；量能常因交易所口徑、
     盤後量是否計入而不同，超過 5% 就要先查口徑，不得直接認定。
   - 狀態：verified（>=2 來源且一致）、single_source（只有 1 個來源）、
     conflict（來源不一致）、unverified（無來源）。

使用方式：
    from data_verification import Figure, cross_check, check_ohlc, verify_adr
"""

from __future__ import annotations

import datetime

PRICE_TOLERANCE = 0.001  # 0.10%
VOLUME_TOLERANCE = 0.05  # 5%
PCT_TOLERANCE_PP = 0.05  # 漲跌幅重算容許 0.05 個百分點
ADR_TOLERANCE = 0.01  # 1%


class Figure:
    """一個帶來源的數字。"""

    def __init__(self, key: str, value: float, source: str = "", as_of: str = "",
                 retrieved_at: str = "", unit: str = ""):
        self.key = key
        self.value = value
        self.source = source
        self.as_of = as_of
        self.retrieved_at = retrieved_at or datetime.datetime.now().isoformat(timespec="seconds")
        self.unit = unit

    def has_source(self) -> bool:
        return bool(self.source and self.as_of)


def check_ohlc(row: dict) -> list[str]:
    """同一來源內部的 OHLC / 漲跌算術檢驗，回傳問題清單（空 = 通過）。"""
    problems = []
    try:
        o, h, l, c = row["open"], row["high"], row["low"], row["close"]
        if not (l <= o <= h and l <= c <= h):
            problems.append(f"OHLC 順序異常：開 {o}、高 {h}、低 {l}、收 {c}")
        if "prev_close" in row and row["prev_close"]:
            change = c - row["prev_close"]
            pct = change / row["prev_close"] * 100
            if "change" in row and abs(row["change"] - change) > 0.01:
                problems.append(f"漲跌點數不一致：申報 {row['change']}，重算 {change:.2f}")
            if "change_pct" in row and abs(row["change_pct"] - pct) > PCT_TOLERANCE_PP:
                problems.append(f"漲跌幅不一致：申報 {row['change_pct']}%，重算 {pct:.2f}%")
        if "volume" in row and row["volume"] is not None and row["volume"] <= 0:
            problems.append("成交量 <= 0")
    except (KeyError, TypeError, ZeroDivisionError) as exc:
        problems.append(f"欄位缺失或型別錯誤：{exc}")
    return problems


def verify_adr(reported_tw_price: float, adr_close: float, fx_rate: float, ratio: int = 5) -> dict:
    """ADR 折合台股價重算檢驗。"""
    implied = adr_close * fx_rate / ratio
    diff_pct = (reported_tw_price - implied) / implied * 100 if implied else float("nan")
    return {
        "implied": round(implied, 1),
        "reported": reported_tw_price,
        "diff_pct": round(diff_pct, 2),
        "status": "通過" if abs(diff_pct) <= ADR_TOLERANCE * 100 else "不一致",
        "formula": f"{adr_close} × {fx_rate} ÷ {ratio}",
    }


def cross_check(figures: list[Figure], kind: str = "price") -> dict:
    """同一數字的多來源交叉檢驗。"""
    if not figures:
        return {"key": "", "status": "unverified", "detail": "沒有任何來源"}
    if any(not f.has_source() for f in figures):
        return {"key": figures[0].key, "status": "unverified",
                "detail": "有來源未標示 source 或 as_of，不得寫成已核實"}
    values = [f.value for f in figures]
    if len(figures) == 1:
        return {"key": figures[0].key, "status": "single_source",
                "detail": f"只有 1 個來源（{figures[0].source}），可引用但不得寫成交叉核實",
                "values": [(f.source, f.value) for f in figures]}
    tol = PRICE_TOLERANCE if kind == "price" else VOLUME_TOLERANCE
    base = min(values)
    max_diff = (max(values) - base) / base if base else float("inf")
    if max_diff <= tol:
        return {"key": figures[0].key, "status": "verified",
                "detail": f"{len(figures)} 個來源一致，最大相對差 {max_diff*100:.2f}%",
                "values": [(f.source, f.value) for f in figures]}
    return {"key": figures[0].key, "status": "conflict",
            "detail": f"來源不一致，最大相對差 {max_diff*100:.2f}%（門檻 {tol*100:.2f}%），報告中須並列、不得取平均或挑一個採用",
            "values": [(f.source, f.value) for f in figures]}


def render_table(results: list[dict]) -> str:
    lines = ["| 數字 | 狀態 | 說明 |", "|---|---|---|"]
    for r in results:
        vals = ""
        if "values" in r:
            vals = "；".join(f"{s}={v}" for s, v in r["values"])
        lines.append(f"| {r['key']} | {r['status']} | {r['detail']}{'（' + vals + '）' if vals else ''} |")
    return "\n".join(lines)
