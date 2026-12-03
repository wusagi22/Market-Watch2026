#!/usr/bin/env python3
"""盤中動能刷新（momentum_intraday.py）

平日 09:00–13:30（台北時間）每 15 分鐘跑一次：抓 Yahoo 5 分 K，重算動能頁
各檔的 15 分 K 動能，寫回 tw-semis.json。算法與收盤流程完全同一套
（tw_analytics.momentum15），只差在用的 K 線是「當日到目前為止」而非完整一日。

- 只動每檔的 momentum15 欄位與檔案的 updatedAt / generated_at_tw，其他欄位原封不動。
- 只有當日已有足夠 K 線（動能日期＝今天）且分數／收盤價有變化時才寫入；
  09:00–10:00 間當日 5 分 K 不足 12 根時，沿用前一日收盤動能，不寫入。
- 單檔失敗保留舊值；全部失敗時不覆寫舊檔，回傳錯誤碼（Actions 標紅）。
- 盤中分數是拿當日部分 K 線算的，會隨盤中變動；它是狀態描述，
  絕不寫進 2,300 分批規則、外資賣壓預警模型或任何日報分數。

環境：pandas、numpy、yfinance、requests（與 tw-semis.yml 的輕量安裝一致）。
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import tw_analytics as ta
from tw_semis import fetch_yahoo_intraday, fetch_yahoo_ohlc

TZ_TW = timezone(timedelta(hours=8))
ROOT = Path(__file__).resolve().parent.parent
OUTPUTS_JSON = [ROOT / "etf-monitor" / "data" / "tw-semis.json", ROOT / "docs" / "reports" / "tw-semis.json"]

# tw-semis.json 讀不到時的備援名單（動能頁的 9 檔）
FALLBACK_SIDS = ["2059", "2308", "2330", "2360", "3013", "3017", "3665", "6117", "0050"]
CLOSE_MINUTES = 13 * 60 + 30  # 13:30 收盤集合競價結束


def fetch_daily(sid: str):
    """日線（2 年），上市 .TW、查不到試上櫃 .TWO；失敗回 None（年線卡片省略，不影響動能）。"""
    for suffix in (".TW", ".TWO"):
        try:
            df = fetch_yahoo_ohlc(f"{sid}{suffix}", period="2y")
            if df is not None and not df.empty and "close" in df:
                return df
        except Exception:  # noqa: BLE001 — 單一後綴失敗就試下一個
            continue
    return None


def signature(m: dict) -> tuple:
    """判斷動能有無變化：日期、最後一根時間、收盤價、分數、狀態、K 線根數。"""
    return (m.get("date"), m.get("time"), m.get("close"), m.get("score"),
            m.get("state"), len(m.get("bars") or []))


def refresh_stock(sid: str, now: datetime,
                  intraday_fetch=fetch_yahoo_intraday, daily_fetch=fetch_daily) -> dict | None:
    """重算一檔的動能；當日尚無足夠 K 線時回 None（保留前一日收盤動能）。"""
    bars5 = intraday_fetch(sid)
    if bars5 is None or bars5.empty:
        raise RuntimeError(f"{sid}: Yahoo 5 分 K 無資料")
    daily = None
    try:
        daily = daily_fetch(sid)
    except Exception as exc:  # noqa: BLE001 — 日線失敗只影響年線，不擋動能
        print(f"{sid}: 日線抓取失敗（{exc}），年線省略", file=sys.stderr)
    m = ta.momentum15(bars5, daily)
    if not m:
        raise RuntimeError(f"{sid}: 動能計算無結果（K 線不足）")
    today = now.date().isoformat()
    if m.get("date") != today:
        return None  # 當日 K 線不足 12 根 5 分 K（約 10:00 前），沿用收盤動能
    intraday = (now.hour * 60 + now.minute) < CLOSE_MINUTES
    m["intraday"] = intraday
    m["as_of"] = f"{m['date']} {m['time']}"
    if intraday:
        m["source"] = f"Yahoo Finance 5 分 K 合成 15 分 K（盤中，最後一根 {m['time']}，延遲約 15 分鐘）"
    return m


def refresh_report(report: dict, now: datetime,
                   intraday_fetch=None, daily_fetch=None) -> tuple[list[str], list[str], list[str]]:
    """對 report 就地刷新動能；回傳 (更新的代號, 錯誤, 嘗試的代號)。"""
    intraday_fetch = intraday_fetch or fetch_yahoo_intraday
    daily_fetch = daily_fetch or fetch_daily
    stocks = report.get("stocks") or {}
    sids = list(stocks.keys()) or FALLBACK_SIDS
    updated, errors = [], []
    for sid in sids:
        try:
            m = refresh_stock(sid, now, intraday_fetch=intraday_fetch, daily_fetch=daily_fetch)
        except Exception as exc:  # noqa: BLE001 — 單檔失敗保留舊值
            errors.append(f"{sid}: {exc}")
            continue
        if m is None:
            continue
        old = (stocks.get(sid) or {}).get("momentum15") or {}
        if old and signature(old) == signature(m) and old.get("intraday") == m.get("intraday"):
            continue
        stocks.setdefault(sid, {})["momentum15"] = m
        updated.append(sid)
    if updated:
        report["generated_at_tw"] = now.isoformat(timespec="seconds")
        report["updatedAt"] = now.strftime("%Y-%m-%d %H:%M (台北)")
    return updated, errors, sids


def load_report() -> dict | None:
    for path in OUTPUTS_JSON:
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:  # noqa: BLE001
                print(f"讀取 {path} 失敗：{exc}", file=sys.stderr)
    return None


def main() -> int:
    now = datetime.now(TZ_TW)
    report = load_report()
    if report is None:
        print("找不到 tw-semis.json，無法取得名單", file=sys.stderr)
        return 1
    updated, errors, sids = refresh_report(report, now)
    for err in errors:
        print(f"錯誤：{err}", file=sys.stderr)
    if not updated:
        if errors and len(errors) >= len(sids):
            print("全部失敗，舊檔未動。", file=sys.stderr)
            return 1
        print(f"{now:%H:%M} 無新動能資料（{len(errors)} 個錯誤），不寫入。")
        return 0
    payload = json.dumps(report, ensure_ascii=False, indent=2)
    for path in OUTPUTS_JSON:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(payload, encoding="utf-8")
    print(f"盤中動能已更新：{', '.join(updated)}（{now:%H:%M} 台北）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
