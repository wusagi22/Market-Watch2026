#!/usr/bin/env python3
"""tw_breadth.py — 台股大盤寬度（breadth），TWSE MI_INDEX 官方。

只做一件事：抓最近一個交易日的漲跌家數（股票口徑），回傳狀態摘要用的數字。
失敗時拋錯，由呼叫端（tw_semis.py 的 safe()）接住回 {}，頁面不顯示，
絕不補舊數字。

資料來源：TWSE MI_INDEX (type=MS)「漲跌證券數合計」表，欄位 [類型, 整體市場, 股票]。
口徑：股票（普通股）。整體市場（含權證、債券、ETF 等）不採用。
抓取只取最新一個交易日：以 today 為錨點往前找最多 lookback 天（預設 5 天），
遇到假日或當日尚未公布就往前一個交易日；回傳 dict 一律自帶實際資料日期，
前端顯示該日期。A/D 線需歷史序列，不在即時卡片內，只在驗證報告裡。

驗證狀態（2026-11-09，見 ~/workspace/validation-2026-11-09/
market-breadth-validation-2026-11-09.md）：1,417 個交易日，無擇時價值——
狀態摘要，只作描述，不當訊號。
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

import requests

MI_INDEX_URL = (
    "https://www.twse.com.tw/exchangeReport/MI_INDEX"
    "?response=json&date={}&type=MS"
)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"}
TZ_TW = timezone(timedelta(hours=8))
TIMEOUT = 15

_NUM_RE = re.compile(r"^([\d,]+)(?:\((\d+)\))?$")


def _parse_count(s):
    """'538(37)' -> (538, 37)；'77' -> (77, None)。"""
    s = (s or "").strip()
    m = _NUM_RE.match(s)
    if not m:
        raise ValueError(f"無法解析家數：{s!r}")
    return int(m.group(1).replace(",", "")), (int(m.group(2)) if m.group(2) else None)


def interpret(up_share: float) -> str:
    """上漲家數占比的狀態描述（固定區間，描述性文字，不是訊號）。"""
    if up_share >= 0.80:
        return "上漲家數遠多於下跌家數，漲勢全面"
    if up_share >= 0.60:
        return "上漲家數明顯多於下跌家數，漲勢較廣"
    if up_share > 0.40:
        return "漲跌家數接近，漲跌互見"
    if up_share > 0.20:
        return "下跌家數明顯多於上漲家數，跌勢較廣"
    return "下跌家數遠多於上漲家數，跌勢全面"


def fetch_breadth_day(day: date) -> dict:
    """抓指定一日的寬度。任何問題都拋錯（由呼叫端接住回 {}）。"""
    url = MI_INDEX_URL.format(day.strftime("%Y%m%d"))
    try:
        resp = requests.get(url, headers=UA, timeout=TIMEOUT)
        resp.raise_for_status()
        d = resp.json()
    except Exception as exc:  # noqa: BLE001 - 呼叫端統一處理
        raise RuntimeError(f"MI_INDEX 抓取失敗（{day.isoformat()}）：{exc}") from exc
    if d.get("stat") != "OK":
        raise RuntimeError(f"MI_INDEX 無資料（{day.isoformat()}）：{d.get('stat')}")
    target = None
    for t in d.get("tables", []):
        if "漲跌證券數合計" in str(t.get("title", "")):
            target = t
            break
    if target is None:
        raise RuntimeError(f"MI_INDEX 缺漲跌表（{day.isoformat()}）")
    rows = {r[0]: r for r in target.get("data", [])}
    try:
        up, up_lim = _parse_count(rows["上漲(漲停)"][2])
        down, down_lim = _parse_count(rows["下跌(跌停)"][2])
        flat, _ = _parse_count(rows["持平"][2])
    except (KeyError, IndexError, ValueError) as exc:
        raise RuntimeError(f"MI_INDEX 漲跌表結構異常（{day.isoformat()}）：{exc}") from exc
    if up + down == 0:
        raise RuntimeError(f"MI_INDEX 漲跌皆零（{day.isoformat()}）")
    up_share = up / (up + down)
    return {
        "date": day.isoformat(),
        "up": up,
        "up_limit": up_lim,
        "down": down,
        "down_limit": down_lim,
        "flat": flat,
        "up_share": round(up_share, 3),
        "ad_diff": up - down,
        "ad_ratio": round(up / down, 2) if down else None,
        "interpretation": interpret(up_share),
        "status": "ok",
    }


def fetch_market_breadth(today: date | None = None, lookback: int = 5) -> dict:
    """抓最近一個交易日的寬度。today 預設為台北今天；往前最多找 lookback 天。

    回傳 dict 自帶實際資料日期（可能是前一交易日）。連續 lookback 天都無資料
    時拋錯，呼叫端回 {}、頁面不顯示。
    """
    anchor = today or datetime.now(TZ_TW).date()
    last_exc: Exception | None = None
    for i in range(lookback + 1):
        day = anchor - timedelta(days=i)
        try:
            return fetch_breadth_day(day)
        except Exception as exc:  # noqa: BLE001 - 繼續往前找
            last_exc = exc
    raise RuntimeError(f"最近 {lookback + 1} 天皆無寬度資料：{last_exc}")


if __name__ == "__main__":
    import json

    print(json.dumps(fetch_market_breadth(), ensure_ascii=False, indent=2))
