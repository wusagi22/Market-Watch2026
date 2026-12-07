#!/usr/bin/env python3
"""
tw_semis.py — 台股個股監控（預設台積電 2330）

每日：日/週/月 K、技術指標（MA、MACD、RSI、KD、PSY、布林）、估算籌碼分布、
      三大法人日/週/月資金流向、融資、融券與借券賣出、PER 歷史位階、
      TSM ADR 溢價、個股新聞，以及規則式綜合判讀（見 tw_analytics.py）
每月：月營收年增率 (YoY)、月增率 (MoM)、累計年增率、3 個月平均 YoY
輸出（沿用 financial-conditions 的路徑慣例）：
  - etf-monitor/data/tw-semis.json → 原始資料
  - docs/reports/tw-semis.json     → Cloudflare Pages 前端 (/reports/tw-semis.json)
  - etf-monitor/TW_SEMIS.md        → 可讀版，也可直接嵌入 Obsidian 日報

資料來源：FinMind API v4（免費方案即可，每檔約 10 次請求）；ADR 與匯率來自 Yahoo Finance
環境變數：
  FINMIND_TOKEN   選用，註冊後流量上限 300 → 600 次/小時
  TW_SEMIS_IDS    選用，逗號分隔代號（例 "2330,2454"）；有設定就優先使用
  DATABASE_URL    選用，從 Neon 的 tw_watchlist 表讀取名單（台股頁可直接新增/刪除）
  兩者都沒有時預設追蹤 2330
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

import tw_analytics as ta
from redact import redact
from price_volume_analysis import analyze_price_volume
from tw_breadth import fetch_market_breadth

API_URL = "https://api.finmindtrade.com/api/v4/data"
TZ_TW = timezone(timedelta(hours=8))

NAMES = {"2330": "台積電", "2454": "聯發科", "3711": "日月光投控", "2303": "聯電", "3034": "聯詠"}

# 三大法人名稱對照（FinMind 的 name 欄位）
FOREIGN = {"Foreign_Investor", "Foreign_Dealer_Self"}
TRUST = {"Investment_Trust"}
DEALER = {"Dealer_self", "Dealer_Hedging"}


# ---------------------------------------------------------------- fetch
# 台股代號 → (ADR 代號, 1 ADR 對應普通股數)
ADR = {"2330": ("TSM", 5), "2303": ("UMC", 5), "3711": ("ASX", 2), "2412": ("CHT", 10)}


def load_watchlist() -> list[tuple[str, str | None]]:
    """名單來源優先序：TW_SEMIS_IDS → Neon tw_watchlist → 預設 2330。"""
    env_ids = [s.strip() for s in os.getenv("TW_SEMIS_IDS", "").split(",") if s.strip()]
    if env_ids:
        return [(i, None) for i in env_ids]
    url = os.getenv("DATABASE_URL", "").strip()
    if url:
        try:
            import psycopg
            with psycopg.connect(url) as conn, conn.cursor() as cur:
                cur.execute("SELECT code, name FROM tw_watchlist ORDER BY id ASC")
                rows = [(str(c), n) for c, n in cur.fetchall() if c]
            if rows:
                print(f"台股名單（Neon）：{', '.join(c for c, _ in rows)}")
                return rows
        except Exception as e:  # noqa: BLE001 — 表還沒建立或連線失敗就用預設
            print(f"⚠️ 無法讀取 Neon tw_watchlist，改用預設：{e}", file=sys.stderr)
    return [("2330", "台積電")]


def fetch(dataset: str, stock_id: str, start: str, token: str | None, retries: int = 3, end: str | None = None) -> list[dict]:
    params = {"dataset": dataset, "start_date": start}
    if stock_id:
        params["data_id"] = stock_id
    if end:
        params["end_date"] = end
    headers = {}
    if token:
        params["token"] = token
        headers["Authorization"] = f"Bearer {token}"
    last_err = None
    for attempt in range(retries):
        try:
            r = requests.get(API_URL, params=params, headers=headers, timeout=30)
            r.raise_for_status()
            body = r.json()
            if body.get("status") not in (200, None):
                raise RuntimeError(f"{dataset}: {body.get('msg')}")
            return body.get("data", []) or []
        except Exception as e:  # noqa: BLE001
            last_err = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(redact(f"FinMind fetch failed for {dataset}/{stock_id}: {last_err}"))


# ---------------------------------------------------------------- helpers
def lots(shares: float) -> int:
    """股 → 張（1 張 = 1000 股）"""
    return int(round(shares / 1000))


def pct(new: float | None, old: float | None) -> float | None:
    if new is None or old in (None, 0):
        return None
    return round((new / old - 1) * 100, 2)


def streak(values: list[int]) -> int:
    """最近連續買超 (+N) 或賣超 (-N) 的天數；values 由舊到新"""
    n = 0
    for v in reversed(values):
        if v == 0:
            break
        if n == 0:
            n = 1 if v > 0 else -1
        elif (v > 0) == (n > 0):
            n += 1 if n > 0 else -1
        else:
            break
    return n


# ---------------------------------------------------------------- sections
def inst_by_day(rows: list[dict]) -> list[dict]:
    by_day: dict[str, dict[str, int]] = {}
    for r in rows:
        d = by_day.setdefault(r["date"], {"foreign": 0, "trust": 0, "dealer": 0})
        net = lots(float(r.get("buy", 0)) - float(r.get("sell", 0)))
        name = r.get("name", "")
        if name in FOREIGN:
            d["foreign"] += net
        elif name in TRUST:
            d["trust"] += net
        elif name in DEALER:
            d["dealer"] += net
    out = []
    for day in sorted(by_day):
        v = by_day[day]
        out.append({"date": day, **v, "total": v["foreign"] + v["trust"] + v["dealer"]})
    return out


def build_institutional(rows: list[dict]) -> dict:
    daily = inst_by_day(rows)
    if not daily:
        return {}
    by_day = {x["date"]: {k: x[k] for k in ("foreign", "trust", "dealer", "total")} for x in daily}
    days = [x["date"] for x in daily]
    foreign_series = [by_day[d]["foreign"] for d in days]
    total_series = [by_day[d]["total"] for d in days]
    last = days[-1]
    return {
        "date": last,
        "unit": "張",
        "latest": by_day[last],
        "foreign_5d": sum(foreign_series[-5:]),
        "foreign_20d": sum(foreign_series[-20:]),
        "total_5d": sum(total_series[-5:]),
        "total_20d": sum(total_series[-20:]),
        "foreign_streak": streak(foreign_series),
        "history": [{"date": d, **by_day[d]} for d in days[-20:]],
    }


def build_margin(rows: list[dict]) -> dict:
    rows = sorted(rows, key=lambda r: r["date"])
    if not rows:
        return {}
    bal = [int(r.get("MarginPurchaseTodayBalance", 0)) for r in rows]
    short = [int(r.get("ShortSaleTodayBalance", 0)) for r in rows]
    last = rows[-1]
    limit = float(last.get("MarginPurchaseLimit", 0) or 0)
    return {
        "date": last["date"],
        "unit": "張",
        "margin_balance": bal[-1],
        "margin_chg_1d": bal[-1] - bal[-2] if len(bal) > 1 else None,
        "margin_chg_5d": bal[-1] - bal[-6] if len(bal) > 5 else None,
        "margin_chg_20d_pct": pct(bal[-1], bal[-21]) if len(bal) > 20 else None,
        "margin_usage_pct": round(bal[-1] / limit * 100, 2) if limit else None,
        "short_balance": short[-1],
        "short_margin_ratio_pct": round(short[-1] / bal[-1] * 100, 2) if bal[-1] else None,
        "history": [{"date": r["date"], "margin": b, "short": s} for r, b, s in zip(rows[-20:], bal[-20:], short[-20:])],
    }


def build_price(rows: list[dict]) -> dict:
    rows = sorted(rows, key=lambda r: r["date"])
    if not rows:
        return {}
    closes = [float(r["close"]) for r in rows]
    vol = [lots(float(r.get("Trading_Volume", 0))) for r in rows]
    return {
        "date": rows[-1]["date"],
        "close": round(closes[-1], 2),
        "chg_1d_pct": pct(closes[-1], closes[-2]) if len(closes) > 1 else None,
        "chg_5d_pct": pct(closes[-1], closes[-6]) if len(closes) > 5 else None,
        "chg_20d_pct": pct(closes[-1], closes[-21]) if len(closes) > 20 else None,
        "volume_lots": vol[-1],
        "volume_vs_20d_avg": round(vol[-1] / (sum(vol[-20:]) / len(vol[-20:])), 2) if vol[-20:] and sum(vol[-20:]) else None,
        # 半年線 120 日、年線 240 日（交易日計）；歷史不足整段時留 None，不以短段充數
        "volume_vs_120d_avg": round(vol[-1] / (sum(vol[-120:]) / 120), 2) if len(vol) >= 120 and sum(vol[-120:]) else None,
        "volume_vs_240d_avg": round(vol[-1] / (sum(vol[-240:]) / 240), 2) if len(vol) >= 240 and sum(vol[-240:]) else None,
    }


def build_revenue(rows: list[dict]) -> dict:
    # 以「營收所屬年月」為 key（FinMind 的 date 是公布月份，revenue_year/month 才是實際月份）
    m: dict[tuple[int, int], float] = {}
    for r in rows:
        y, mo = int(r.get("revenue_year", 0)), int(r.get("revenue_month", 0))
        if y and mo:
            m[(y, mo)] = float(r["revenue"])
    if not m:
        return {}
    keys = sorted(m)
    y, mo = keys[-1]
    prev_mo = (y, mo - 1) if mo > 1 else (y - 1, 12)

    def yoy(k):
        return pct(m.get(k), m.get((k[0] - 1, k[1])))

    ytd = sum(m.get((y, i), 0) for i in range(1, mo + 1))
    ytd_prev = sum(m.get((y - 1, i), 0) for i in range(1, mo + 1))
    last3 = [k for k in keys[-3:]]
    yoys3 = [v for v in (yoy(k) for k in last3) if v is not None]
    hist = [{"month": f"{k[0]}-{k[1]:02d}", "revenue_100m_twd": round(m[k] / 1e8, 1), "yoy_pct": yoy(k)} for k in keys[-13:]]
    return {
        "month": f"{y}-{mo:02d}",
        "revenue_100m_twd": round(m[(y, mo)] / 1e8, 1),
        "yoy_pct": yoy((y, mo)),
        "mom_pct": pct(m[(y, mo)], m.get(prev_mo)),
        "ytd_yoy_pct": pct(ytd, ytd_prev) if ytd_prev else None,
        "avg_yoy_3m_pct": round(sum(yoys3) / len(yoys3), 2) if yoys3 else None,
        "history": hist,
    }


def signals(inst: dict, margin: dict, rev: dict) -> list[str]:
    s = []
    if inst:
        st = inst["foreign_streak"]
        if st >= 3:
            s.append(f"外資連 {st} 日買超")
        elif st <= -3:
            s.append(f"外資連 {-st} 日賣超")
        if inst["foreign_20d"] < 0 and inst["foreign_5d"] > 0:
            s.append("外資 20 日淨賣但近 5 日轉買")
        elif inst["foreign_20d"] > 0 and inst["foreign_5d"] < 0:
            s.append("外資 20 日淨買但近 5 日轉賣")
    if margin and margin.get("margin_chg_20d_pct") is not None and margin["margin_chg_20d_pct"] >= 10:
        s.append(f"融資 20 日增加 {margin['margin_chg_20d_pct']}%，散戶槓桿升溫")
    if rev:
        if rev.get("yoy_pct") is not None and rev.get("avg_yoy_3m_pct") is not None:
            if rev["yoy_pct"] < rev["avg_yoy_3m_pct"] - 10:
                s.append("月營收年增率明顯低於近 3 月平均，動能放緩")
            elif rev["yoy_pct"] > rev["avg_yoy_3m_pct"] + 10:
                s.append("月營收年增率明顯高於近 3 月平均，動能加速")
        if rev.get("yoy_pct") is not None and rev["yoy_pct"] < 0:
            s.append("月營收年減")
    return s


# ---------------------------------------------------------------- markdown
def fmt(v, suffix=""):
    if v is None:
        return "—"
    if isinstance(v, int):
        return f"{v:+,}{suffix}"
    return f"{v:+,.2f}{suffix}"


def to_markdown(report: dict) -> str:
    out = [f"## 台股半導體監控（{report['generated_at_tw'][:10]}）",
           f"資料基準日（各股最後收盤日最大值）：{report.get('data_as_of') or 'N/A'}；產生時間：{report['generated_at_tw']}（台北）", ""]
    tpv = report.get("taiex_price_volume") or {}
    if tpv:
        out.append(f"加權指數價量四象限（{tpv['date']}，狀態摘要）：{tpv['detail']} — {tpv['interpretation']}（2026-11-09 驗證：無擇時價值）")
        out.append("")
    mb = report.get("market_breadth") or {}
    if mb:
        out.append(f"大盤寬度（{mb['date']}，狀態摘要）：上漲 {mb['up']:,} 家／下跌 {mb['down']:,} 家，上漲占比 {mb['up_share']:.1%} — {mb['interpretation']}（2026-11-09 驗證：1,417 個交易日，無擇時價值）")
        out.append("")
    for sid, d in report["stocks"].items():
        p, i, mg, rv = d.get("price", {}), d.get("institutional", {}), d.get("margin", {}), d.get("revenue", {})
        out.append(f"### {sid} {d['name']}")
        if (d.get("profile") or {}).get("description"):
            out.append(f"_{d['profile'].get('industryType', '')}｜{d['profile']['description']}_")
        if p:
            out.append(f"- 收盤 {p['close']:,}（日 {fmt(p['chg_1d_pct'], '%')}｜5日 {fmt(p['chg_5d_pct'], '%')}｜20日 {fmt(p['chg_20d_pct'], '%')}）")
        pv = d.get("price_volume") or {}
        if pv:
            out.append(f"- 價量四象限（{pv['date']}，狀態摘要）：{pv['detail']} — {pv['interpretation']}（2026-11-09 驗證：無擇時價值）")
        if i:
            L = i["latest"]
            out.append(f"- 法人（{i['date']}，張）：外資 {L['foreign']:+,}｜投信 {L['trust']:+,}｜自營 {L['dealer']:+,}｜合計 {L['total']:+,}")
            out.append(f"- 外資累計：5日 {i['foreign_5d']:+,}｜20日 {i['foreign_20d']:+,}｜連續 {i['foreign_streak']:+d} 日")
        if mg:
            out.append(f"- 融資餘額 {mg['margin_balance']:,} 張（日 {fmt(mg['margin_chg_1d'])}｜5日 {fmt(mg['margin_chg_5d'])}｜20日 {fmt(mg['margin_chg_20d_pct'], '%')}）；券資比 {mg['short_margin_ratio_pct'] if mg['short_margin_ratio_pct'] is not None else '—'}%")
        if rv:
            out.append(f"- 月營收 {rv['month']}：{rv['revenue_100m_twd']:,} 億元；YoY {fmt(rv['yoy_pct'], '%')}｜MoM {fmt(rv['mom_pct'], '%')}｜累計 YoY {fmt(rv['ytd_yoy_pct'], '%')}")
        if d.get("signals"):
            out.append("- ⚠️ " + "；".join(d["signals"]))
        pulse = (d.get("compare") or {}).get("pulse") or {}
        if pulse:
            out.append(f"- 💡 {pulse['headline']}")
            out += [f"  - {b}" for b in pulse["bullets"]]
        it = d.get("intraday") or {}
        if it.get("open30"):
            out.append(f"- 開盤 30 分（{it['date']}）：{it['open30']['label']} — " + "；".join(it["open30"]["reads"]))
            out.append(f"- 尾盤 30 分：{it['tail30']['label']} — " + "；".join(it["tail30"]["reads"]))
        an = d.get("analysis") or {}
        if an:
            tone = {"bull": "▲偏多", "bear": "▼偏空", "neutral": "・中性"}
            out.append(f"- **綜合判讀：{an['overall']}** — {an['summary']}")
            for sct in an["sections"]:
                out.append(f"  - {tone[sct['tone']]} {sct['area']}：{sct['text']}")
            if an.get("watch"):
                out.append(f"  - 觀察價位：{'、'.join(an['watch'])}")
        out.append("")
    out.append("_資料來源：FinMind、Yahoo Finance。規則式自動判讀，僅供研究參考，不構成投資建議。_")
    return "\n".join(out)


# ---------------------------------------------------------------- main
def fetch_yahoo_close(symbol: str, period: str = "6y"):
    """ADR / 匯率收盤序列；yfinance 沒裝或失敗就回 None，不影響其他資料。"""
    try:
        import yfinance as yf
        df = yf.download(symbol, period=period, progress=False, auto_adjust=False)
        s = df["Close"]
        if hasattr(s, "columns"):
            s = s.iloc[:, 0]
        s.index = s.index.tz_localize(None) if getattr(s.index, "tz", None) else s.index
        return s.dropna()
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"Yahoo {symbol}: {e}") from e


def fetch_yahoo_ohlc(symbol: str, period: str = "2y"):
    """日線開盤／收盤／成交量（例如 ^TWII；實測與證交所加權指數開收盤一致）。
    volume 一併回傳；overnight_gap 只取 open/close，不受影響。
    注意：加權四象限的量不再用此欄（改用 TWSE FMTQIK 成交金額，見 price_volume_taiex）。"""
    import yfinance as yf
    df = yf.download(symbol, period=period, progress=False, auto_adjust=False)
    if hasattr(df.columns, "levels"):
        df.columns = df.columns.get_level_values(0)
    df.index = df.index.tz_localize(None) if getattr(df.index, "tz", None) else df.index
    return df.rename(columns=str.lower)[["open", "close", "volume"]].dropna()


def price_volume(px: pd.DataFrame) -> dict:
    """日 K 價量四象限（狀態摘要，非訊號）。直接呼叫 price_volume_analysis 模組，
    邏輯不在此處重寫。px 為日線 DataFrame（小寫 close/volume 欄位、日期索引）。
    資料不足（<20 根）或欄位不符時回 {}，前端不顯示。
    驗證狀態（2026-11-09）：台積電 1,358 天、加權 1,357 天，無擇時價值。"""
    res = analyze_price_volume(pd.DataFrame({"Close": px["close"], "Volume": px["volume"]}))
    if res.get("status") != "ok":
        return {}
    res["date"] = str(px.index[-1].date())
    return res


def fetch_twse_fmtqik_turnover(months: int = 6) -> pd.DataFrame:
    """證交所 FMTQIK 每日市場成交資訊：成交金額（大盤看金額，個股才看張數）。
    回傳日期索引 DataFrame，欄位 turnover（元）／close（加權指數收盤）。
    2026-11-11 改用：加權四象限的量原取 Yahoo ^TWII 日線 Volume，Yahoo 在當日
    收盤數據寫入前先填 0，2026-11-10 管線 14:35 跑時量仍為 0，量比誤顯示 0.00 倍，
    且 0 恆滿足量縮判定（< 均量×0.95），象限也被迫判成價漲量縮。"""
    today = date.today()
    frames = []
    y, m = today.year, today.month
    for _ in range(months):
        url = ("https://www.twse.com.tw/exchangeReport/FMTQIK"
               f"?response=json&date={y}{m:02d}01")
        r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        j = r.json()
        if j.get("stat") != "OK":
            raise RuntimeError(f"FMTQIK {y}-{m:02d}: stat={j.get('stat')}")
        rows = []
        for d in j.get("data") or []:
            roc = d[0].split("/")
            rows.append({
                "date": pd.Timestamp(int(roc[0]) + 1911, int(roc[1]), int(roc[2])),
                "turnover": float(d[2].replace(",", "")),
                "close": float(d[4].replace(",", "")),
            })
        if rows:
            frames.append(pd.DataFrame(rows).set_index("date"))
        m -= 1
        if m == 0:
            m, y = 12, y - 1
        time.sleep(0.5)
    if not frames:
        raise RuntimeError("FMTQIK: 無資料")
    df = pd.concat(frames).sort_index()
    return df[~df.index.duplicated(keep="last")]


def price_volume_taiex(twii: pd.DataFrame) -> dict:
    """加權指數日 K 價量四象限：收盤價取 Yahoo ^TWII（與證交所開收盤一致），
    量取 TWSE FMTQIK 官方成交金額。兩序列按日期對齊取交集；若 FMTQIK 當日尚未
    公布，卡片日期退為最近兩者皆有的交易日（卡片自帶日期，不會靜默落後）。"""
    fmt = fetch_twse_fmtqik_turnover()
    px = pd.DataFrame({"close": twii["close"], "volume": fmt["turnover"]}).dropna()
    res = price_volume(px)
    if res:
        res["volume_source"] = "TWSE FMTQIK 成交金額"
    return res


def tsm_postmarket(symbol: str = "TSM") -> dict | None:
    """
    美股盤後（16:00–20:00 美東）最新價相對正規收盤的漲跌。
    台北 06:20 約為美東 17:20（盤後進行中），08:40 約為 19:40；取當下最新一根。
    """
    import pandas as pd
    import yfinance as yf
    h = yf.Ticker(symbol).history(period="5d", interval="15m", prepost=True, auto_adjust=False)
    if h is None or h.empty:
        return None
    h.index = h.index.tz_convert("America/New_York")
    last_day = max(h.index.date)
    g = h[h.index.date == last_day]
    reg = g.between_time("09:30", "15:45")
    post = g.between_time("16:00", "20:00")
    if reg.empty or post.empty:
        return None
    rc, lp = float(reg["Close"].iloc[-1]), float(post["Close"].iloc[-1])
    end = post.index[-1] + pd.Timedelta(minutes=15)
    return {"us_date": str(last_day), "reg_close": round(rc, 2), "last": round(lp, 2),
            "time_et": end.strftime("%H:%M"), "pct": round((lp / rc - 1) * 100, 2)}


def fetch_yahoo_close_filled(symbol: str, period: str = "6y"):
    """
    日收盤＋用 15 分 K 補上 Yahoo 還沒發布的最新一天。
    實測 10/30：TSM 10/29 的日 K 到台北 09:10 都還沒出現（09:58 才有），盤前預警因此用到前一天的資料。
    只補「已收完」的美國日期：早於紐約今天，或紐約今天且最後一根 ≥ 15:45。
    """
    s = fetch_yahoo_close(symbol, period)
    import pandas as pd
    # 美股盤中執行時（例如晚上手動更新），Yahoo 日 K 最後一根是「還在交易中」的今天，不能當收盤用
    now_ny = pd.Timestamp.now(tz="America/New_York")
    if len(s) and s.index[-1].date() == now_ny.date() and now_ny.hour * 60 + now_ny.minute < 16 * 60 + 15:
        s = s.iloc[:-1]
    try:
        import yfinance as yf
        h = yf.Ticker(symbol).history(period="5d", interval="15m", auto_adjust=False)
        if h is None or h.empty:
            return s
        idx = h.index.tz_convert("America/New_York") if getattr(h.index, "tz", None) else h.index
        c = pd.Series(h["Close"].values, index=idx).dropna()
        ny_today = now_ny.date()
        last = s.index[-1].date() if len(s) else None
        add = {}
        for d, g in c.groupby(c.index.date):
            if last is not None and d <= last:
                continue
            done = d < ny_today or ((g.index[-1].hour * 60 + g.index[-1].minute) >= 15 * 60 + 45
                                    and now_ny.hour * 60 + now_ny.minute >= 16 * 60 + 15)
            if done:
                add[pd.Timestamp(d)] = float(g.iloc[-1])
        if add:
            s = pd.concat([s, pd.Series(add)]).sort_index()
            print(f"Yahoo {symbol}: 日 K 尚未更新，以 15 分 K 補上 {', '.join(str(k.date()) for k in add)}")
    except Exception as e:  # noqa: BLE001  補值失敗就用原本的日 K
        print(f"Yahoo {symbol} 15 分 K 補值失敗：{e}")
    return s


def fetch_yahoo_intraday(sid: str):
    """台股 5 分 K（近 60 日）。上市用 .TW，查不到再試上櫃 .TWO。index 轉成台北時間（無時區）。"""
    import pandas as pd
    import yfinance as yf
    for suffix in (".TW", ".TWO"):
        df = yf.download(f"{sid}{suffix}", interval="5m", period="60d", progress=False, auto_adjust=False)
        if df is None or df.empty:
            continue
        if hasattr(df.columns, "levels"):
            df.columns = df.columns.get_level_values(0)
        df = df.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna()
        idx = df.index
        if getattr(idx, "tz", None) is not None:
            idx = idx.tz_convert("Asia/Taipei").tz_localize(None)
        df.index = idx
        return df[~df.index.duplicated()].sort_index()
    raise RuntimeError(f"Yahoo 找不到 {sid}.TW / {sid}.TWO 的 5 分 K")


CNYES_UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 Chrome/126 Safari/537.36"}


def fetch_cnyes_profile(sid: str) -> dict:
    """鉅亨網公司資料：主要經營業務、產業別、董事長等。"""
    r = requests.get(f"https://marketinfo.api.cnyes.com/mi/api/v1/TWS:{sid}:STOCK/info", headers=CNYES_UA, timeout=20)
    r.raise_for_status()
    d = r.json().get("data") or {}
    keep = ("companyName", "industryType", "stockType", "description", "president", "generalManager", "listingDateS", "startAtS")
    return {k: d.get(k) for k in keep if d.get(k)}


def fetch_cnyes_quote(sid: str) -> dict:
    """鉅亨網報價：漲停／跌停（官方價）。欄位是數字代碼：75 漲停、76 跌停、200067 成交額。"""
    r = requests.get(f"https://ws.api.cnyes.com/ws/api/v1/quote/quotes/TWS:{sid}:STOCK", headers=CNYES_UA, timeout=20)
    r.raise_for_status()
    q = (r.json().get("data") or [{}])[0]
    return {"limit_up": q.get("75"), "limit_down": q.get("76"), "turnover": q.get("200067")}


def fetch_fugle_quote(sid: str) -> dict:
    """
    富果 Fugle 盤中報價（免費 Basic 方案）：累計內盤／外盤成交量。
    每晚收盤後呼叫，取得的是當日最終累計值。沒有 FUGLE_API_KEY 就略過。
    """
    key = os.getenv("FUGLE_API_KEY", "").strip()
    if not key:
        return {}
    r = requests.get(f"https://api.fugle.tw/marketdata/v1.0/stock/intraday/quote/{sid}",
                     headers={"X-API-KEY": key}, timeout=20)
    r.raise_for_status()
    q = r.json()
    t = q.get("total") or {}
    out = {"date": q.get("date"), "at_bid": t.get("tradeVolumeAtBid"), "at_ask": t.get("tradeVolumeAtAsk"),
           "volume": t.get("tradeVolume"), "transactions": t.get("transaction"),
           # 收盤當下的五檔（盤中變化看不到）
           "bids": [{"price": b.get("price"), "size": b.get("size")} for b in (q.get("bids") or [])[:5]],
           "asks": [{"price": a.get("price"), "size": a.get("size")} for a in (q.get("asks") or [])[:5]]}
    # 分價量表：每個價位的成交量與內外盤（同一方案、一次請求）
    try:
        rv = requests.get(f"https://api.fugle.tw/marketdata/v1.0/stock/intraday/volumes/{sid}",
                          headers={"X-API-KEY": key}, timeout=20)
        rv.raise_for_status()
        out["volumes"] = [{"price": v.get("price"), "volume": v.get("volume"), "at_bid": v.get("volumeAtBid"),
                           "at_ask": v.get("volumeAtAsk")} for v in (rv.json().get("data") or [])]
    except Exception as e:  # noqa: BLE001
        out["volumes_error"] = str(e)
    return out


def fetch_cnyes_news(name: str, limit: int = 15, days: int = 7) -> list[dict]:
    """鉅亨網新聞快訊：以公司簡稱搜尋（用代號會搜到不相干的數字）。"""
    r = requests.get("https://ess.api.cnyes.com/ess/api/v1/news/keyword",
                     params={"q": name, "limit": limit, "page": 1}, headers=CNYES_UA, timeout=20)
    r.raise_for_status()
    cutoff = time.time() - days * 86400
    out = []
    for it in (r.json().get("data") or {}).get("items", []):
        ts = it.get("publishAt") or 0
        title = (it.get("title") or "").strip()
        if not title or ts < cutoff or name not in (title + (it.get("summary") or "")):
            continue
        out.append({"date": datetime.fromtimestamp(ts, TZ_TW).strftime("%m-%d %H:%M"), "title": title,
                    "summary": (it.get("summary") or "").replace("&#10;", " ")[:120],
                    "link": f"https://news.cnyes.com/news/id/{it.get('newsId')}", "source": "鉅亨網"})
    return out


def fetch_news(sid: str, today: date, token: str | None, fetcher, days: int = 3) -> list[dict]:
    """FinMind 新聞一次只能查一天；抓最近幾天並去重。"""
    seen, out = set(), []
    for i in range(days):
        day = (today - timedelta(days=i)).isoformat()
        try:
            rows = fetcher("TaiwanStockNews", sid, day, token, end=day)
        except TypeError:  # 測試用的 fetcher 不支援 end
            rows = fetcher("TaiwanStockNews", sid, day, token)
        for r in rows:
            t = (r.get("title") or "").strip()
            if t and t not in seen:
                seen.add(t)
                out.append({"date": str(r.get("date", ""))[:16], "title": t,
                            "source": r.get("source", ""), "link": r.get("link", "")})
    return sorted(out, key=lambda x: x["date"], reverse=True)[:8]


LS_PRICE_FROM = "2020-08-01"   # 2021/10 起重播需要先有 200 日線
LS_FUT_FROM = "2021-08-01"


def run(stock_ids: list[str], token: str | None, today: date | None = None, fetcher=fetch,
        yahoo=fetch_yahoo_close, names: dict[str, str] | None = None, yahoo_fill=None,
        intraday_fetch=fetch_yahoo_intraday, cnyes_profile=fetch_cnyes_profile,
        cnyes_quote=fetch_cnyes_quote, cnyes_news=fetch_cnyes_news, fugle_quote=fetch_fugle_quote) -> dict:
    today = today or datetime.now(TZ_TW).date()
    ago = lambda days: (today - timedelta(days=days)).isoformat()  # noqa: E731
    stocks = {}
    px2330 = None
    tsm2330 = None
    errors = []

    def get(sid, dataset, start):
        try:
            return fetcher(dataset, sid, start, token)
        except Exception as e:  # noqa: BLE001 — 單一資料集失敗不影響其他
            errors.append(f"{sid}/{dataset}: {e}")
            return []

    def get_years(sid, dataset, start, position_only=False):
        """長期資料分年抓，避免單次回應過大"""
        out = []
        y0, y1 = int(start[:4]), today.year
        for yy in range(y0, y1 + 1):
            a = start if yy == y0 else f"{yy}-01-01"
            try:
                rows = fetcher(dataset, sid, a, token, end=f"{yy}-12-31")
            except Exception as e:  # noqa: BLE001
                errors.append(f"{sid}/{dataset}/{yy}: {e}")
                continue
            out += [r for r in rows if not position_only or r.get("trading_session", "position") == "position"]
        seen, uniq = set(), []
        for r in out:                       # 跨年重疊或重複回傳時去重
            k = tuple(sorted((k, str(v)) for k, v in r.items()))
            if k not in seen:
                seen.add(k)
                uniq.append(r)
        return uniq

    def safe(label, fn, default):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            errors.append(f"{label}: {e}")
            return default

    # 大盤期權（一次）：台指期未平倉、法人台指期部位、TXO 未平倉
    futopt_info = get("", "TaiwanFutOptDailyInfo", ago(10))
    market = {}
    tx_inst_rows = []
    tx_rows = get("TX", "TaiwanFuturesDaily", ago(100))   # 100 天：季線與 60 日前低
    tx_dates = sorted({r["date"] for r in tx_rows if r.get("trading_session") == "position" and r.get("open_interest")})
    if tx_dates:
        def txo_day(day):
            try:
                return fetcher("TaiwanOptionDaily", "TXO", day, token, end=day)
            except Exception as e:  # noqa: BLE001
                errors.append(f"TXO/{day}: {e}")
                return []
        txo_rows = txo_day(tx_dates[-1]) + (txo_day(tx_dates[-2]) if len(tx_dates) > 1 else [])
        tx_inst_rows = get_years("TX", "TaiwanFuturesInstitutionalInvestors", LS_FUT_FROM)   # 長波段外資部位訊號
        market = safe("market/futopt", lambda: ta.market_futopt(
            tx_rows, tx_inst_rows,
            [r for r in txo_rows if r["date"] == tx_dates[-1]], [r for r in txo_rows if r["date"] != tx_dates[-1]],
            get("TXO", "TaiwanOptionInstitutionalInvestors", ago(10))), {})
        if market:
            def _mk_structure():
                tdf = ta.futures_ohlc(tx_rows)
                rel = float(tdf["volume"].iloc[-1] / tdf["volume"].tail(20).mean()) if len(tdf) >= 20 else None
                return ta.structure_map(tdf, None, round(rel, 2) if rel else None, txo_rows, market.get("tx"), "index")
            market["structure"] = safe("market/structure", _mk_structure, {})

    for sid in stock_ids:
        d = {"name": (names or {}).get(sid) or NAMES.get(sid, sid)}
        price_rows = get(sid, "TaiwanStockPrice", LS_PRICE_FROM)   # 長波段從 2021/10 重播，需要更早的 200 日線
        inst_rows = get(sid, "TaiwanStockInstitutionalInvestorsBuySell", ago(420))   # 420 天：供 YoY 比較
        margin_rows = get(sid, "TaiwanStockMarginPurchaseShortSale", ago(400))
        fin_rows = get(sid, "TaiwanStockFinancialStatements", ago(2 * 365))
        bs_rows = get(sid, "TaiwanStockBalanceSheet", ago(365))
        rev_rows = get(sid, "TaiwanStockMonthRevenue", date(today.year - 2, 1, 1).isoformat())
        per_rows = get(sid, "TaiwanStockPER", ago(5 * 365))
        short_rows = get(sid, "TaiwanDailyShortSaleBalances", ago(120))

        d["price"] = build_price(price_rows)
        d["institutional"] = build_institutional(inst_rows)
        d["margin"] = build_margin(margin_rows)
        d["revenue"] = build_revenue(rev_rows)
        d["signals"] = signals(d["institutional"], d["margin"], d["revenue"])

        px = ta.price_frame(price_rows)
        d["price_volume"] = safe(f"{sid}/price_volume", lambda: price_volume(px), {}) if not px.empty else {}
        d["kline"] = safe(f"{sid}/kline", lambda: ta.kline_sets(px), {}) if not px.empty else {}
        d["indicators"] = safe(f"{sid}/indicators", lambda: ta.indicators(px), {}) if not px.empty else {}
        d["chips"] = safe(f"{sid}/chips", lambda: ta.cost_distribution(px), {}) if not px.empty else {}
        d["flows"] = safe(f"{sid}/flows", lambda: ta.fund_flows(inst_by_day(inst_rows)), {})
        d["short"] = safe(f"{sid}/short", lambda: ta.short_data(short_rows), {})
        d["valuation"] = safe(f"{sid}/valuation", lambda: ta.valuation(per_rows), {})
        d["adr"] = {}
        adr_s = fx_s = None
        adr_ratio = 5
        if sid in ADR and not px.empty:
            sym, adr_ratio = ADR[sid]
            adr_s = safe(f"{sid}/adr_px", lambda: yahoo(sym), None)
            fx_s = safe(f"{sid}/fx", lambda: yahoo("TWD=X"), None)
            if adr_s is not None and fx_s is not None:
                d["adr"] = safe(f"{sid}/adr", lambda: {"symbol": sym, **ta.adr_premium(px["close"], adr_s, fx_s, adr_ratio)}, {})
        if sid == "2330" and adr_s is not None and not px.empty:
            # 盤前預警需要「昨夜」美股收盤：用會補最新一天的版本（測試時沿用注入的 yahoo）
            yf_fill = yahoo_fill or (fetch_yahoo_close_filled if yahoo is fetch_yahoo_close else yahoo)
            tsm_s = safe(f"{sid}/tsm_fill", lambda: yf_fill(ADR[sid][0]), None)
            dxy_s = safe(f"{sid}/dxy", lambda: yf_fill("DX-Y.NYB"), None)
            post = safe(f"{sid}/tsm_post", lambda: tsm_postmarket(ADR[sid][0]), None) if yahoo is fetch_yahoo_close else None
            night = safe(f"{sid}/night", lambda: ta.night_session(tx_rows), None)
            tsm2330 = tsm_s if tsm_s is not None else adr_s
            d["foreign_warning"] = safe(f"{sid}/foreign_warning", lambda: ta.foreign_sell_warning(
                px, inst_by_day(inst_rows), tsm_s if tsm_s is not None else adr_s, dxy_s, night, post), {}) if dxy_s is not None else {}
        d["profile"] = safe(f"{sid}/profile", lambda: cnyes_profile(sid), {})
        cq = safe(f"{sid}/cnyes_quote", lambda: cnyes_quote(sid), {})
        d["quote"] = safe(f"{sid}/quote", lambda: ta.quote_detail(price_rows, px, fin_rows, bs_rows, d["valuation"], cq), {}) if not px.empty else {}
        fq = safe(f"{sid}/fugle", lambda: fugle_quote(sid), {})
        if d["quote"] and fq.get("at_bid") is not None and fq.get("date") == d["quote"].get("date"):
            ib, oa = int(fq["at_bid"]), int(fq["at_ask"])
            d["quote"].update({"inner_volume": ib, "outer_volume": oa, "fugle_volume": fq.get("volume"),
                               "transactions": fq.get("transactions"), "book_bids": fq.get("bids"), "book_asks": fq.get("asks"),
                               "price_volumes": fq.get("volumes"),
                               "outer_ratio_pct": round(oa / (ib + oa) * 100, 1) if ib + oa else None})
        if d["quote"].get("outer_ratio_pct") is not None:
            d["quote"]["orderflow"] = safe(f"{sid}/orderflow", lambda: ta.orderflow_read(d["quote"], None, d["institutional"]), {})
        sh_rows = get(sid, "TaiwanStockShareholding", ago(10))
        shares = next((float(r["NumberOfSharesIssued"]) for r in reversed(sh_rows) if r.get("NumberOfSharesIssued")), None)
        if not shares and (d["quote"] or {}).get("shares_10k"):
            shares = d["quote"]["shares_10k"] * 1e4
        d["turnover"] = safe(f"{sid}/turnover", lambda: ta.turnover_read(px, shares), {}) if not px.empty else {}
        if d["turnover"] and sh_rows and sh_rows[-1].get("ForeignInvestmentSharesRatio") is not None:
            d["turnover"]["foreign_ratio_pct"] = float(sh_rows[-1]["ForeignInvestmentSharesRatio"])
        fut_code, opt_code = ta.futopt_codes(futopt_info, d["name"])
        d["futopt"] = {"futures_code": fut_code, "options_code": opt_code}
        fut_rows = get_years(fut_code, "TaiwanFuturesDaily", LS_FUT_FROM, position_only=True) if fut_code else []   # 長波段重播
        if fut_code:
            d["futopt"]["futures"] = safe(f"{sid}/futures", lambda: ta.stock_futures(
                [r for r in fut_rows if r["date"] >= ago(60)], px["close"] if not px.empty else None), {})
        opt_rows = get(opt_code, "TaiwanOptionDaily", ago(14)) if opt_code else []
        if opt_code:
            d["futopt"]["options"] = safe(f"{sid}/options", lambda: ta.stock_options(
                opt_rows, float(px["close"].iloc[-1]) if not px.empty else None), {})
        d["structure"] = safe(f"{sid}/structure", lambda: ta.structure_map(
            px, d["chips"], (d["turnover"] or {}).get("rel_20d"), opt_rows, d["futopt"].get("futures"), "stock",
            validated=(sid == "2330")), {}) if not px.empty else {}
        if d["futopt"].get("futures"):
            d["futopt"]["futures"]["build_signal"] = ta.oi_build_signal(
                d["futopt"]["futures"], (d["turnover"] or {}).get("rel_20d"), validated=(sid == "2330"))
        d["macd_rsi"] = safe(f"{sid}/macd_rsi", lambda: ta.macd_rsi_combo(
            px, (d["futopt"].get("futures") or {}).get("oi_chg_5d_pct")), {}) if not px.empty else {}
        def _ls():
            cdf = None
            if fut_rows:
                fd = pd.DataFrame(fut_rows)
                fd = fd[(fd.get("trading_session") == "position") & fd["contract_date"].astype(str).str.fullmatch(r"\d{6}")]
                if not fd.empty:
                    cdf = fd.groupby("date")["open_interest"].sum()
                    cdf = cdf[cdf > 0]
            fnet = None
            if tx_inst_rows:
                ti = pd.DataFrame(tx_inst_rows)
                ti = ti[ti["institutional_investors"] == "外資"]
                if not ti.empty:
                    fnet = (ti.set_index("date")["long_open_interest_balance_volume"] - ti.set_index("date")["short_open_interest_balance_volume"]).sort_index()
            return ta.long_swing(px, adr_s, fx_s, adr_ratio, cdf, fnet, validated=(sid == "2330"))
        d["long_swing"] = safe(f"{sid}/long_swing", _ls, {}) if not px.empty else {}
        d["compare"] = safe(f"{sid}/compare", lambda: ta.comparisons(inst_by_day(inst_rows), margin_rows), {})
        if d["compare"]:
            d["compare"]["pulse"] = safe(f"{sid}/pulse", lambda: ta.chip_pulse(d["compare"], (d.get("quote") or {}).get("volume_lots")), {})
        d["cnyes_news"] = safe(f"{sid}/cnyes_news", lambda: cnyes_news(d["name"]), [])
        d["news"] = safe(f"{sid}/news", lambda: fetch_news(sid, today, token, fetcher), [])
        bars5 = safe(f"{sid}/intraday_bars", lambda: intraday_fetch(sid), None) if not px.empty else None
        d["intraday"] = safe(f"{sid}/intraday", lambda: ta.intraday(bars5, px, d["chips"]), {}) if bars5 is not None else {}
        d["momentum15"] = safe(f"{sid}/momentum15", lambda: ta.momentum15(bars5, px), {}) if bars5 is not None else {}
        if d["quote"].get("outer_ratio_pct") is not None:
            d["quote"]["orderflow"] = safe(f"{sid}/orderflow", lambda: ta.orderflow_read(
                d["quote"], d["intraday"], d["institutional"], px), {})
        d["analysis"] = safe(f"{sid}/analysis", lambda: ta.analysis(
            d["indicators"], d["chips"], d["flows"], d["margin"], d["short"],
            d["revenue"], d["valuation"], d["adr"], d["intraday"], d["quote"]), {})
        stocks[sid] = d
        if sid == "2330" and not px.empty:
            px2330 = px
    # 隔夜費半 → 開盤跳空（加權指數＋台積電）；只在正式執行時抓 Yahoo（測試注入假 yahoo 時略過）
    overnight = {}
    taiex_price_volume = {}
    market_breadth = {}
    if yahoo is fetch_yahoo_close:
        sox_s = safe("overnight/sox", lambda: fetch_yahoo_close_filled("^SOX"), None)
        twii = safe("overnight/twii", lambda: fetch_yahoo_ohlc("^TWII"), None)
        frames = {"taiex": twii, "2330": px2330[["open", "close"]] if px2330 is not None else None}
        overnight = safe("overnight", lambda: ta.overnight_gap(sox_s, frames), {}) if sox_s is not None else {}
        # 台積電：ADR＋台指期夜盤缺口模型（夜盤歷史抓約 400 天，用來估 80% 區間）
        if px2330 is not None and tsm2330 is not None:
            night_hist = safe("overnight/night_hist", lambda: ta.night_session(get("TX", "TaiwanFuturesDaily", ago(400))), None)
            ag = safe("overnight/adr_night", lambda: ta.adr_night_gap(px2330[["open", "close"]], tsm2330, night_hist), {})
            if ag:
                overnight.setdefault("items", {}).setdefault("2330", {})["adr_night"] = ag
        # 加權指數日 K 價量四象限（狀態摘要；量為 TWSE FMTQIK 官方成交金額）
        taiex_price_volume = safe("overnight/taiex_pv", lambda: price_volume_taiex(twii), {}) if twii is not None and not twii.empty else {}
        # 大盤寬度（狀態摘要；TWSE MI_INDEX 官方，股票口徑）
        market_breadth = safe("market_breadth", lambda: fetch_market_breadth(today), {})
    price_dates = [s.get("price", {}).get("date") for s in stocks.values() if s.get("price", {}).get("date")]
    return {
        "generated_at_tw": datetime.now(TZ_TW).isoformat(timespec="seconds"),
        "updatedAt": datetime.now(TZ_TW).strftime("%Y-%m-%d %H:%M (台北)"),
        "data_as_of": max(price_dates) if price_dates else None,
        "source": "FinMind（含期交所期權）, Yahoo Finance",
        "stocks": stocks,
        "market": market,
        "overnight": overnight,
        "taiex_price_volume": taiex_price_volume,
        "market_breadth": market_breadth,
        "errors": [redact(e) for e in errors],
    }


ROOT = Path(__file__).resolve().parent.parent
OUTPUTS_JSON = [ROOT / "etf-monitor" / "data" / "tw-semis.json", ROOT / "docs" / "reports" / "tw-semis.json"]
OUTPUT_MD = ROOT / "etf-monitor" / "TW_SEMIS.md"


def main() -> int:
    wl = load_watchlist()
    report = run([c for c, _ in wl], os.getenv("FINMIND_TOKEN") or None, names={c: n for c, n in wl if n})
    md = to_markdown(report)
    all_empty = all(not any(v for k, v in s.items() if k in ("price", "institutional", "margin", "revenue")) for s in report["stocks"].values())
    if report["errors"]:
        print("Errors:\n  " + "\n  ".join(report["errors"]), file=sys.stderr)
    if all_empty:
        # 第 3 步：全部失敗就不覆寫舊檔，避免前端變成空白；但要明確標 STALE，
        # 不能讓舊檔看起來像新報告。回傳錯誤碼讓 Actions 標紅。
        stale_path = ROOT / "etf-monitor" / "data" / "tw-semis-freshness.json"
        try:
            stale_path.parent.mkdir(parents=True, exist_ok=True)
            stale_path.write_text(json.dumps({
                "status": "stale",
                "generated_at_tw": datetime.now(TZ_TW).isoformat(timespec="seconds"),
                "reason": "All datasets empty — previous outputs kept, not updated.",
            }, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ STALE 標記寫入失敗：{exc}", file=sys.stderr)
        print("STALE: All datasets empty — previous outputs kept, NOT updated.", file=sys.stderr)
        return 1
    payload = json.dumps(report, ensure_ascii=False, indent=2)
    for path in OUTPUTS_JSON:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(payload, encoding="utf-8")
    OUTPUT_MD.write_text(md, encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())

