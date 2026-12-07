#!/usr/bin/env python3
"""每日動態影響因素快照，供日報 main.py 的 write_readme 使用。

每一列都帶自己的資料日期和來源。任一來源失敗時，該列寫「未驗證」，
絕不用舊數字冒充當日數字；全部失敗時，整節只寫未能取得，不偽造快照。
本模組不做買賣建議，不改任何分數或門檻。
"""

import datetime
import os
import re
import time
from zoneinfo import ZoneInfo

import requests

from redact import redact

FINMIND_URL = "https://api.finmindtrade.com/api/v4/data"
FOREIGN_NAMES = {"Foreign_Investor", "Foreign_Dealer_Self"}
SGT = ZoneInfo("Asia/Singapore")


def _pct(new, old):
    if new is None or old in (None, 0):
        return None
    return round((new / old - 1) * 100, 2)


def _fmt_pct(v):
    if v is None:
        return "—"
    return f"{v:+.2f}%"


def finmind_fetch(dataset, data_id, start, token=None, end=None, retries=2):
    params = {"dataset": dataset, "start_date": start}
    if data_id:
        params["data_id"] = data_id
    if end:
        params["end_date"] = end
    headers = {}
    if token:
        params["token"] = token
        headers["Authorization"] = f"Bearer {token}"
    last_err = None
    for attempt in range(retries + 1):
        try:
            r = requests.get(FINMIND_URL, params=params, headers=headers, timeout=30)
            r.raise_for_status()
            body = r.json()
            if body.get("status") not in (200, None):
                raise RuntimeError(f"{dataset}: {body.get('msg')}")
            return body.get("data", []) or []
        except Exception as e:  # noqa: BLE001
            last_err = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(redact(f"FinMind fetch failed for {dataset}/{data_id}: {last_err}"))


def yahoo_closes(symbol, period="10d"):
    """回傳 [(date, close)]，由舊到新；失敗時拋出例外，由呼叫端轉為未驗證。"""
    import yfinance as yf

    df = yf.download(symbol, period=period, progress=False, auto_adjust=False)
    if df is None or df.empty:
        raise RuntimeError(f"Yahoo {symbol}: empty")
    s = df["Close"]
    if hasattr(s, "columns"):
        s = s.iloc[:, 0]
    idx = s.index
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_localize(None)
    out = []
    for d, v in zip(idx, s):
        try:
            out.append((str(d.date()), float(v)))
        except (TypeError, ValueError):
            continue
    out = [(d, v) for d, v in out if v == v]
    if len(out) < 2:
        raise RuntimeError(f"Yahoo {symbol}: too few points")
    return out


def tsm_postmarket():
    """TSM 美股盤後（16:00-20:00 美東）最新價相對正規收盤的漲跌；非盤後時段回 None。"""
    try:
        import pandas as pd
        import yfinance as yf

        h = yf.Ticker("TSM").history(period="5d", interval="15m", prepost=True, auto_adjust=False)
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
        return {"us_date": str(last_day), "reg_close": round(rc, 2),
                "post_close": round(lp, 2), "chg_pct": round((lp / rc - 1) * 100, 2)}
    except Exception:  # noqa: BLE001
        return None


def _row(indicator, value, change, data_date, source, ok=True):
    return {"indicator": indicator, "value": value if ok else "未驗證",
            "change": change if ok else "—", "data_date": data_date if ok else "—",
            "source": source, "ok": ok}


def build_snapshot():
    """抓取各列最新值。任一列失敗就標未驗證，不讓整節垮掉。"""
    token = os.getenv("FINMIND_TOKEN") or None
    today = datetime.datetime.now(SGT).date()
    start30 = (today - datetime.timedelta(days=40)).isoformat()
    start10 = (today - datetime.timedelta(days=15)).isoformat()
    rows = []

    # 1. 隔夜美股：S&P 500、Nasdaq、SOX
    us_map = [("^GSPC", "隔夜美股 S&P 500"), ("^IXIC", "隔夜美股 Nasdaq"), ("^SOX", "隔夜美股費半 SOX")]
    for sym, name in us_map:
        try:
            s = yahoo_closes(sym)
            (d0, c0), (d1, c1) = s[-2], s[-1]
            rows.append(_row(name, f"{c1:,.2f}", _fmt_pct(_pct(c1, c0)), d1, "Yahoo Finance"))
        except Exception:  # noqa: BLE001
            rows.append(_row(name, None, None, None, "Yahoo Finance", ok=False))

    # 2. TSM ADR 收盤與盤後
    tsm_close = tsm_date = None
    try:
        s = yahoo_closes("TSM")
        (d0, c0), (d1, c1) = s[-2], s[-1]
        tsm_close, tsm_date = c1, d1
        rows.append(_row("TSM ADR 收盤", f"{c1:,.2f} 美元", _fmt_pct(_pct(c1, c0)), d1, "Yahoo Finance"))
    except Exception:  # noqa: BLE001
        rows.append(_row("TSM ADR 收盤", None, None, None, "Yahoo Finance", ok=False))
    post = tsm_postmarket()
    if post:
        rows.append(_row("TSM ADR 盤後（美東 16:00-20:00）",
                         f"{post['post_close']:,.2f} 美元", _fmt_pct(post["chg_pct"]),
                         post["us_date"], "Yahoo Finance 盤後 15 分 K"))

    # 3. 美元／台幣與台積電現貨、ADR 溢價
    twd_close = twd_date = None
    try:
        s = yahoo_closes("TWD=X")
        (d0, c0), (d1, c1) = s[-2], s[-1]
        twd_close, twd_date = c1, d1
        rows.append(_row("美元／台幣", f"{c1:.3f}", _fmt_pct(_pct(c1, c0)), d1, "Yahoo Finance"))
    except Exception:  # noqa: BLE001
        rows.append(_row("美元／台幣", None, None, None, "Yahoo Finance", ok=False))
    tw2330_close = tw2330_date = None
    try:
        s = yahoo_closes("2330.TW")
        (d0, c0), (d1, c1) = s[-2], s[-1]
        tw2330_close, tw2330_date = c1, d1
        rows.append(_row("台積電現貨收盤", f"{c1:,.0f}", _fmt_pct(_pct(c1, c0)), d1, "Yahoo Finance"))
    except Exception:  # noqa: BLE001
        rows.append(_row("台積電現貨收盤", None, None, None, "Yahoo Finance", ok=False))
    if tsm_close and twd_close and tw2330_close and tsm_date and tw2330_date:
        try:
            d_tsm = datetime.date.fromisoformat(tsm_date)
            d_tw = datetime.date.fromisoformat(tw2330_date)
            if abs((d_tsm - d_tw).days) <= 3:
                premium = (tsm_close * twd_close / 5) / tw2330_close - 1
                rows.append(_row("TSM ADR 溢價（ADR 價×匯率÷5 對現貨）",
                                 f"{premium * 100:+.1f}%", "—",
                                 f"ADR {tsm_date}／現貨 {tw2330_date}", "Yahoo Finance 換算"))
            else:
                rows.append(_row("TSM ADR 溢價（ADR 價×匯率÷5 對現貨）",
                                 None, None, None, "Yahoo Finance 換算", ok=False))
        except Exception:  # noqa: BLE001
            rows.append(_row("TSM ADR 溢價（ADR 價×匯率÷5 對現貨）",
                             None, None, None, "Yahoo Finance 換算", ok=False))
    else:
        rows.append(_row("TSM ADR 溢價（ADR 價×匯率÷5 對現貨）",
                         None, None, None, "Yahoo Finance 換算", ok=False))

    # 4. 台指期夜盤（FinMind TX TaiwanFuturesDaily）
    try:
        tx = finmind_fetch("TaiwanFuturesDaily", "TX", start10, token)
        # 契約月份只取 6 碼純月份（排除 202611/202612 這類價差契約，其 close 是價差不是價格）；
        # 每日取成交量最大的契約為近月。
        def _front(rs):
            outright = [r for r in rs if re.fullmatch(r"\d{6}", str(r.get("contract_date", "")))
                        and r.get("close")]
            if not outright:
                return None
            return max(outright, key=lambda r: float(r.get("volume") or 0))
        day_by_date = {}
        night_by_date = {}
        for r in tx:
            sess = r.get("trading_session", "position")
            if sess == "position":
                day_by_date[r["date"]] = day_by_date.get(r["date"], []) + [r]
            elif sess == "after_market":
                night_by_date[r["date"]] = night_by_date.get(r["date"], []) + [r]
        # FinMind 的 after_market 日期 D ＝ D-1 15:00 至 D 05:00 的夜盤，
        # 所以基準要用「夜盤開始前」那一個日盤（日期嚴格小於 D），而且同一契約月份；
        # 優先用結算價（與 night_open.py、TAIFEX 盤後一致），缺失才退回收盤價。
        # 不能直接拿最新日盤：盤後跑的時候最新日盤是 D 當天，發生在夜盤之後。
        nrow = _front(night_by_date[max(night_by_date)]) if night_by_date else None
        drow = None
        if nrow:
            prev_days = sorted(d for d in day_by_date if d < nrow["date"])
            if prev_days:
                same = [r for r in day_by_date[prev_days[-1]]
                        if str(r.get("contract_date")) == str(nrow.get("contract_date"))]
                drow = same[0] if same else None
        if drow and nrow:
            settle = float(drow.get("settlement_price") or 0)
            base, base_name = (settle, "結算價") if settle > 0 else (float(drow["close"]), "收盤價")
            nc = float(nrow["close"])
            rows.append(_row("台指期夜盤收盤",
                             f"{nc:,.0f}", _fmt_pct(_pct(nc, base)),
                             f"夜盤 {nrow['date']}（FinMind 以夜盤結束日標示）／基準日盤 {drow['date']}",
                             f"FinMind TX 期貨日資料（夜盤較前一日盤{base_name}，近月）"))
        else:
            raise RuntimeError("TX futures daily: missing day or night rows")
    except Exception:  # noqa: BLE001
        rows.append(_row("台指期夜盤收盤", None, None, None, "FinMind", ok=False))

    # 5. 外資台指期淨部位（FinMind，近月 proxy：最新一日未平倉量最大的契約月份）
    try:
        inst = finmind_fetch("TaiwanFuturesInstitutionalInvestors", "TX", start30, token)
        foreign = [r for r in inst if r.get("institutional_investors") == "外資"
                   and r.get("long_open_interest_balance_volume") is not None
                   and r.get("short_open_interest_balance_volume") is not None]
        if not foreign:
            raise RuntimeError("TX institutional: no foreign rows")
        dates = sorted({r["date"] for r in foreign})
        last_date = dates[-1]
        front = [r for r in foreign if r["date"] == last_date][0]
        net = float(front["long_open_interest_balance_volume"]) - float(front["short_open_interest_balance_volume"])
        prev_net = None
        if len(dates) >= 2:
            pr = [r for r in foreign if r["date"] == dates[-2]][0]
            prev_net = float(pr["long_open_interest_balance_volume"]) - float(pr["short_open_interest_balance_volume"])
        chg = f"{net - prev_net:+,.0f} 口" if prev_net is not None else "—"
        rows.append(_row("外資台指期淨部位",
                         f"{net:+,.0f} 口", chg, last_date, "FinMind"))
    except Exception:  # noqa: BLE001
        rows.append(_row("外資台指期淨部位",
                         None, None, None, "FinMind", ok=False))

    # 6. 台積電外資現貨（FinMind 2330，Foreign_Investor + Foreign_Dealer_Self）
    try:
        inst = finmind_fetch("TaiwanStockInstitutionalInvestorsBuySell", "2330", start30, token)
        by_date = {}
        for r in inst:
            if r.get("name") in FOREIGN_NAMES:
                by_date[r["date"]] = by_date.get(r["date"], 0.0) + float(r.get("buy", 0)) - float(r.get("sell", 0))
        if not by_date:
            raise RuntimeError("2330 institutional: no foreign rows")
        last_date = sorted(by_date)[-1]
        net_shares = by_date[last_date]
        net_lots = int(round(net_shares / 1000))
        amt = None
        if tw2330_close:
            amt = net_lots * 1000 * tw2330_close / 1e8
        value = f"{net_lots:+,.0f} 張" + (f"（估算 {amt:+,.1f} 億）" if amt is not None else "")
        rows.append(_row("台積電外資現貨買賣超（單一個股）", value, "—", last_date, "FinMind"))
    except Exception:  # noqa: BLE001
        rows.append(_row("台積電外資現貨買賣超（單一個股）", None, None, None, "FinMind", ok=False))

    # 7. 台積電融資餘額與借券餘額（FinMind，單一個股）
    try:
        mg = finmind_fetch("TaiwanStockMarginPurchaseShortSale", "2330", start10, token)
        mg = sorted([r for r in mg if r.get("MarginPurchaseTodayBalance") is not None], key=lambda r: r["date"])
        if not mg:
            raise RuntimeError("2330 margin: no rows")
        last, prev = mg[-1], mg[-2] if len(mg) >= 2 else None
        bal = int(last["MarginPurchaseTodayBalance"])
        chg = f"{bal - int(prev['MarginPurchaseTodayBalance']):+,.0f} 張" if prev else "—"
        rows.append(_row("台積電融資餘額（單一個股，專案慣例單位：張）",
                         f"{bal:,.0f} 張", chg, last["date"], "FinMind"))
    except Exception:  # noqa: BLE001
        rows.append(_row("台積電融資餘額（單一個股，專案慣例單位：張）",
                         None, None, None, "FinMind", ok=False))
    try:
        sh = finmind_fetch("TaiwanDailyShortSaleBalances", "2330", start10, token)
        sh = sorted([r for r in sh if r.get("SBLShortSalesCurrentDayBalance") is not None],
                    key=lambda r: r["date"])
        if not sh:
            raise RuntimeError("2330 short sale: no SBL balance field")
        r = sh[-1]
        bal = int(float(r["SBLShortSalesCurrentDayBalance"]))
        prev_bal = r.get("SBLShortSalesPreviousDayBalance")
        chg = f"{bal - int(float(prev_bal)):+,.0f} 股" if prev_bal is not None else "—"
        rows.append(_row("台積電借券賣出餘額（單一個股，股）",
                         f"{bal:,.0f} 股", chg, r["date"], "FinMind"))
    except Exception:  # noqa: BLE001
        rows.append(_row("台積電借券賣出餘額（單一個股，股）",
                         None, None, None, "FinMind", ok=False))

    return {"generated_at_sgt": datetime.datetime.now(SGT).strftime("%Y-%m-%d %H:%M"),
            "rows": rows}


def render_snapshot_markdown(snapshot):
    """把快照轉成日報用的 markdown 行。"""
    if snapshot is None:
        return [
            "## 影響台股的因素（每日動態快照）",
            "本節用途：開盤前估缺口風險、收盤後理解當天走勢的背景；不用來預測明天漲跌，也不改變任何買賣規則。",
            "本日快照未能取得（來源失敗），以下留白。完整框架見本站「影響因素」頁：[影響台股的因素](../docs/market-factors.html)。",
        ]
    rows = snapshot.get("rows", [])
    verified = [r for r in rows if r["ok"]]
    lines = [
        "## 影響台股的因素（每日動態快照）",
        f"快照產生時間（新加坡時間）：{snapshot.get('generated_at_sgt', '—')}。各列資料日期不同，以各列為準；「未驗證」代表該來源本次未取得，不代表沒有變化。",
        "本節用途：開盤前估缺口風險、收盤後理解當天走勢的背景；不用來預測明天漲跌，也不改變任何買賣規則。",
        "",
        "| 指標 | 最新值 | 變化 | 資料日期 | 來源 |",
        "|------|--------|------|----------|------|",
    ]
    for r in rows:
        lines.append(f"| {r['indicator']} | {r['value']} | {r['change']} | {r['data_date']} | {r['source']} |")
    lines += [
        "",
        f"本節共 {len(rows)} 列，其中 {len(verified)} 列已驗證、{len(rows) - len(verified)} 列未驗證。",
        "完整框架見本站「影響因素」頁：[影響台股的因素](../docs/market-factors.html)。本節不是投資建議。",
    ]
    return lines


def render_factor_stats_markdown():
    """影響因素統計分析（回測證據，非每日數字；樣本內相關為主）。

    美股系：2020-10-30~2026-10-30，n=1,452。FinMind 系：2021-11~2026-10，n 約 1,230。
    美股缺口與外資賣壓預警另有樣本外驗證（見表下註），其餘為樣本內相關。
    """
    return [
        "### 影響因素統計分析（回測證據，非每日數字）",
        "相關係數 r：|r|≥0.5 強、0.2–0.5 中等、<0.2 微弱。同日欄是關聯不是預測；次日欄才是預測力檢驗。",
        "本表用途：知道每個因素實際上跟漲跌有多大關係，避免把沒用的數字當成訊號；結論是缺口可估，日內與次日不可估。",
        "",
        "**對台股大盤（加權指數）**",
        "",
        "| 因素 | 缺口 r | 全日 r | 次日全日 r |",
        "|------|--------|--------|------------|",
        "| 費半 SOX（隔夜） | 0.694 | 0.555 | 0.063 |",
        "| S&P 500（隔夜） | 0.616 | 0.504 | 0.057 |",
        "| TSM ADR（隔夜） | 0.675 | 0.489 | 0.056 |",
        "| ADR 溢價（前一日收盤基準） | 0.302 | 0.243 | 0.073 |",
        "| 台指期夜盤漲跌 | 0.745 | 0.677 | 0.095 |",
        "| 美元／台幣 | 0.010 | -0.030 | 0.071 |",
        "| 外資期貨淨部位（水位） | 0.006 | 0.035 | 0.009 |",
        "| 外資期貨淨部位變化 | 0.219 | 0.216 | 0.095 |",
        "| 台積電外資現貨（同日） | 0.564 | 0.618 | 0.052 |",
        "| 台積電融資餘額變化（同日） | -0.353 | -0.315 | -0.024 |",
        "| 台積電借券餘額變化（同日） | -0.062 | -0.074 | -0.000 |",
        "",
        "**對台積電（2330）**",
        "",
        "| 因素 | 缺口 r | 日內 r | 全日 r | 次日全日 r |",
        "|------|--------|--------|--------|------------|",
        "| 費半 SOX（隔夜） | 0.703 | -0.065 | 0.550 | 0.016 |",
        "| S&P 500（隔夜） | 0.610 | -0.055 | 0.478 | 0.008 |",
        "| TSM ADR（隔夜） | 0.741 | -0.094 | 0.563 | 0.006 |",
        "| ADR 溢價（前一日收盤基準） | 0.298 | 0.043 | 0.274 | 0.057 |",
        "| 台指期夜盤漲跌 | 0.777 | -0.015 | 0.644 | 0.044 |",
        "| 美元／台幣 | 0.003 | -0.022 | -0.011 | 0.082 |",
        "| 外資期貨淨部位（水位） | 0.041 | 0.016 | 0.043 | 0.010 |",
        "| 外資期貨淨部位變化 | 0.253 | 0.111 | 0.276 | 0.086 |",
        "| 台積電外資現貨（同日） | 0.676 | 0.286 | 0.729 | 0.007 |",
        "| 台積電融資餘額變化（同日） | -0.409 | -0.190 | -0.451 | 0.038 |",
        "| 台積電借券餘額變化（同日） | -0.060 | -0.033 | -0.068 | -0.026 |",
        "",
        "- **缺口可以估，日內不能**：所有隔夜因素對缺口 r 達 0.6–0.78，對台積電日內 r 接近 0（甚至微負）；全日相關幾乎全來自缺口。樣本外驗證一致：SOX 預測大盤缺口 MAE 從 0.402 降到 0.305，台積電缺口從 1.157 降到 0.831，但台積電日內完全沒有改善。",
        "- **夜盤最強，但不是獨立原因**：夜盤已把隔夜消息定價進去，所以它最準；不能把夜盤、美股、ADR 當三份獨立證據相加，它們高度重疊。",
        "- **外資現貨是同日溫度計，不是預測**：對台積電同日全日 r 達 0.729，但對次日只有 0.007；收盤後才知道的數字不能拿來預測明天。外資賣壓預警模型同理（樣本外：預測 vs 實際外資流量相關 0.609，同日報酬分層高 -1.75%／中 -0.95%／低 +0.18%／低偏多 +1.42%，次日報酬相關 -0.014）。",
        "- **期貨水位本身沒有用，變化才有同日關聯**：淨部位水位 r 接近 0，單日變化同日 r 約 0.22–0.28，次日 0.09 以下。",
        "- **融資變化是反向同日訊號**：台積電跌的日子融資餘額反而增加（全日 r -0.451），符合散戶逢低融資加碼的樣子；次日無預測力。借券餘額變化、匯率單獨看都接近 0。",
        "- **結論**：這組因素的用途是開盤前估缺口風險、收盤後理解當天，不是用來預測明天或做多日判斷。",
    ]
