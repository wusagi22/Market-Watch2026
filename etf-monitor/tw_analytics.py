"""
tw_analytics.py — 台股個股技術面 / 籌碼面 / 綜合判讀（純計算，不做網路請求）

輸入都是 FinMind 原始 rows（list[dict]），輸出可直接 JSON 化的 dict。
所有判讀都是規則式、可重現的觀察，不是買賣建議。
"""
from __future__ import annotations

import math
import re
from datetime import date, timedelta

import numpy as np
import pandas as pd

LOT = 1000  # 1 張 = 1000 股


# ---------------------------------------------------------------- 價格與 K 線
def price_frame(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["date"] = pd.to_datetime(df["date"])
    df = df.rename(columns={"max": "high", "min": "low", "Trading_Volume": "volume"})
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    # 停牌日 FinMind 會給 0 價，丟掉
    df = df[(df["close"] > 0) & (df["open"] > 0)].sort_values("date").drop_duplicates("date")
    return df.set_index("date")[["open", "high", "low", "close", "volume"]]


def resample_ohlc(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    out = df.resample(rule).agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
    return out.dropna(subset=["close"])


def bars(df: pd.DataFrame, n: int) -> list[dict]:
    tail = df.tail(n)
    return [
        {"t": d.strftime("%Y-%m-%d"), "o": round(r.open, 2), "h": round(r.high, 2),
         "l": round(r.low, 2), "c": round(r.close, 2), "v": int(round(r.volume / LOT))}
        for d, r in tail.iterrows()
    ]


def kline_sets(df: pd.DataFrame) -> dict:
    return {
        "daily": bars(df, 130),
        "weekly": bars(resample_ohlc(df, "W-FRI"), 104),
        "monthly": bars(resample_ohlc(df, "ME"), 48),
    }


# ---------------------------------------------------------------- 技術指標
def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def rsi(close: pd.Series, n: int) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(100)


def kd(df: pd.DataFrame, n: int = 9) -> tuple[pd.Series, pd.Series]:
    """台股常用 KD(9,3,3)：RSV 以 1/3 權重平滑。"""
    low_n = df["low"].rolling(n).min()
    high_n = df["high"].rolling(n).max()
    rsv = ((df["close"] - low_n) / (high_n - low_n).replace(0, np.nan) * 100).fillna(50)
    k_vals, d_vals, k, d = [], [], 50.0, 50.0
    for v in rsv:
        k = k * 2 / 3 + v / 3
        d = d * 2 / 3 + k / 3
        k_vals.append(k)
        d_vals.append(d)
    return pd.Series(k_vals, index=df.index), pd.Series(d_vals, index=df.index)


def _swing_divergence(price: pd.Series, osc: pd.Series, lookback: int = 60, recent: int = 15) -> str | None:
    """近期價格創區間新高但指標沒有 → 頂背離；反之為底背離。"""
    if len(price) < lookback:
        return None
    p, o = price.tail(lookback), osc.tail(lookback)
    p_recent, p_prior = p.tail(recent), p.iloc[:-recent]
    o_recent, o_prior = o.tail(recent), o.iloc[:-recent]
    if p_recent.max() >= p_prior.max() and o_recent.max() < o_prior.max() * 0.9:
        return "頂背離"
    if p_recent.min() <= p_prior.min() and o_recent.min() > o_prior.min() * 0.9 and o_prior.min() < 0:
        return "底背離"
    return None


def indicators(df: pd.DataFrame) -> dict:
    c = df["close"]
    out: dict = {}
    if len(c) < 30:
        return out
    last = float(c.iloc[-1])

    mas = {}
    for n in (5, 20, 60, 120, 240):
        if len(c) >= n:
            mas[f"ma{n}"] = round(float(c.rolling(n).mean().iloc[-1]), 2)
    out["ma"] = mas
    order = [mas.get(k) for k in ("ma5", "ma20", "ma60") if mas.get(k)]
    if len(order) == 3 and order[0] > order[1] > order[2]:
        out["ma_alignment"] = "多頭排列"
    elif len(order) == 3 and order[0] < order[1] < order[2]:
        out["ma_alignment"] = "空頭排列"
    else:
        out["ma_alignment"] = "糾結"
    out["above_ma"] = {k: last >= v for k, v in mas.items()}

    dif = ema(c, 12) - ema(c, 26)
    dea = ema(dif, 9)
    hist = (dif - dea) * 2
    cross = None
    if dif.iloc[-2] <= dea.iloc[-2] and dif.iloc[-1] > dea.iloc[-1]:
        cross = "黃金交叉"
    elif dif.iloc[-2] >= dea.iloc[-2] and dif.iloc[-1] < dea.iloc[-1]:
        cross = "死亡交叉"
    out["macd"] = {"dif": round(float(dif.iloc[-1]), 2), "dea": round(float(dea.iloc[-1]), 2),
                   "hist": round(float(hist.iloc[-1]), 2), "cross": cross,
                   "divergence": _swing_divergence(c, dif)}

    r6, r14 = rsi(c, 6), rsi(c, 14)
    out["rsi6"] = round(float(r6.iloc[-1]), 1)
    out["rsi14"] = round(float(r14.iloc[-1]), 1)
    out["rsi_divergence"] = _swing_divergence(c, r14 - 50)

    k, d = kd(df)
    kd_cross = None
    if k.iloc[-2] <= d.iloc[-2] and k.iloc[-1] > d.iloc[-1]:
        kd_cross = "黃金交叉"
    elif k.iloc[-2] >= d.iloc[-2] and k.iloc[-1] < d.iloc[-1]:
        kd_cross = "死亡交叉"
    out["kd"] = {"k": round(float(k.iloc[-1]), 1), "d": round(float(d.iloc[-1]), 1), "cross": kd_cross}

    out["psy12"] = round(float((c.diff() > 0).tail(12).mean() * 100), 1)

    mid = c.rolling(20).mean().iloc[-1]
    sd = c.rolling(20).std().iloc[-1]
    upper, lower = mid + 2 * sd, mid - 2 * sd
    out["boll"] = {"upper": round(float(upper), 2), "mid": round(float(mid), 2), "lower": round(float(lower), 2),
                   "pctb": round(float((last - lower) / (upper - lower) * 100), 1) if upper > lower else None}

    vol = df["volume"]
    out["vol_ratio_20d"] = round(float(vol.iloc[-1] / vol.tail(20).mean()), 2) if vol.tail(20).mean() else None

    hi52 = float(df["high"].tail(240).max())
    lo52 = float(df["low"].tail(240).min())
    out["range_52w"] = {"high": hi52, "low": lo52, "from_high_pct": round((last / hi52 - 1) * 100, 2)}
    out["readings"] = _indicator_readings(out)
    return out


def _indicator_readings(ind: dict) -> list[dict]:
    """把數值翻成 moomoo「指標解讀」式的短標籤：bull / bear / neutral。"""
    r = []
    m = ind["macd"]
    if m["divergence"] == "頂背離":
        r.append({"name": "MACD", "label": "頂背離", "tone": "bear"})
    elif m["divergence"] == "底背離":
        r.append({"name": "MACD", "label": "底背離", "tone": "bull"})
    elif m["cross"]:
        r.append({"name": "MACD", "label": m["cross"], "tone": "bull" if m["cross"] == "黃金交叉" else "bear"})
    else:
        r.append({"name": "MACD", "label": "多方" if m["hist"] > 0 else "空方", "tone": "bull" if m["hist"] > 0 else "bear"})

    v = ind["rsi6"]
    r.append({"name": "RSI(6)", "label": "超買" if v >= 80 else "超賣" if v <= 20 else f"{v:.0f}",
              "tone": "bear" if v >= 80 else "bull" if v <= 20 else "neutral"})
    k = ind["kd"]
    r.append({"name": "KD", "label": ("高檔鈍化" if k["k"] >= 80 else "低檔" if k["k"] <= 20 else (k["cross"] or f"K {k['k']:.0f}")),
              "tone": "bear" if k["k"] >= 80 else "bull" if k["k"] <= 20 else
              ("bull" if k["cross"] == "黃金交叉" else "bear" if k["cross"] == "死亡交叉" else "neutral")})
    p = ind["psy12"]
    r.append({"name": "PSY", "label": "超買" if p >= 75 else "超賣" if p <= 25 else f"{p:.0f}",
              "tone": "bear" if p >= 75 else "bull" if p <= 25 else "neutral"})
    b = ind["boll"]["pctb"]
    if b is not None:
        r.append({"name": "布林", "label": "觸上軌" if b >= 100 else "觸下軌" if b <= 0 else "通道內",
                  "tone": "bear" if b >= 100 else "bull" if b <= 0 else "neutral"})
    r.append({"name": "均線", "label": ind["ma_alignment"],
              "tone": "bull" if ind["ma_alignment"] == "多頭排列" else "bear" if ind["ma_alignment"] == "空頭排列" else "neutral"})
    return r


# ---------------------------------------------------------------- 籌碼分布（成本估算）
def cost_distribution(df: pd.DataFrame, days: int = 120, bins: int = 40) -> dict:
    """
    以近 N 日每根 K 棒的成交量，均勻攤到 [low, high] 價格區間，估算持股成本分布。
    這是 moomoo「籌碼分布」的近似，不是真實持股成本。
    """
    d = df.tail(days)
    if len(d) < 20:
        return {}
    lo, hi = float(d["low"].min()), float(d["high"].max())
    if hi <= lo:
        return {}
    edges = np.linspace(lo, hi, bins + 1)
    mids = (edges[:-1] + edges[1:]) / 2
    vol = np.zeros(bins)
    for _, r in d.iterrows():
        a, b = np.searchsorted(edges, r.low, "right") - 1, np.searchsorted(edges, r.high, "left")
        a, b = max(a, 0), min(max(b, a + 1), bins)
        vol[a:b] += r.volume / (b - a)
    total = vol.sum()
    last = float(d["close"].iloc[-1])
    profit = float(vol[mids <= last].sum() / total * 100)
    avg_cost = float((mids * vol).sum() / total)
    below, above = mids <= last, mids > last
    support = float(mids[below][np.argmax(vol[below])]) if below.any() else None
    resistance = float(mids[above][np.argmax(vol[above])]) if above.any() else None
    # 70% 成交集中區
    order = np.argsort(vol)[::-1]
    cum, keep = 0.0, []
    for i in order:
        keep.append(i)
        cum += vol[i]
        if cum >= total * 0.7:
            break
    return {
        "days": len(d),
        "profit_ratio_pct": round(profit, 2),
        "avg_cost": round(avg_cost, 2),
        "support": round(support, 2) if support else None,
        "resistance": round(resistance, 2) if resistance else None,
        "value_area": [round(float(mids[min(keep)]), 2), round(float(mids[max(keep)]), 2)],
        "profile": [{"p": round(float(m), 1), "v": round(float(v / total * 100), 2)} for m, v in zip(mids, vol)],
        "close": last,
    }


# ---------------------------------------------------------------- 資金流向（三大法人日/週/月）
def fund_flows(inst_daily: list[dict]) -> dict:
    if not inst_daily:
        return {}
    df = pd.DataFrame(inst_daily)
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").sort_index()[["foreign", "trust", "dealer", "total"]]

    def pack(frame, fmt):
        return [{"t": d.strftime(fmt), **{k: int(v) for k, v in r.items()}} for d, r in frame.iterrows()]

    return {
        "unit": "張",
        "daily": pack(df.tail(20), "%m-%d"),
        "weekly": pack(df.resample("W-FRI").sum().tail(12), "%m-%d"),
        "monthly": pack(df.resample("ME").sum().tail(6), "%Y-%m"),
        "sum_60d": {k: int(df[k].tail(60).sum()) for k in ("foreign", "trust", "dealer", "total")},
    }


# ---------------------------------------------------------------- 放空
def short_data(rows: list[dict]) -> dict:
    if not rows:
        return {}
    df = pd.DataFrame(rows).sort_values("date")
    m = pd.to_numeric(df.get("MarginShortSalesCurrentDayBalance"), errors="coerce")       # 融券餘額（張）
    sbl = pd.to_numeric(df.get("SBLShortSalesCurrentDayBalance"), errors="coerce") / LOT   # 借券賣出餘額（股→張）
    df = df.assign(margin_short=m, sbl_short=sbl).dropna(subset=["sbl_short"])
    if df.empty:
        return {}
    last = df.iloc[-1]
    base20 = df.iloc[-21] if len(df) > 20 else df.iloc[0]
    return {
        "date": last["date"],
        "unit": "張",
        "margin_short": int(last["margin_short"]) if not math.isnan(last["margin_short"]) else None,
        "sbl_short": int(last["sbl_short"]),
        "sbl_chg_20d_pct": round((last["sbl_short"] / base20["sbl_short"] - 1) * 100, 2) if base20["sbl_short"] else None,
        "history": [{"t": r["date"], "sbl": int(r["sbl_short"]),
                     "margin": int(r["margin_short"]) if not math.isnan(r["margin_short"]) else None}
                    for _, r in df.tail(60).iterrows()],
    }


# ---------------------------------------------------------------- 估值
def valuation(rows: list[dict]) -> dict:
    if not rows:
        return {}
    df = pd.DataFrame(rows).sort_values("date")
    for c in ("PER", "PBR", "dividend_yield"):
        df[c] = pd.to_numeric(df.get(c), errors="coerce")
    df = df[df["PER"] > 0]
    if df.empty:
        return {}
    last = df.iloc[-1]
    pe = df["PER"]
    return {
        "date": last["date"],
        "per": round(float(last["PER"]), 2),
        "pbr": round(float(last["PBR"]), 2),
        "dividend_yield": round(float(last["dividend_yield"]), 2),
        "per_percentile_5y": round(float((pe < last["PER"]).mean() * 100), 1),
        "per_range_5y": [round(float(pe.min()), 1), round(float(pe.median()), 1), round(float(pe.max()), 1)],
    }


# ---------------------------------------------------------------- ADR 溢價
def adr_premium(tw_close: pd.Series, adr_close: pd.Series, fx: pd.Series, ratio: int = 5) -> dict:
    """TSM 1 ADR = 5 股普通股。溢價 = ADR × 匯率 ÷ (5 × 台股收盤) − 1。"""
    df = pd.concat({"tw": tw_close, "adr": adr_close, "fx": fx}, axis=1).ffill().dropna()
    if df.empty:
        return {}
    prem = (df["adr"] * df["fx"] / (ratio * df["tw"]) - 1) * 100
    prem = prem.tail(120)
    return {
        "date": prem.index[-1].strftime("%Y-%m-%d"),
        "adr_close": round(float(df["adr"].iloc[-1]), 2),
        "fx": round(float(df["fx"].iloc[-1]), 3),
        "premium_pct": round(float(prem.iloc[-1]), 2),
        "premium_avg_120d": round(float(prem.mean()), 2),
        "history": [{"t": d.strftime("%Y-%m-%d"), "p": round(float(v), 2)} for d, v in prem.tail(60).items()],
    }


# ---------------------------------------------------------------- 綜合判讀
def analysis(ind: dict, chips: dict, flows: dict, margin: dict, short: dict,
             rev: dict, val: dict, adr: dict, intra: dict | None = None, quote: dict | None = None) -> dict:
    """
    六個面向各給 bull / neutral / bear 與一句理由，再彙總。
    門檻刻意簡單、可讀，方便日後依自己的經驗調整。
    """
    sec = []

    def add(area, tone, text):
        sec.append({"area": area, "tone": tone, "text": text})

    # 1. 趨勢
    if ind:
        a = ind["ma_alignment"]
        above60 = ind["above_ma"].get("ma60")
        tone = "bull" if a == "多頭排列" else "bear" if a == "空頭排列" else ("bull" if above60 else "bear")
        add("趨勢", tone, f"均線{a}，股價{'站上' if above60 else '跌破'}季線（60MA）；距 52 週高點 {ind['range_52w']['from_high_pct']:+.1f}%")

        # 2. 動能
        hot = [x["name"] for x in ind["readings"] if x["tone"] == "bear" and x["label"] in ("超買", "高檔鈍化", "觸上軌")]
        div = ind["macd"]["divergence"] or ind.get("rsi_divergence")
        if div == "頂背離" or len(hot) >= 2:
            tone, txt = "bear", f"{'、'.join(hot) or 'MACD'} 過熱" + ("，且出現頂背離" if div == "頂背離" else "") + "，短線追高風險升高"
        elif div == "底背離":
            tone, txt = "bull", "指標出現底背離，跌勢動能減弱"
        else:
            tone = "bull" if ind["macd"]["hist"] > 0 else "bear"
            txt = f"MACD 柱狀{'翻正' if tone == 'bull' else '為負'}，RSI(6) {ind['rsi6']:.0f}、KD {ind['kd']['k']:.0f}，動能{'偏強' if tone == 'bull' else '偏弱'}但未過熱"
        add("動能", tone, txt)

    # 3. 籌碼（法人 + 散戶槓桿 + 成本）
    if flows and flows.get("sum_60d"):
        f60 = flows["sum_60d"]["foreign"]
        f5 = sum(x["foreign"] for x in flows["daily"][-5:])
        mchg = margin.get("margin_chg_20d_pct") if margin else None
        bits = [f"外資 60 日 {f60:+,} 張、近 5 日 {f5:+,} 張"]
        tone = "bull" if f60 > 0 and f5 > 0 else "bear" if f60 < 0 and f5 < 0 else "neutral"
        if mchg is not None:
            bits.append(f"融資 20 日 {mchg:+.1f}%")
            if mchg >= 8 and f60 < 0:
                tone = "bear"
                bits[-1] += "（外資賣、散戶融資接手，籌碼轉弱）"
        if chips:
            bits.append(f"估算獲利盤 {chips['profit_ratio_pct']:.0f}%")
            if chips["profit_ratio_pct"] >= 90 and tone != "bull":
                bits[-1] += "（多數持有者獲利，有調節賣壓）"
        add("籌碼", tone, "；".join(bits))

    # 4. 放空
    if short and short.get("sbl_chg_20d_pct") is not None:
        c = short["sbl_chg_20d_pct"]
        tone = "bear" if c >= 15 else "bull" if c <= -15 else "neutral"
        add("放空", tone, f"借券賣出餘額 {short['sbl_short']:,} 張，20 日 {c:+.1f}%"
            + ("，空方加碼" if tone == "bear" else "，空方回補" if tone == "bull" else "，變化不大"))

    # 5. 基本面
    if rev and rev.get("yoy_pct") is not None:
        y, avg3 = rev["yoy_pct"], rev.get("avg_yoy_3m_pct")
        tone = "bull" if y >= 20 else "bear" if y < 0 else "neutral"
        txt = f"{rev['month']} 營收 YoY {y:+.1f}%、累計 {rev.get('ytd_yoy_pct') or 0:+.1f}%"
        if avg3 is not None and y < avg3 - 10:
            txt += "，低於近 3 月平均，成長放緩"
            tone = "neutral" if tone == "bull" else tone
        add("基本面", tone, txt)

    # 6. 估值
    if val:
        p = val["per_percentile_5y"]
        tone = "bear" if p >= 85 else "bull" if p <= 20 else "neutral"
        add("估值", tone, f"本益比 {val['per']:.1f} 倍，位於近 5 年 {p:.0f} 百分位（區間 {val['per_range_5y'][0]}–{val['per_range_5y'][2]}）")

    # 7. ADR
    if adr:
        p, avg = adr["premium_pct"], adr["premium_avg_120d"]
        tone = "bull" if p > avg + 3 else "bear" if p < avg - 3 else "neutral"
        add("ADR", tone, f"TSM ADR 溢價 {p:+.1f}%（120 日平均 {avg:+.1f}%）"
            + ("，美國資金相對積極" if tone == "bull" else "，美國端相對冷淡" if tone == "bear" else ""))

    # 8. 盤中（開盤 30 分 + 尾盤 30 分）
    if intra and intra.get("open30"):
        o, t = intra["open30"], intra["tail30"]
        pts = (1 if o["tone"] == "bull" else -1 if o["tone"] == "bear" else 0) + \
              (1 if t["tone"] == "bull" else -1 if t["tone"] == "bear" else 0)
        tone = "bull" if pts >= 1 else "bear" if pts <= -1 else "neutral"
        add("盤中", tone, f"開盤：{o['label']}；尾盤：{t['label']}（{intra['date']}）")

    # 9. 內外盤（富果）＋背離解讀
    if quote and quote.get("outer_ratio_pct") is not None:
        of = quote.get("orderflow") or {}
        if of.get("pattern") in ("up_weak_ask", "down_strong_ask"):
            add("內外盤", of["tone"], of["title"] + "：" + of["points"][-1].replace("籌碼面：", ""))
        else:
            r = quote["outer_ratio_pct"]
            tone = "bull" if r >= 55 else "bear" if r <= 45 else "neutral"
            add("內外盤", tone, f"外盤 {quote['outer_volume']:,} 張、內盤 {quote['inner_volume']:,} 張，外盤比 {r:.1f}%"
                + ("，買方主動追價" if tone == "bull" else "，賣方主動殺價" if tone == "bear" else "，買賣力道均衡"))

    score = sum(1 if s["tone"] == "bull" else -1 if s["tone"] == "bear" else 0 for s in sec)
    n = len(sec) or 1
    overall = "偏多" if score >= 2 else "偏空" if score <= -2 else "中性"
    bulls = [s["area"] for s in sec if s["tone"] == "bull"]
    bears = [s["area"] for s in sec if s["tone"] == "bear"]
    summary = (f"{n} 個面向中，{len(bulls)} 個偏多（{'、'.join(bulls) or '無'}）、"
               f"{len(bears)} 個偏空（{'、'.join(bears) or '無'}），整體{overall}。")
    if "趨勢" in bulls and "動能" in bears:
        summary += "中長期趨勢仍向上，但短線指標過熱，較容易出現震盪或回檔。"
    elif "趨勢" in bears and "基本面" in bulls:
        summary += "基本面仍強但價格走弱，留意是否為估值修正。"
    watch = []
    if chips and chips.get("support"):
        watch.append(f"支撐 {chips['support']:,.0f}（成本密集區）")
    if chips and chips.get("resistance"):
        watch.append(f"壓力 {chips['resistance']:,.0f}")
    if ind and ind.get("ma", {}).get("ma20"):
        watch.append(f"月線 {ind['ma']['ma20']:,.0f}")
    return {"overall": overall, "score": score, "summary": summary, "sections": sec, "watch": watch,
            "disclaimer": "規則式自動判讀，僅供研究參考，不構成投資建議。"}


# ================================================================ 盤中結構（5 分 K）
# Yahoo 的台股 5 分 K 到 13:20 那根（13:20–13:25）為止，沒有 13:25–13:30 收盤集合競價。
# 集合競價的價格 ＝ 日線收盤 − 最後一根 5 分 K 收盤（精確）。
# 量不估算：實測 Yahoo 5 分 K 加總只有官方日成交量約六成，「日量 − 盤中加總」會嚴重高估集合競價量。
# 因此開盤／尾盤的量占比都以 Yahoo 盤中量為分母，只用來跟自己的歷史平均比較。
FIB = (0.236, 0.382, 0.5, 0.618, 0.786)


def _vwap(df: pd.DataFrame) -> float | None:
    v = df["volume"].sum()
    if not v:
        return None
    typical = (df["high"] + df["low"] + df["close"]) / 3
    return float((typical * df["volume"]).sum() / v)


def _poc(df: pd.DataFrame, bins: int = 30) -> float | None:
    if df.empty or df["volume"].sum() == 0:
        return None
    lo, hi = float(df["low"].min()), float(df["high"].max())
    if hi <= lo:
        return lo
    edges = np.linspace(lo, hi, bins + 1)
    vol = np.zeros(bins)
    for _, r in df.iterrows():
        a = max(np.searchsorted(edges, r.low, "right") - 1, 0)
        b = min(max(np.searchsorted(edges, r.high, "left"), a + 1), bins)
        vol[a:b] += r.volume / (b - a)
    i = int(np.argmax(vol))
    return float((edges[i] + edges[i + 1]) / 2)


def _window(day: pd.DataFrame, start: str, end: str) -> pd.DataFrame:
    """取 [start, end) 開始時間的 K 棒，例如 09:00–09:30 → 09:00…09:25 六根。"""
    t = day.index.strftime("%H:%M")
    return day[(t >= start) & (t < end)]


def _fib_read(day: pd.DataFrame, close: float) -> dict:
    """依日內高低點先後判斷是「殺低後反彈」還是「拉高後回落」，回報收盤落在哪個斐波那契位。"""
    hi_t, lo_t = day["high"].idxmax(), day["low"].idxmin()
    H, L = float(day["high"].max()), float(day["low"].min())
    rng = H - L
    if rng <= 0:
        return {"mode": "flat"}
    if lo_t > hi_t:   # 先高後低：看從低點反彈多少
        ratio = (close - L) / rng
        mode, label = "rebound", "殺低後反彈"
    else:             # 先低後高：看從高點回落多少
        ratio = (H - close) / rng
        mode, label = "pullback", "拉高後回落"
    reached = [f for f in FIB if ratio >= f]
    return {"mode": mode, "label": label, "high": round(H, 2), "low": round(L, 2),
            "ratio_pct": round(ratio * 100, 1), "level": f"{reached[-1] * 100:.1f}%" if reached else "未達 23.6%",
            "levels": {f"{f * 100:.1f}": round(L + rng * f if mode == "rebound" else H - rng * f, 2) for f in FIB}}


def intraday(bars: pd.DataFrame, daily: pd.DataFrame, chips: dict | None = None) -> dict:
    """
    bars：5 分 K（index 為台北時間），欄位 open/high/low/close/volume（股）
    daily：日線（price_frame 的輸出），用來補收盤集合競價與前一日收盤
    """
    if bars is None or bars.empty:
        return {}
    bars = bars[bars["close"] > 0].copy()
    days = sorted(set(bars.index.date))
    if not days:
        return {}

    def session(d):
        day = bars[bars.index.date == d]
        if len(day) < 20:
            return None
        o30 = _window(day, "09:00", "09:30")
        t30 = _window(day, "13:00", "13:25")
        ts = pd.Timestamp(d)
        prev = daily[daily.index < ts]
        prev_close = float(prev["close"].iloc[-1]) if len(prev) else None
        dclose = float(daily.loc[ts, "close"]) if ts in daily.index else None
        dvol = float(daily.loc[ts, "volume"]) if ts in daily.index else None
        last5 = float(day["close"].iloc[-1])
        intra_vol = float(day["volume"].sum())
        close = dclose if dclose is not None else last5
        auction = None
        if dclose is not None:
            auction = {"price_chg_pct": round((dclose / last5 - 1) * 100, 2)}
        total_vol = intra_vol
        o_vwap = _vwap(o30) if len(o30) else None
        o_close = float(o30["close"].iloc[-1]) if len(o30) else None
        t_open = float(t30["open"].iloc[0]) if len(t30) else None
        return {
            "date": d.isoformat(),
            "prev_close": prev_close,
            "open": float(day["open"].iloc[0]),
            "close": close,
            "close_is_official": dclose is not None,
            "vwap": _vwap(day),
            "poc": _poc(day),
            "open30": {
                "gap_pct": round((float(day["open"].iloc[0]) / prev_close - 1) * 100, 2) if prev_close else None,
                "chg_pct": round((o_close / float(o30["open"].iloc[0]) - 1) * 100, 2) if len(o30) else None,
                "vwap": round(o_vwap, 2) if o_vwap else None,
                "close": o_close,
                "high": float(o30["high"].max()) if len(o30) else None,
                "low": float(o30["low"].min()) if len(o30) else None,
                "volume_share_pct": round(o30["volume"].sum() / total_vol * 100, 1) if total_vol else None,
                "day_close_vs_vwap_pct": round((close / o_vwap - 1) * 100, 2) if o_vwap else None,
            },
            "tail30": {
                "chg_pct": round((close / t_open - 1) * 100, 2) if t_open else None,   # 含集合競價
                "continuous_chg_pct": round((last5 / t_open - 1) * 100, 2) if t_open else None,
                "volume_share_pct": round(t30["volume"].sum() / total_vol * 100, 1) if total_vol else None,
                "auction": auction,
            },
            "fib": _fib_read(day, close),
            "_day": day,
        }

    sessions = [s for s in (session(d) for d in days) if s]
    if not sessions:
        return {}
    cur = sessions[-1]
    hist = sessions[-11:]

    def avg(key, sub):
        xs = [s[sub][key] for s in hist[:-1] if s[sub].get(key) is not None]
        return round(sum(xs) / len(xs), 1) if xs else None

    o, t = cur["open30"], cur["tail30"]
    o_avg_share, t_avg_share = avg("volume_share_pct", "open30"), avg("volume_share_pct", "tail30")
    prev_poc = sessions[-2]["poc"] if len(sessions) > 1 else None

    # ---- 開盤 30 分鐘判讀
    reads_open = []
    if o["gap_pct"] is not None:
        reads_open.append(f"{'跳空開高' if o['gap_pct'] > 0.3 else '跳空開低' if o['gap_pct'] < -0.3 else '平盤附近開出'} {o['gap_pct']:+.2f}%")
    if o["chg_pct"] is not None:
        reads_open.append(f"前 30 分鐘 {o['chg_pct']:+.2f}%")
    heavy = o["volume_share_pct"] is not None and o_avg_share and o["volume_share_pct"] > o_avg_share * 1.2
    if o["volume_share_pct"] is not None:
        reads_open.append(f"量占盤中 {o['volume_share_pct']:.0f}%（近 10 日平均 {o_avg_share or 0:.0f}%）{'，進場積極' if heavy else ''}")
    if o["day_close_vs_vwap_pct"] is not None:
        held = o["day_close_vs_vwap_pct"] >= 0
        reads_open.append(f"收盤{'守住' if held else '跌破'}開盤 VWAP {o['vwap']:,.1f}（{o['day_close_vs_vwap_pct']:+.2f}%）")
    if prev_poc:
        reads_open.append(f"開盤價{'高於' if cur['open'] >= prev_poc else '低於'}前一日成本集中區 {prev_poc:,.0f}")
    if o["gap_pct"] is not None and o["day_close_vs_vwap_pct"] is not None:
        if o["gap_pct"] > 0.3 and o["day_close_vs_vwap_pct"] < 0:
            o_tone, o_label = "bear", "開高走低：開盤追價的買盤被套"
        elif o["gap_pct"] < -0.3 and o["day_close_vs_vwap_pct"] > 0:
            o_tone, o_label = "bull", "開低走高：開盤賣壓被承接"
        elif o["day_close_vs_vwap_pct"] >= 0 and (o["chg_pct"] or 0) >= 0:
            o_tone, o_label = "bull", "開盤買方主導並守住"
        elif o["day_close_vs_vwap_pct"] < 0 and (o["chg_pct"] or 0) < 0:
            o_tone, o_label = "bear", "開盤賣方主導且未收復"
        else:
            o_tone, o_label = "neutral", "開盤多空拉鋸"
    else:
        o_tone, o_label = "neutral", "資料不足"

    # ---- 尾盤 30 分鐘判讀
    reads_tail = []
    if t["continuous_chg_pct"] is not None:
        reads_tail.append(f"13:00–13:25 {t['continuous_chg_pct']:+.2f}%")
    a = t.get("auction")
    if a:
        reads_tail.append(f"收盤集合競價 {a['price_chg_pct']:+.2f}%")
    if t["volume_share_pct"] is not None:
        reads_tail.append(f"13:00 後量占盤中 {t['volume_share_pct']:.0f}%（近 10 日平均 {t_avg_share or 0:.0f}%）")
    fib = cur["fib"]
    if fib.get("mode") == "pullback" and fib["ratio_pct"] < 23.6:
        reads_tail.append(f"收在日內高點附近（僅回吐 {fib['ratio_pct']:.0f}%），買盤撐到最後")
    elif fib.get("mode") == "rebound" and fib["ratio_pct"] < 23.6:
        reads_tail.append(f"收在日內低點附近（僅反彈 {fib['ratio_pct']:.0f}%），沒有反攻")
    elif fib.get("mode") in ("rebound", "pullback"):
        reads_tail.append(f"{fib['label']}：收盤{'反彈' if fib['mode'] == 'rebound' else '回落'}了日內區間的 {fib['ratio_pct']:.0f}%（過 {fib['level']}）")
    tc = t["chg_pct"]
    if tc is None:
        t_tone, t_label = "neutral", "資料不足"
    elif fib.get("mode") == "rebound" and fib["ratio_pct"] >= 61.8 and tc > 0:
        t_tone, t_label = "bull", "尾盤強力反攻，收復日內跌幅六成以上"
    elif fib.get("mode") == "pullback" and fib["ratio_pct"] >= 61.8 and tc < 0:
        t_tone, t_label = "bear", "尾盤賣壓重，吐回日內漲幅六成以上"
    elif tc > 0.3:
        t_tone, t_label = "bull", "尾盤有買盤拉抬"
    elif tc < -0.3:
        t_tone, t_label = "bear", "尾盤有賣壓"
    else:
        t_tone, t_label = "neutral", "尾盤平穩"
    if a and abs(a["price_chg_pct"]) >= 0.5:
        t_label += f"；集合競價{'拉高' if a['price_chg_pct'] > 0 else '壓低'}收盤，留意是否為結算或作帳"

    # ---- Anchored VWAP（錨定 60 日內的波段低點與高點）
    allb = bars
    lo_t, hi_t = allb["low"].idxmin(), allb["high"].idxmax()
    last_close = cur["close"]
    avwaps = []
    for label, t0 in (("60 日低點", lo_t), ("60 日高點", hi_t), ("60 日起點", allb.index[0])):
        v = _vwap(allb[allb.index >= t0])
        if v:
            avwaps.append({"anchor": label, "since": t0.strftime("%Y-%m-%d"), "vwap": round(v, 2),
                           "close_vs_pct": round((last_close / v - 1) * 100, 2)})
    above = sum(1 for x in avwaps if x["close_vs_pct"] >= 0)

    day = cur["_day"]
    out_bars = [{"t": int(ts.timestamp()), "o": round(r.open, 2), "h": round(r.high, 2), "l": round(r.low, 2),
                 "c": round(r.close, 2), "v": int(round(r.volume / LOT))} for ts, r in day.iterrows()]

    return {
        "date": cur["date"],
        "source": "Yahoo Finance 5 分 K（13:25–13:30 集合競價以日線收盤補算）",
        "close": round(last_close, 2),
        "vwap": round(cur["vwap"], 2) if cur["vwap"] else None,
        "poc": round(cur["poc"], 2) if cur["poc"] else None,
        "prev_poc": round(prev_poc, 2) if prev_poc else None,
        "open30": {**o, "tone": o_tone, "label": o_label, "reads": reads_open},
        "tail30": {**t, "tone": t_tone, "label": t_label, "reads": reads_tail},
        "fib": fib,
        "avwap": avwaps,
        "avwap_above": above,
        "bars": out_bars,
        "history": [{"date": s["date"], "gap": s["open30"]["gap_pct"], "open30": s["open30"]["chg_pct"],
                     "tail30": s["tail30"]["chg_pct"], "auction": (s["tail30"]["auction"] or {}).get("price_chg_pct"),
                     "close_vs_open_vwap": s["open30"]["day_close_vs_vwap_pct"]} for s in hist][::-1],
    }


# ================================================================ 詳細報價（仿看盤軟體）
def _tick(p: float) -> float:
    """台股升降單位。"""
    return 0.01 if p < 10 else 0.05 if p < 50 else 0.1 if p < 100 else 0.5 if p < 500 else 1 if p < 1000 else 5


def _limit(prev: float, up: bool) -> float:
    raw = prev * (1.1 if up else 0.9)
    t = _tick(raw)
    return round((math.floor(raw / t) if up else math.ceil(raw / t)) * t, 2)


def _fin_latest(rows: list[dict], types: tuple[str, ...], names: tuple[str, ...] = ()) -> pd.Series:
    """財報 rows → 依日期排序的數列（同一 type）。type 對不到時用中文 origin_name 比對。"""
    pick = [r for r in rows if r.get("type") in types]
    if not pick and names:
        pick = [r for r in rows if any(n in (r.get("origin_name") or "") for n in names)]
    if not pick:
        return pd.Series(dtype=float)
    s = pd.Series({r["date"]: float(r["value"]) for r in pick}).sort_index()
    return s


def quote_detail(price_rows: list[dict], px: pd.DataFrame, fin_rows: list[dict], bs_rows: list[dict],
                 val: dict, cnyes_quote: dict | None = None) -> dict:
    if px.empty or len(px) < 2:
        return {}
    last, prev = px.iloc[-1], px.iloc[-2]
    raw_last = sorted(price_rows, key=lambda r: r["date"])[-1]
    money = float(raw_last.get("Trading_money") or 0)
    vol_sh = float(last.volume)
    prev_close = float(prev.close)
    out = {
        "date": px.index[-1].strftime("%Y-%m-%d"),
        "open": round(float(last.open), 2), "high": round(float(last.high), 2), "low": round(float(last.low), 2),
        "close": round(float(last.close), 2), "prev_close": round(prev_close, 2),
        "change": round(float(last.close) - prev_close, 2),
        "change_pct": round((float(last.close) / prev_close - 1) * 100, 2),
        "volume_lots": int(round(vol_sh / LOT)),
        "turnover_100m": round(money / 1e8, 2) if money else None,                      # 成交額（億）
        "avg_price": round(money / vol_sh, 2) if money and vol_sh else None,            # 均價
        "amplitude_pct": round((float(last.high) - float(last.low)) / prev_close * 100, 2),
        "limit_up": (cnyes_quote or {}).get("limit_up") or _limit(prev_close, True),
        "limit_down": (cnyes_quote or {}).get("limit_down") or _limit(prev_close, False),
        "high_52w": round(float(px["high"].tail(240).max()), 2),
        "low_52w": round(float(px["low"].tail(240).min()), 2),
        "vol_avg_60d_lots": int(round(px["volume"].tail(60).mean() / LOT)),
    }
    out["vol_vs_60d_pct"] = round(out["volume_lots"] / out["vol_avg_60d_lots"] * 100, 1) if out["vol_avg_60d_lots"] else None

    # 財報（單季）
    eps = _fin_latest(fin_rows, ("EPS",), ("基本每股盈餘",))
    rev = _fin_latest(fin_rows, ("Revenue",), ("營業收入合計",))
    gp = _fin_latest(fin_rows, ("GrossProfit",), ("營業毛利",))
    op = _fin_latest(fin_rows, ("OperatingIncome",), ("營業利益",))
    ni = _fin_latest(fin_rows, ("IncomeAfterTaxes", "EquityAttributableToOwnersOfParent"), ("本期淨利",))
    if len(eps):
        out["eps_quarter"] = round(float(eps.iloc[-1]), 2)
        out["eps_quarter_date"] = eps.index[-1]
        out["eps_ttm"] = round(float(eps.tail(4).sum()), 2) if len(eps) >= 4 else None
    if len(rev) and rev.iloc[-1]:
        q = rev.index[-1]
        r = float(rev.iloc[-1])
        for key, s in (("gross_margin_pct", gp), ("operating_margin_pct", op), ("net_margin_pct", ni)):
            if q in s.index:
                out[key] = round(float(s[q]) / r * 100, 2)

    # 股本、淨值 → 發行股數、市值、每股淨值、週轉率
    cap = _fin_latest(bs_rows, ("OrdinaryShare",), ("普通股股本",))
    eq = _fin_latest(bs_rows, ("EquityAttributableToOwnersOfParent",), ("歸屬於母公司業主之權益",))
    if len(cap) and cap.iloc[-1] > 0:
        shares = float(cap.iloc[-1]) / 10            # 面額 10 元
        out["shares_10k"] = round(shares / 1e4, 2)    # 萬股
        out["market_cap_100m"] = round(shares * out["close"] / 1e8, 0)
        out["turnover_rate_pct"] = round(vol_sh / shares * 100, 3)
        if len(eq):
            bvps = float(eq.iloc[-1]) / shares
            out["bvps"] = round(bvps, 2)
            out["pbr"] = round(out["close"] / bvps, 2) if bvps > 0 else None
    if val:
        out["per"] = val.get("per")
        out["dividend_yield"] = val.get("dividend_yield")
        if val.get("dividend_yield"):
            out["annual_dividend"] = round(out["close"] * val["dividend_yield"] / 100, 2)
        out.setdefault("pbr", val.get("pbr"))
    return out


# ================================================================ 日／月／年 變化比較
def _cmp(cur, prev):
    if cur is None or prev is None:
        return {"value": cur, "prev": prev, "diff": None, "pct": None}
    return {"value": cur, "prev": prev, "diff": round(cur - prev, 2),
            "pct": round((cur / prev - 1) * 100, 2) if prev not in (0, None) else None}


def comparisons(inst_daily: list[dict], margin_rows: list[dict]) -> dict:
    """
    三大法人：今日 vs 昨日；本月累計 vs 上月同期；今年同月同期 vs 去年同期（MoM／YoY）。
    融資、融券、券資比：今日 vs 昨日、vs 約 1 個月前（20 交易日）、vs 約 1 年前（240 交易日）。
    """
    out: dict = {}
    if inst_daily:
        df = pd.DataFrame(inst_daily)
        df["date"] = pd.to_datetime(df["date"])
        df = df.set_index("date").sort_index()
        last_d = df.index[-1]

        def period_sum(start, end):
            return df[(df.index >= start) & (df.index <= end)].sum()

        m_start = last_d.replace(day=1)
        pm_start = (m_start - pd.offsets.MonthBegin(1))
        pm_end = min(pm_start + (last_d - m_start), m_start - pd.Timedelta(days=1))
        py_start, py_end = m_start - pd.DateOffset(years=1), last_d - pd.DateOffset(years=1)
        cur_m, prev_m, prev_y = period_sum(m_start, last_d), period_sum(pm_start, pm_end), period_sum(py_start, py_end)
        has_py = (df.index <= py_end).any() and df.index[0] <= py_start
        rows = []
        for key, label in (("foreign", "外資"), ("trust", "投信"), ("dealer", "自營商"), ("total", "三大法人合計")):
            today = int(df[key].iloc[-1])
            yday = int(df[key].iloc[-2]) if len(df) > 1 else None
            rows.append({
                "key": key, "label": label, "today": today, "yesterday": yday,
                "dod": today - yday if yday is not None else None,
                "mtd": int(cur_m[key]), "prev_mtd": int(prev_m[key]), "mom": int(cur_m[key] - prev_m[key]),
                "prev_ytd_same": int(prev_y[key]) if has_py else None,
                "yoy": int(cur_m[key] - prev_y[key]) if has_py else None,
            })
        out["institutional"] = {
            "date": last_d.strftime("%Y-%m-%d"), "unit": "張", "rows": rows,
            "mtd_range": f"{m_start:%m/%d}–{last_d:%m/%d}",
            "prev_range": f"{pm_start:%m/%d}–{pm_end:%m/%d}",
            "py_range": f"{py_start:%Y/%m/%d}–{py_end:%m/%d}" if has_py else None,
            "note": "MoM＝本月至今 vs 上月同期；YoY＝本月至今 vs 去年同月同期",
        }
    if margin_rows:
        mdf = pd.DataFrame(sorted(margin_rows, key=lambda r: r["date"]))
        mb = pd.to_numeric(mdf.get("MarginPurchaseTodayBalance"), errors="coerce")
        sb = pd.to_numeric(mdf.get("ShortSaleTodayBalance"), errors="coerce")
        ratio = (sb / mb.replace(0, np.nan) * 100).round(2)
        series = {"融資餘額": mb, "融券餘額": sb, "券資比(%)": ratio}
        rows = []
        for label, s in series.items():
            s = s.dropna()
            if s.empty:
                continue
            cur = float(s.iloc[-1])
            at = lambda n: float(s.iloc[-1 - n]) if len(s) > n else None  # noqa: E731
            rows.append({"label": label, "unit": "%" if "%" in label else "張", "value": cur,
                         "dod": _cmp(cur, at(1)), "mom": _cmp(cur, at(20)), "yoy": _cmp(cur, at(240))})
        out["margin"] = {"date": mdf["date"].iloc[-1], "rows": rows,
                         "note": "較昨日／約 1 個月前（20 交易日）／約 1 年前（240 交易日）"}
    return out


# ================================================================ 價量與內外盤背離解讀
def orderflow_read(quote: dict, intra: dict | None, inst: dict | None, px: pd.DataFrame | None = None) -> dict:
    """
    股價方向與外盤比不一致時，拆解漲跌來源（開盤跳空／盤中連續交易／收盤集合競價），
    再依三大法人買賣超判斷是「低接吸籌」還是「拉高掩護出貨」。
    這是盤勢推論，不是確認：內外盤只能看出誰主動成交，看不到委託簿。
    """
    if not quote or quote.get("outer_ratio_pct") is None or quote.get("change_pct") is None:
        return {}
    r, chg = quote["outer_ratio_pct"], quote["change_pct"]
    L = (inst or {}).get("latest") or {}
    foreign, total = L.get("foreign"), L.get("total")

    # 漲跌拆解
    parts = {}
    if intra and intra.get("bars") and intra.get("date") == quote.get("date"):
        b = intra["bars"]
        prev = quote["prev_close"]
        parts = {
            "gap_pct": round((b[0]["o"] / prev - 1) * 100, 2),
            "continuous_pct": round((b[-1]["c"] / b[0]["o"] - 1) * 100, 2),
            "auction_pct": (intra.get("tail30", {}).get("auction") or {}).get("price_chg_pct"),
        }

    def breakdown():
        if not parts:
            return None
        a = parts["auction_pct"]
        return (f"漲跌拆解：開盤跳空 {parts['gap_pct']:+.2f}%、盤中連續交易 {parts['continuous_pct']:+.2f}%"
                + (f"、收盤集合競價 {a:+.2f}%" if a is not None else ""))

    inst_txt = (f"外資 {foreign:+,} 張、三大法人合計 {total:+,} 張" if foreign is not None and total is not None else None)
    pts: list[str] = []

    if chg > 0 and r < 50:
        pattern, title = "up_weak_ask", f"價漲但外盤弱（外盤比 {r:.1f}%）"
        pts.append("被動掛單承接：外盤比低於 50% 而股價收漲，盤中買盤多以限價委買在下方等待，而非主動市價追價；"
                   "賣方雖主動殺價成交（內盤大），但沒有引發買方撤單，下方承接的流動性充足。")
        bd = breakdown()
        if bd:
            auction_share = round(parts["gap_pct"] + (parts["auction_pct"] or 0), 2)
            cont = parts["continuous_pct"]
            if abs(auction_share - cont) < 0.15:
                pts.append(f"漲幅約一半來自開盤跳空與收盤集合競價、一半來自盤中連續交易，"
                           f"集合競價時段的推升力道不容忽視。{bd}。")
            elif auction_share > cont:
                pts.append(f"漲幅主要來自開盤與收盤的集合競價，盤中連續交易屬拉鋸整理。{bd}。")
            else:
                pts.append(f"漲幅主要在盤中連續交易完成，集合競價貢獻有限。{bd}。")
        if total is not None and (foreign or 0) > 0 and total > 0:
            tone = "bull"
            pts.append(f"籌碼面：{inst_txt}，法人買超，屬典型「壓回低接／拉回吸籌」格局。")
        elif total is not None and total < 0:
            tone = "bear"
            pts.append(f"籌碼面：{inst_txt}，法人賣超，需提防「拉開盤、拉尾盤，掩護盤中逢高調節出貨」的走勢。")
        else:
            tone = "neutral"
            if inst_txt:
                pts.append(f"籌碼面：{inst_txt}，外資與法人方向不一致，先觀察後續兩三天的法人動向再判斷。")
    elif chg < 0 and r > 50:
        pattern, title = "down_strong_ask", f"價跌但外盤強（外盤比 {r:.1f}%）"
        pts.append("上方賣壓沉重：外盤比高於 50% 而股價收跌，買方主動追價成交卻推不動價格，"
                   "代表上方有大量限價委賣持續供應，價格被壓住。")
        bd = breakdown()
        if bd:
            pts.append(bd + "。")
        if total is not None and total < 0:
            tone = "bear"
            pts.append(f"籌碼面：{inst_txt}，法人賣超，散戶主動買、法人在上方掛賣，屬「逢高出貨」格局。")
        elif total is not None and total > 0:
            tone = "neutral"
            pts.append(f"籌碼面：{inst_txt}，法人買超，較可能是法人與散戶換手，跌勢未必延續。")
        else:
            tone = "neutral"
    else:
        pattern = "aligned"
        dir_ = "上漲" if chg > 0 else "下跌" if chg < 0 else "平盤"
        title = f"價格與內外盤同向（{dir_}、外盤比 {r:.1f}%）"
        tone = "bull" if chg > 0 and r >= 50 else "bear" if chg < 0 and r <= 50 else "neutral"
        pts.append("主動成交的方向與收盤漲跌一致，盤勢沒有明顯背離。")
        if inst_txt:
            pts.append(f"籌碼面：{inst_txt}。")
    checks = crosscheck(quote, intra, inst, px)
    bull = sum(1 for c in checks if c["signal"] == 1)
    bear = sum(1 for c in checks if c["signal"] == -1)
    if bull - bear >= 2:
        verdict, vt = f"交叉驗證 {bull} 項支持多方、{bear} 項支持空方：偏向「主力吸籌／低接」", "bull"
    elif bear - bull >= 2:
        verdict, vt = f"交叉驗證 {bull} 項支持多方、{bear} 項支持空方：偏向「掩護出貨／賣壓未消」", "bear"
    else:
        verdict, vt = f"交叉驗證 {bull} 項支持多方、{bear} 項支持空方：訊號分歧，暫不下定論", "neutral"
    # 交叉驗證若和第一層判讀相反，以驗證結果為準並說明
    if tone != vt and vt != "neutral":
        pts.append(f"注意：交叉驗證結果與上方的內外盤判讀方向不同，以交叉驗證為準。")
        tone = vt
    elif vt == "neutral" and tone != "neutral":
        pts.append("交叉驗證訊號分歧，上方判讀的可信度降低。")
    return {"pattern": pattern, "title": title, "tone": tone, "points": pts, "breakdown": parts,
            "checks": checks, "verdict": verdict, "verdict_tone": vt,
            "caveat": "內外盤只反映誰主動成交；五檔只有收盤快照、看不到盤中撤單；大單明細與券商分點需付費資料。以上為推論，建議搭配後續幾日確認。"}


def _pivots(prev: pd.Series) -> dict:
    """CDP 逆勢操作系統：以前一日高低收計算。"""
    h, l, c = float(prev.high), float(prev.low), float(prev.close)
    cdp = (h + l + 2 * c) / 4
    return {"AH": cdp + (h - l), "NH": 2 * cdp - l, "CDP": cdp, "NL": 2 * cdp - h, "AL": cdp - (h - l), "prev_high": h, "prev_low": l}


def crosscheck(quote: dict, intra: dict | None, inst: dict | None, px: pd.DataFrame | None) -> list[dict]:
    """
    把內外盤和其他指標並列，每項給 signal：+1 支持多方（吸籌／承接）、-1 支持空方（出貨／賣壓）、0 中性、None 無資料。
    """
    out = []
    close, r = quote.get("close"), quote.get("outer_ratio_pct")

    def add(name, reading, signal, why):
        out.append({"name": name, "reading": reading, "signal": signal, "why": why})

    # 1. VWAP（官方均價）
    vw = quote.get("avg_price")
    if vw and close:
        d = (close / vw - 1) * 100
        if close >= vw and (r or 0) >= 55:
            add("VWAP 均價", f"收盤 {close:,.1f} vs 均價 {vw:,.1f}（{d:+.2f}%）", 1, "站上均價且外盤比 >55%，有效的多方推升")
        elif close >= vw:
            add("VWAP 均價", f"收盤 {close:,.1f} vs 均價 {vw:,.1f}（{d:+.2f}%）", 1, "收在均價之上，當日進場者多數獲利，多方守住平均成本")
        elif (r or 0) >= 50:
            add("VWAP 均價", f"收盤 {close:,.1f} vs 均價 {vw:,.1f}（{d:+.2f}%）", -1, "外盤不弱卻收在均價之下，主動買盤被上方賣單吸收、力道衰退")
        else:
            add("VWAP 均價", f"收盤 {close:,.1f} vs 均價 {vw:,.1f}（{d:+.2f}%）", -1, "收在均價之下，當日買方平均被套")
    else:
        add("VWAP 均價", "—", None, "無資料")

    # 2. 收盤五檔委買委賣
    bids, asks = quote.get("book_bids") or [], quote.get("book_asks") or []
    bsum = sum((b.get("size") or 0) for b in bids)
    asum = sum((a.get("size") or 0) for a in asks)
    if bsum and asum:
        ratio = bsum / asum
        reading = f"委買 {bsum:,} / 委賣 {asum:,} 張（{ratio:.2f} 倍，收盤快照）"
        if ratio <= 0.67 and (r or 0) >= 55:
            add("五檔委買委賣", reading, 1, "上方大賣單 + 外盤大吃單：主動買方在消化上方賣壓（可能是誘空壓盤吸籌）")
        elif ratio >= 1.5 and (r or 50) <= 45:
            add("五檔委買委賣", reading, -1, "下方大買單墊高 + 內盤大量賣出：主力可能倒貨給下方被動買單（誘多）")
        elif ratio >= 1.5:
            add("五檔委買委賣", reading, 1, "收盤時委買明顯多於委賣，下方承接力強")
        elif ratio <= 0.67:
            add("五檔委買委賣", reading, -1, "收盤時委賣明顯多於委買，上方賣壓仍在")
        else:
            add("五檔委買委賣", reading, 0, "委買委賣大致平衡")
    else:
        add("五檔委買委賣", "—", None, "無資料（需 Fugle）")

    # 3. 分價量表：內盤是否集中在成交密集區，且該區守住
    pv = [v for v in (quote.get("price_volumes") or []) if v.get("price") is not None and v.get("volume")]
    if pv:
        hvn = max(pv, key=lambda v: v["volume"])
        below = [v for v in pv if close and v["price"] < close]
        inner_below = sum((v.get("at_bid") or 0) for v in below)
        outer_below = sum((v.get("at_ask") or 0) for v in below)
        reading = f"成交最密集價位 {hvn['price']:,.1f}（{hvn['volume']:,} 張；內 {hvn.get('at_bid') or 0:,}／外 {hvn.get('at_ask') or 0:,}）"
        h_in, h_out = hvn.get("at_bid") or 0, hvn.get("at_ask") or 0
        if close and close >= hvn["price"] and h_in > h_out * 1.5:
            add("分價量表", reading, 1, f"賣方在 {hvn['price']:,.1f} 主動賣出 {h_in:,} 張（外盤僅 {h_out:,}），價格仍守在此價位之上："
                                       "被動買單在密集區承接，支撐有效")
        elif close and close >= hvn["price"] and inner_below > outer_below:
            add("分價量表", reading, 1, "內盤賣單打在成交密集區但沒有跌破，收盤守在其上：密集區支撐有效")
        elif close and close < hvn["price"]:
            add("分價量表", reading, -1, "收盤落在成交密集區之下，該區轉為上方壓力")
        else:
            add("分價量表", reading, 0, "密集區之下以外盤為主，未見賣壓測試支撐")
    else:
        add("分價量表", "—", None, "無資料（需 Fugle）")

    # 4. 平均每筆成交張數（無法分買賣方，只作參考）
    tx, vol = quote.get("transactions"), quote.get("fugle_volume")
    if tx and vol:
        add("平均每筆張數", f"{vol / tx:.1f} 張／筆（{tx:,} 筆）", 0, "免費資料只有全日總筆數，無法分辨大單是買是賣，僅供參考")
    else:
        add("平均每筆張數", "—", None, "無資料")

    # 5. OBV 價量背離（20 日）
    if px is not None and len(px) > 25:
        c = px["close"]
        obv = (np.sign(c.diff().fillna(0)) * px["volume"]).cumsum()
        p_chg = (c.iloc[-1] / c.iloc[-21] - 1) * 100
        o_chg = obv.iloc[-1] - obv.iloc[-21]
        reading = f"20 日股價 {p_chg:+.1f}%，OBV {'上升' if o_chg > 0 else '下降'}"
        if p_chg > 0 and o_chg < 0:
            add("OBV 價量", reading, -1, "價漲但 OBV 下降：上漲缺乏量能支持，買盤不夠真")
        elif p_chg < 0 and o_chg > 0:
            add("OBV 價量", reading, 1, "價跌但 OBV 上升：下跌時有資金逆勢承接")
        else:
            add("OBV 價量", reading, 1 if o_chg > 0 else -1, "價格與 OBV 同向，量能確認趨勢")
    else:
        add("OBV 價量", "—", None, "無資料")

    # 6. CDP／昨高昨低／開盤區間
    if px is not None and len(px) >= 2 and close:
        pv_ = _pivots(px.iloc[-2])
        orb = None
        if intra and intra.get("open30") and intra.get("date") == quote.get("date"):
            orb = (intra["open30"].get("low"), intra["open30"].get("high"))
        pos = ("突破 AH" if close >= pv_["AH"] else "NH 之上" if close >= pv_["NH"] else "CDP 之上" if close >= pv_["CDP"]
               else "NL 之上" if close >= pv_["NL"] else "AL 之上" if close >= pv_["AL"] else "跌破 AL")
        extra = []
        if close > pv_["prev_high"]:
            extra.append("站上昨高")
        elif close < pv_["prev_low"]:
            extra.append("跌破昨低")
        if orb and orb[1] and close > orb[1]:
            extra.append("突破開盤 30 分高點")
        elif orb and orb[0] and close < orb[0]:
            extra.append("跌破開盤 30 分低點")
        reading = f"收盤位於 {pos}（CDP {pv_['CDP']:,.1f}、NH {pv_['NH']:,.1f}、NL {pv_['NL']:,.1f}）" + ("；" + "、".join(extra) if extra else "")
        sig = 1 if (close >= pv_["CDP"] and "跌破開盤 30 分低點" not in extra) else -1
        why = ("關卡之上且未跌破開盤區間，突破較可信" if sig == 1 else "收在 CDP 之下或跌破開盤區間，屬假突破或轉弱")
        if (r or 50) < 50 and sig == 1:
            why += "；外盤偏弱卻守住關卡，是被動買單在關卡附近承接"
        add("CDP／關卡", reading, sig, why)
    else:
        add("CDP／關卡", "—", None, "無資料")

    # 7. 盤後三大法人
    L = (inst or {}).get("latest") or {}
    if L.get("total") is not None:
        t, f = L["total"], L.get("foreign", 0)
        sig = 1 if t > 0 and f >= 0 else -1 if t < 0 and f <= 0 else 0
        add("盤後三大法人", f"外資 {f:+,}、投信 {L.get('trust', 0):+,}、自營 {L.get('dealer', 0):+,}（合計 {t:+,} 張）", sig,
            "法人買超：盤中內盤賣壓由法人承接（壓回低接）" if sig == 1 else
            "法人賣超：盤中拉抬可能是掩護出貨" if sig == -1 else "外資與合計方向不一致")
    else:
        add("盤後三大法人", "—", None, "無資料")

    add("大單明細／券商分點", "—", None, "需逐筆或分點資料（FinMind Sponsor），免費來源無法提供")
    return out


# ================================================================ 今日籌碼快評
def _mag(pct: float | None) -> str:
    a = abs(pct or 0)
    return "微幅" if a < 3 else "明顯" if a < 8 else "大幅"


def _trend_word(today: int, yday: int | None, buy: str = "買超", sell: str = "賣超") -> str:
    word = buy if today > 0 else sell
    if yday is None or yday == 0:
        return f"{word} {today:+,} 張"
    if (today > 0) != (yday > 0):
        return f"由{'賣' if today > 0 else '買'}轉{word} {today:+,} 張"
    return f"{word}{'擴大' if abs(today) > abs(yday) else '縮小'}至 {today:+,} 張"


INST_MIN_SHARE = 3.0    # 法人淨買賣超占當日成交量 < 3% 視為觀望
MARGIN_MIN_PCT = 1.0    # 融資日變化 < 1% 視為持平


def chip_pulse(cmp: dict, volume_lots: int | None = None) -> dict:
    """
    今日籌碼快評：法人買賣超 × 融資增減的四種格局，加上軋空條件。
    法人或融資「完全持平」另成中性情境，不會被歸入破底停損。
    """
    ins = {r["key"]: r for r in (cmp.get("institutional") or {}).get("rows", [])}
    mg = {r["label"]: r for r in (cmp.get("margin") or {}).get("rows", [])}
    if "total" not in ins or "融資餘額" not in mg:
        return {}
    t = ins["total"]
    inst_net, inst_y, inst_dod = t["today"], t.get("yesterday"), t.get("dod")
    m = mg["融資餘額"]["dod"]
    margin_diff, m_pct = int(m.get("diff") or 0), m.get("pct")
    ratio = mg.get("券資比(%)", {}).get("value") or 0.0
    names = {"foreign": "外資", "trust": "投信", "dealer": "自營商"}
    parts = {k: ins[k] for k in names if k in ins}
    lead = max(parts, key=lambda k: abs(parts[k]["today"])) if parts else None

    # 重要性門檻：數字太小的買賣超／融資變化不構成格局，避免把 -6 張說成「大額調節」
    notes = []
    inst_dir = (inst_net > 0) - (inst_net < 0)
    if volume_lots and inst_net and abs(inst_net) / volume_lots * 100 < INST_MIN_SHARE:
        notes.append(f"法人淨額僅占成交量 {abs(inst_net) / volume_lots * 100:.1f}%，視為觀望")
        inst_dir = 0
    marg_dir = (margin_diff > 0) - (margin_diff < 0)
    if margin_diff and m_pct is not None and abs(m_pct) < MARGIN_MIN_PCT:
        notes.append(f"融資變化僅 {m_pct:+.1f}%，視為持平")
        marg_dir = 0

    if inst_dir > 0 and marg_dir < 0:
        signal, tone = "籌碼高度集中（強烈多頭）", "bull"
        state = f"法人買進，融資{_mag(m_pct)}退場"
        desc = "法人持續吃貨吸收浮額，散戶融資退場，籌碼沉澱有利續漲。"
        watch = "觀察法人買超是否延續、融資是否持續下降，籌碼集中度能否維持。"
    elif inst_dir > 0 and marg_dir > 0:
        signal, tone = "內外資與散戶共襄盛舉（偏多但浮額增加）", "neutral"
        state = f"法人多頭買進，融資{_mag(m_pct)}追價"
        desc = "雖然買盤主要由機構法人驅動，但融資亦跟進進場，需觀察盤中是否由散戶追高，提防短線震盪洗盤。"
        watch = f"{names[lead] if lead else '法人'}買超是否具連續性，以及融資是否過度膨脹導致籌碼凌亂。"
    elif inst_dir < 0 and marg_dir > 0:
        signal, tone = "高檔調節 / 散戶接刀（空方警訊）", "bear"
        state = f"法人調節賣出，融資{_mag(m_pct)}接盤"
        desc = (f"法人調節賣超，散戶融資{_mag(m_pct)}增加接盤，籌碼由集中轉發散，"
                + ("易引發融資多殺多。" if abs(m_pct or 0) >= 3 else "若持續擴大，易引發融資多殺多。"))
        watch = "留意法人是否持續調節，以及股價轉弱時融資多殺多的風險。"
    elif inst_dir < 0 and marg_dir < 0:
        signal, tone = "破底停損 / 融資斷頭潮（恐慌整理）", "bear"
        state = f"法人賣出，融資{_mag(m_pct)}停損退場"
        desc = "法人賣壓持續，融資停損退場。"
        watch = "靜待融資減幅擴大與法人賣超收斂，以尋找落底點。"
    elif inst_dir == 0 and marg_dir == 0:
        signal, tone = "多空觀望", "neutral"
        state = "法人與融資變化都不明顯" if notes else "法人與融資皆無變化"
        desc, watch = "法人與散戶都沒有明顯動作。", "等待法人表態。"
    elif inst_dir == 0:
        signal, tone = "法人觀望、散戶" + ("加碼" if margin_diff > 0 else "減碼"), "neutral"
        state = f"法人{'動作不明顯' if notes else '無動作'}，融資{_mag(m_pct)}{'增加' if margin_diff > 0 else '減少'}"
        desc = "法人沒有表態，籌碼變化來自散戶。" + ("追價風險較高。" if margin_diff > 0 else "")
        watch = "等待法人表態後再判斷方向。"
    else:
        signal, tone = ("法人買超、散戶觀望" if inst_dir > 0 else "法人賣超、散戶觀望"), ("bull" if inst_dir > 0 else "bear")
        state = f"法人{'買進' if inst_dir > 0 else '賣出'}，融資持平"
        desc = f"籌碼變化主要由法人{'買進' if inst_dir > 0 else '調節'}造成，散戶沒有明顯跟進。"
        watch = "觀察法人動向是否延續。"

    # 關鍵解讀：主導法人的變化 + 合計 + 融資
    key = []
    if lead:
        key.append(f"{names[lead]}{_trend_word(parts[lead]['today'], parts[lead].get('yesterday'))}")
    tot = f"三大法人合計淨{'買超' if inst_net >= 0 else '賣超'} {inst_net:+,} 張"
    if inst_dod is not None:
        tot += f"（較昨日 {inst_dod:+,} 張）"
    key.append(("帶動" if lead and (parts[lead]["today"] > 0) == (inst_net > 0) else "") + tot)
    key_txt = "，".join(key) + f"；融資{'同步增持' if margin_diff > 0 and inst_net > 0 else '增加' if margin_diff > 0 else '減少' if margin_diff < 0 else '持平'} {abs(margin_diff):,} 張"
    key_txt += f"（{m_pct:+.1f}%）。" if m_pct is not None else "。"
    key_txt += desc
    if notes:
        key_txt += "（" + "；".join(notes) + "）"

    # 軋空
    if ratio > 25.0:
        squeeze = f"⚠️ 券資比達 {ratio:.1f}%，具備高軋空潛能。"
    elif ratio < 1.0:
        squeeze = f"券資比僅 {ratio:.2f}%，此檔標的幾無券單軋空題材。"
    else:
        squeeze = f"券資比 {ratio:.2f}%，軋空動能有限。"

    return {"label": signal, "stance": {"bull": "偏多", "bear": "偏空", "neutral": "中性"}[tone], "tone": tone,
            "state": state, "key": key_txt, "watch": squeeze + "後續觀察重點：" + watch,
            "bullets": [f"籌碼狀態：{state}", f"關鍵解讀：{key_txt}", f"後續觀察：{squeeze}後續觀察重點：{watch}"],
            "headline": f"今日籌碼快評：【{signal}】"}


# ---------------------------------------------------------------- 換手率
def turnover_read(df: pd.DataFrame, shares: float | None, days: int = 250) -> dict:
    """換手率（週轉率）＝ 成交股數 ÷ 發行股數。以自身一年分布判斷高低，避免大型股與小型股用同一把尺。"""
    if df is None or df.empty or not shares:
        return {}
    d = df.tail(days + 1)
    tr = d["volume"] / float(shares) * 100
    today = float(tr.iloc[-1])
    ma = lambda n: float(tr.tail(n).mean())  # noqa: E731
    ma5, ma20, ma60 = ma(5), ma(20), ma(60)
    pctile = float((tr.tail(days) <= today).mean() * 100)
    rel = today / ma20 if ma20 else None
    close = d["close"]
    chg = float(close.iloc[-1] / close.iloc[-2] - 1) * 100 if len(close) > 1 else 0.0
    hi, lo = float(close.tail(days).max()), float(close.tail(days).min())
    pos = (float(close.iloc[-1]) - lo) / (hi - lo) if hi > lo else 0.5
    if rel is None:
        vol = "量平"
    elif rel >= 2:
        vol = "爆量"
    elif rel >= 1.3:
        vol = "放量"
    elif rel <= 0.6:
        vol = "量縮"
    else:
        vol = "量平"
    up = chg > 0.3
    down = chg < -0.3
    fp = lambda v: f"{v:.2f}%" if v >= 1 else f"{v:.3f}%"  # noqa: E731
    rx = f"今日換手 {fp(today)}，為 20 日均（{fp(ma20)}）的 {rel:.1f} 倍" if rel else f"今日換手 {fp(today)}"
    if vol in ("爆量", "放量") and up and pos >= 0.8:
        label, stance, read = "高檔放量換手", "neutral", (
            f"{rx}，股價位於一年區間 {pos * 100:.0f}% 高位。追價買盤與獲利了結同時湧現，"
            "籌碼由舊手換到新手；若隔日無法守住今日低點，需提防主力趁量出貨。")
    elif vol in ("爆量", "放量") and up:
        label, stance, read = "放量上漲、換手積極", "bull", (
            f"{rx}，收紅且換手放大，代表買盤主動承接賣壓；量能若能維持，漲勢較健康。")
    elif vol in ("爆量", "放量") and down and pos <= 0.2:
        label, stance, read = "低檔爆量換手", "neutral", (
            f"{rx}，股價在一年區間低檔 {pos * 100:.0f}%。可能是停損殺出，也可能是低接換手；"
            "觀察後續是否量縮止跌、不再破今日低點。")
    elif vol in ("爆量", "放量") and down:
        label, stance, read = "放量下跌、籌碼鬆動", "bear", (
            f"{rx}，收黑且換手放大，代表賣壓湧出、籌碼由穩定持有者流出。")
    elif vol == "量縮" and up:
        label, stance, read = "量縮上漲（惜售）", "neutral", (
            f"{rx}，上漲但換手偏低：持股者惜售、籌碼穩定，但追價意願也不強。")
    elif vol == "量縮" and down:
        label, stance, read = "量縮整理", "neutral", (
            f"{rx}，下跌但換手偏低：賣壓不大，屬量縮整理。")
    else:
        label, stance, read = "換手正常", "neutral", f"{rx}，換手率在正常範圍。"
    if pctile >= 90:
        read += f"換手率處一年 {pctile:.0f} 百分位的高檔，市場關注度明顯升高。"
    elif pctile <= 10:
        read += f"換手率處一年 {pctile:.0f} 百分位的低檔，交投冷清。"
    hist = [{"t": t.strftime("%Y-%m-%d"), "v": round(float(v), 3)} for t, v in tr.tail(60).items()]
    return {
        "date": d.index[-1].strftime("%Y-%m-%d"),
        "rate_pct": round(today, 3), "ma5_pct": round(ma5, 3), "ma20_pct": round(ma20, 3), "ma60_pct": round(ma60, 3),
        "rel_20d": round(rel, 2) if rel else None, "percentile_1y": round(pctile, 0),
        "cum_20d_pct": round(float(tr.tail(20).sum()), 2),
        "price_chg_pct": round(chg, 2), "range_pos_pct": round(pos * 100, 0),
        "volume_state": vol, "label": label, "stance": stance, "read": read,
        "shares_issued": int(shares), "history": hist,
    }


# ---------------------------------------------------------------- 期貨 / 選擇權未平倉
def futopt_codes(info_rows: list[dict], name: str) -> tuple[str | None, str | None]:
    """用 TaiwanFutOptDailyInfo 的中文名稱對應個股期貨／選擇權代號（例：台積電 → CDF / CDO）。"""
    if not name:
        return None, None

    def pick(kind: str, suffix: str, tail: str) -> str | None:
        rows = [r for r in info_rows if r.get("type") == kind and len(str(r.get("code", ""))) == 3
                and str(r["code"]).endswith(tail) and str(r.get("name", "")).endswith(suffix)
                and "小型" not in str(r.get("name")) and "1000股" not in str(r.get("name"))]
        exact = [r["code"] for r in rows if r["name"] == f"{name}{suffix}"]
        if exact:
            return exact[0]
        loose = sorted(r["code"] for r in rows if str(r["name"]).startswith(name)
                       and len(str(r["name"])) - len(name) - len(suffix) <= 3)   # 例：元大台灣50 → 元大台灣50ETF期貨
        return loose[0] if loose else None

    fut = pick("TaiwanFuturesDaily", "期貨", "F")
    opts = [r["code"] for r in info_rows if r.get("type") == "TaiwanOptionDaily" and len(str(r.get("code", ""))) == 3
            and str(r["code"]).endswith("O") and str(r.get("name", "")).startswith(name) and str(r["name"]).endswith("選擇權")
            and "1000股" not in str(r["name"])]
    if fut and f"{fut[:2]}O" in opts:     # 同一標的的期貨與選擇權代號前兩碼相同（CDF / CDO）
        return fut, f"{fut[:2]}O"
    return fut, pick("TaiwanOptionDaily", "選擇權", "O")


def _pos_rows(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    if "trading_session" in df:
        df = df[df["trading_session"] == "position"].copy()
    df = df[df["contract_date"].astype(str).str.fullmatch(r"\d{6}(W\d|F\d)?")]   # 去掉價差組合
    for c in ("open_interest", "volume", "settlement_price", "close"):
        if c in df:
            df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)
    return df


def _oi_quadrant(price_up: bool | None, oi_pct: float | None, what: str = "未平倉") -> tuple[str, str, str]:
    """價格 × 未平倉 四象限"""
    if oi_pct is None or price_up is None:
        return "資料不足", "neutral", ""
    if abs(oi_pct) < 1:
        return f"{what}持平", "neutral", f"{what}變化 {oi_pct:+.1f}%，多空沒有明顯加減碼。"
    if price_up and oi_pct > 0:
        return "價漲＋未平倉增：新多進場", "bull", f"上漲同時{what}增加 {oi_pct:+.1f}%，代表有新資金建立多單，漲勢有籌碼支撐。"
    if price_up:
        return "價漲＋未平倉減：空單回補", "neutral", f"上漲但{what}減少 {oi_pct:+.1f}%，漲勢主要來自空方回補，後續追價力道待確認。"
    if oi_pct > 0:
        return "價跌＋未平倉增：新空進場", "bear", f"下跌同時{what}增加 {oi_pct:+.1f}%，代表新空單（或避險空單）進場，壓力較大。"
    return "價跌＋未平倉減：多單了結", "neutral", f"下跌但{what}減少 {oi_pct:+.1f}%，屬多單獲利了結／停損，賣壓隨部位減少而趨緩。"


def stock_futures(rows: list[dict], spot: pd.Series | None = None) -> dict:
    df = _pos_rows(rows)
    if df.empty:
        return {}
    daily = df.groupby("date").agg(oi=("open_interest", "sum"), volume=("volume", "sum")).sort_index()
    daily = daily[daily["oi"] > 0]
    if daily.empty:
        return {}
    last = daily.index[-1]
    near_rows = df[(df["date"] == last) & df["contract_date"].astype(str).str.fullmatch(r"\d{6}")].sort_values("contract_date")
    near = near_rows.iloc[0] if not near_rows.empty else None
    oi = int(daily["oi"].iloc[-1])
    prev = int(daily["oi"].iloc[-2]) if len(daily) > 1 else None
    chg = lambda n: int(oi - daily["oi"].iloc[-1 - n]) if len(daily) > n else None  # noqa: E731
    oi_pct = round((oi / prev - 1) * 100, 2) if prev else None
    out = {"date": last, "oi": oi, "oi_chg_1d": chg(1), "oi_chg_5d": chg(5), "oi_chg_20d": chg(20),
           "oi_chg_1d_pct": oi_pct, "volume": int(daily["volume"].iloc[-1]),
           "oi_ma20": int(daily["oi"].tail(20).mean()),
           "oi_chg_5d_pct": round((oi / float(daily["oi"].iloc[-6]) - 1) * 100, 2) if len(daily) > 5 and daily["oi"].iloc[-6] else None}
    price_up = None
    if near is not None:
        out["near_contract"] = str(near["contract_date"])
        out["near_settle"] = float(near["settlement_price"])
        out["near_oi"] = int(near["open_interest"])
    if spot is not None and len(spot):
        s = spot.copy()
        s.index = pd.to_datetime(s.index).strftime("%Y-%m-%d")
        if last in s.index:
            sp = float(s.loc[last])
            out["spot"] = sp
            if out.get("near_settle"):
                out["basis"] = round(out["near_settle"] - sp, 2)
                out["basis_pct"] = round((out["near_settle"] / sp - 1) * 100, 2)
            pi = list(s.index).index(last)
            if pi > 0:
                price_up = sp >= float(s.iloc[pi - 1])
    label, stance, read = _oi_quadrant(price_up, oi_pct, "期貨未平倉")
    if oi < 1000 or (out["oi_chg_1d"] is not None and abs(out["oi_chg_1d"]) < 50):
        if oi < 1000:
            label, stance = "未平倉量小", "neutral"
            read = f"個股期貨總未平倉僅 {oi:,} 口（較昨日 {out['oi_chg_1d'] or 0:+,} 口），部位太小，增減不具方向意義。"
        elif label not in ("期貨未平倉持平",):
            label, stance = "期貨未平倉持平", "neutral"
            read = f"期貨未平倉僅變動 {out['oi_chg_1d']:+,} 口（{oi_pct:+.1f}%），多空沒有明顯加減碼。"
    if out.get("basis_pct") is not None:
        b = out["basis_pct"]
        read += (f"近月{'正' if b >= 0 else '逆'}價差 {b:+.2f}%，" +
                 ("期貨溢價，市場情緒偏多。" if b > 0.3 else
                  "期貨折價，偏空或反映即將除息。" if b < -0.3 else "期現貨價差不大。"))
    hist = [{"t": t, "v": int(v)} for t, v in daily["oi"].tail(40).items()]
    out.update({"label": label, "stance": stance, "read": read, "history": hist})
    return out


def _strike_peaks(df: pd.DataFrame) -> dict:
    by = df.groupby(["call_put", "strike_price"])["open_interest"].sum()
    out = {}
    for cp in ("call", "put"):
        if cp in by.index.get_level_values(0):
            s = by.loc[cp]
            s = s[s > 0]
            if len(s):
                out[f"{cp}_max_strike"] = float(s.idxmax())
                out[f"{cp}_max_oi"] = int(s.max())
    return out


def option_chain(day_df: pd.DataFrame, spot: float | None, n: int = 4) -> dict:
    """近月 T 字報價：價平上下各 n 檔履約價的買／賣權收盤、結算、量、未平倉。收盤 0 視為當日無成交。"""
    if day_df.empty:
        return {}
    last = pd.to_datetime(day_df["date"].iloc[0]).date()
    exp = {c: _expiry_date(c) for c in day_df["contract_date"].astype(str).unique()}
    live = sorted((e, c) for c, e in exp.items() if e and e >= last)
    if not live:
        return {}
    e, code = live[0]
    df = day_df[day_df["contract_date"].astype(str) == code].copy()
    df["strike_price"] = pd.to_numeric(df["strike_price"], errors="coerce")
    strikes = sorted(df["strike_price"].dropna().unique())
    if not strikes:
        return {}
    ref = spot if spot else strikes[len(strikes) // 2]
    i = min(range(len(strikes)), key=lambda k: abs(strikes[k] - ref))
    pick = strikes[max(0, i - n): i + n + 1]
    rows = []
    for k in pick:
        r = {"strike": float(k), "atm": bool(k == strikes[i])}
        for cp in ("call", "put"):
            x = df[(df["strike_price"] == k) & (df["call_put"] == cp)]
            if x.empty:
                r[cp] = None
                continue
            x = x.iloc[0]
            close = float(x.get("close", 0) or 0)
            r[cp] = {"close": close or None, "settle": float(x.get("settlement_price", 0) or 0) or None,
                     "volume": int(x.get("volume", 0) or 0), "oi": int(x.get("open_interest", 0) or 0)}
        rows.append(r)
    return {"contract": code, "expiry": e.isoformat(), "days_to_expiry": (e - last).days,
            "spot": round(float(spot), 2) if spot else None, "rows": rows}


def stock_options(rows: list[dict], spot: float | None = None) -> dict:
    df = _pos_rows(rows)
    if df.empty:
        return {}
    by = df.groupby(["date", "call_put"])["open_interest"].sum().unstack(fill_value=0).sort_index()
    by = by[(by.get("call", 0) + by.get("put", 0)) > 0]
    if by.empty:
        return {}
    last = by.index[-1]
    c, p = int(by["call"].iloc[-1]) if "call" in by else 0, int(by["put"].iloc[-1]) if "put" in by else 0
    pc = round(p / c, 2) if c else None
    pc_prev = None
    if len(by) > 1 and by["call"].iloc[-2]:
        pc_prev = round(float(by["put"].iloc[-2] / by["call"].iloc[-2]), 2)
    out = {"date": last, "call_oi": c, "put_oi": p, "pc_ratio": pc, "pc_ratio_prev": pc_prev, **_strike_peaks(df[df["date"] == last])}
    try:
        out["chain"] = option_chain(df[df["date"] == last], spot)
    except Exception:   # 報價表是附加資訊，失敗不影響 OI 判讀
        out["chain"] = {}
    total = c + p
    if total < 500:
        out.update({"label": "流動性低", "stance": "neutral",
                    "read": f"個股選擇權未平倉合計僅 {total:,} 口，成交稀少，參考性有限。"})
        return out
    if pc is None:
        lab, st = "資料不足", "neutral"
    elif pc >= 1.2:
        lab, st = "Put 未平倉偏多（賣方撐盤）", "bull"
    elif pc <= 0.7:
        lab, st = "Call 未平倉偏多（賣方壓盤）", "bear"
    else:
        lab, st = "P/C 中性", "neutral"
    rd = f"P/C 未平倉比 {pc}" + (f"（前日 {pc_prev}）" if pc_prev is not None else "") + "。"
    if out.get("call_max_strike") and out.get("put_max_strike"):
        rd += f"買權最大未平倉在 {out['call_max_strike']:g}（壓力）、賣權最大未平倉在 {out['put_max_strike']:g}（支撐）。"
    out.update({"label": lab, "stance": st, "read": rd})
    return out


def market_futopt(tx_rows: list[dict], inst_rows: list[dict], txo_today: list[dict], txo_prev: list[dict],
                  txo_inst: list[dict]) -> dict:
    """大盤：台指期未平倉、三大法人台指期淨部位、TXO P/C 與最大未平倉履約價、外資選擇權部位。"""
    out: dict = {}
    reads: list[dict] = []
    fut = _pos_rows(tx_rows)
    if not fut.empty:
        daily = fut.groupby("date")["open_interest"].sum().sort_index()
        daily = daily[daily > 0]
        near = fut[fut["contract_date"].astype(str).str.fullmatch(r"\d{6}")].sort_values(["date", "contract_date"]).groupby("date").first()
        settle = near["settlement_price"]
        if len(daily):
            last = daily.index[-1]
            oi, prev = int(daily.iloc[-1]), (int(daily.iloc[-2]) if len(daily) > 1 else None)
            px_up = bool(settle.loc[last] >= settle.iloc[-2]) if len(settle) > 1 and last in settle.index else None
            oi_pct = round((oi / prev - 1) * 100, 2) if prev else None
            lab, st, rd = _oi_quadrant(px_up, oi_pct, "台指期未平倉")
            out["tx"] = {"date": last, "oi": oi, "oi_chg_1d": oi - prev if prev else None, "oi_chg_1d_pct": oi_pct,
                         "settle": float(settle.loc[last]) if last in settle.index else None,
                         "settle_chg": float(settle.iloc[-1] - settle.iloc[-2]) if len(settle) > 1 else None,
                         "label": lab, "stance": st,
                         "history": [{"t": t, "v": int(v)} for t, v in daily.tail(40).items()]}
            reads.append({"area": "台指期", "tone": st, "text": f"{lab}。{rd}"})
    inst = pd.DataFrame(inst_rows)
    if not inst.empty:
        inst["net"] = pd.to_numeric(inst["long_open_interest_balance_volume"]) - pd.to_numeric(inst["short_open_interest_balance_volume"])
        piv = inst.pivot_table(index="date", columns="institutional_investors", values="net", aggfunc="sum").sort_index()
        rows = []
        for who in ("外資", "投信", "自營商"):
            if who in piv:
                s = piv[who].dropna()
                rows.append({"who": who, "net": int(s.iloc[-1]),
                             "chg_1d": int(s.iloc[-1] - s.iloc[-2]) if len(s) > 1 else None,
                             "chg_5d": int(s.iloc[-1] - s.iloc[-6]) if len(s) > 5 else None})
        out["tx_inst"] = {"date": piv.index[-1], "rows": rows,
                          "foreign_history": [{"t": t, "v": int(v)} for t, v in piv.get("外資", pd.Series(dtype=float)).dropna().tail(40).items()]}
        f = next((r for r in rows if r["who"] == "外資"), None)
        if f:
            side = "淨多單" if f["net"] > 0 else "淨空單"
            txt = f"外資台指期{side} {abs(f['net']):,} 口"
            st = "neutral"
            if f["chg_1d"]:
                more_long = f["chg_1d"] > 0
                verb = ("空單回補" if f["net"] < 0 else "多單加碼") if more_long else ("空單加碼" if f["net"] < 0 else "多單減碼")
                txt += f"，較前日 {f['chg_1d']:+,} 口（{verb}）"
                st = "bull" if more_long else "bear"
            if f.get("chg_5d") is not None:
                txt += f"；近 5 日 {f['chg_5d']:+,} 口"
            t_ = next((r for r in rows if r["who"] == "投信"), None)
            txt += "。外資空單常含現貨避險，看「增減方向」比看絕對值重要"
            if t_ and abs(t_["net"]) > 10000:
                txt += f"；投信{'淨多' if t_['net'] > 0 else '淨空'} {abs(t_['net']):,} 口多為 ETF 避險／曝險部位"
            reads.append({"area": "法人期貨", "tone": st, "text": txt + "。"})
    opt = _pos_rows(txo_today)
    if not opt.empty:
        last = opt["date"].max()
        o = opt[opt["date"] == last]
        c, p = int(o[o["call_put"] == "call"]["open_interest"].sum()), int(o[o["call_put"] == "put"]["open_interest"].sum())
        prev = _pos_rows(txo_prev)
        pc_prev = None
        if not prev.empty:
            pc_c = prev[prev["call_put"] == "call"]["open_interest"].sum()
            pc_prev = round(float(prev[prev["call_put"] == "put"]["open_interest"].sum() / pc_c), 2) if pc_c else None
        months = sorted({x[:6] for x in o["contract_date"].astype(str).unique()})
        near = months[0] if months else None
        peaks = _strike_peaks(o[o["contract_date"].astype(str).str.startswith(near)]) if near else {}   # 當月月選＋週選合計
        pc = round(p / c, 2) if c else None
        out["txo"] = {"date": last, "call_oi": c, "put_oi": p, "pc_ratio": pc, "pc_ratio_prev": pc_prev,
                      "near_contract": near, **peaks}
        if pc is not None:
            st = "bull" if pc >= 1.2 else "bear" if pc <= 0.8 else "neutral"
            txt = f"TXO P/C 未平倉比 {pc}" + (f"（前日 {pc_prev}，{'上升' if pc > pc_prev else '下降' if pc < pc_prev else '持平'}）" if pc_prev else "")
            txt += "；台灣慣例以賣方角度解讀：比值高＝賣 Put 撐盤多、偏多，比值低＝賣 Call 壓盤多、偏空。"
            if peaks.get("call_max_strike") and peaks.get("put_max_strike"):
                txt += f"{near} 到期（月選＋週選合計）買權最大未平倉 {peaks['call_max_strike']:g}（壓力）、賣權最大未平倉 {peaks['put_max_strike']:g}（支撐）。"
            reads.append({"area": "選擇權", "tone": st, "text": txt})
    oi = pd.DataFrame(txo_inst)
    if not oi.empty:
        oi = oi[oi["date"] == oi["date"].max()]
        res = {}
        for who in ("外資", "自營商"):
            r = oi[oi["institutional_investors"] == who]
            for cp, key in (("買權", "call"), ("賣權", "put")):
                x = r[r["call_put"] == cp]
                if len(x):
                    res[f"{who}_{key}_net"] = int(x["long_open_interest_balance_volume"].sum() - x["short_open_interest_balance_volume"].sum())
        out["txo_inst"] = {"date": oi["date"].max(), **res}
        fc, fp = res.get("外資_call_net"), res.get("外資_put_net")
        if fc is not None and fp is not None:
            if fc > 0 and fp < 0:
                st, v = "bull", "買 Call、賣 Put，偏多佈局"
            elif fc < 0 and fp > 0:
                st, v = "bear", "賣 Call、買 Put，偏空佈局"
            else:
                st, v = "neutral", "Call／Put 同向，屬價差或波動率交易，方向性不明"
            reads.append({"area": "外資選擇權", "tone": st,
                          "text": f"外資買權淨{'多' if fc >= 0 else '空'} {abs(fc):,} 口、賣權淨{'多' if fp >= 0 else '空'} {abs(fp):,} 口：{v}。"})
    out["read"] = reads
    sc = sum(1 if r["tone"] == "bull" else -1 if r["tone"] == "bear" else 0 for r in reads)
    out["overall"] = "偏多" if sc >= 2 else "偏空" if sc <= -2 else "中性"
    return out


# ---------------------------------------------------------------- 結構共振：支撐／壓力地圖 × 換手 × 期權 OI
# 定位：背景風險與位置驗證，不是進場觸發。進場仍看 K 棒收回、回測不破、VWAP、主動買盤。
def futures_ohlc(rows: list[dict]) -> pd.DataFrame:
    """台指期近月連續序列（日盤 position 列），用來當大盤結構的代理。"""
    df = _pos_rows(rows)
    if df.empty:
        return pd.DataFrame()
    df = df[df["contract_date"].astype(str).str.fullmatch(r"\d{6}") & (df["volume"] > 0)]
    near = df.sort_values(["date", "volume"], ascending=[True, False]).groupby("date").first()   # 成交量最大＝主力合約
    close = near["settlement_price"].where(near["settlement_price"] > 0, near["close"])
    col = lambda k: pd.to_numeric(near[k], errors="coerce").where(lambda x: x > 0, close) if k in near else close  # noqa: E731
    out = pd.DataFrame({"open": col("open"), "high": col("max"), "low": col("min"), "close": close,
                        "volume": near["volume"]})
    out.index = pd.to_datetime(out.index)
    return out[out["close"] > 0]


def structure_levels(df: pd.DataFrame, chips: dict | None = None) -> list[dict]:
    """現貨結構價位：均線、前低／前高（不含今日）、成本密集區。"""
    if df is None or len(df) < 21:
        return []
    c, prev = df["close"], df.iloc[:-1]
    lv = [{"name": "月線 MA20", "price": float(c.tail(20).mean())},
          {"name": "20 日前低", "price": float(prev["low"].tail(20).min())},
          {"name": "20 日前高", "price": float(prev["high"].tail(20).max())}]
    if len(df) >= 61:
        lv += [{"name": "季線 MA60", "price": float(c.tail(60).mean())},
               {"name": "60 日前低", "price": float(prev["low"].tail(60).min())},
               {"name": "60 日前高", "price": float(prev["high"].tail(60).max())}]
    if chips:
        if chips.get("support"):
            lv.append({"name": "成本密集區（HVN）", "price": float(chips["support"])})
        if chips.get("resistance"):
            lv.append({"name": "上方套牢區", "price": float(chips["resistance"])})
        if chips.get("value_area"):
            lv.append({"name": "成交密集下緣", "price": float(chips["value_area"][0])})
    return [{**x, "price": round(x["price"], 2)} for x in lv]


def _expiry_date(code: str) -> date | None:
    """期交所到期日：月選＝第三個週三；Wn＝第 n 個週三；Fn＝第 n 個週五。"""
    m = re.fullmatch(r"(\d{4})(\d{2})(?:([WF])(\d))?", str(code))
    if not m:
        return None
    y, mo = int(m.group(1)), int(m.group(2))
    kind, n = m.group(3) or "W", int(m.group(4) or 3)
    wd = 2 if kind == "W" else 4
    first = date(y, mo, 1)
    d = first + timedelta(days=(wd - first.weekday()) % 7 + 7 * (n - 1))
    return d if d.month == mo else None


def oi_map(rows: list[dict], spot: float, wide: float, min_total: int = 500) -> dict:
    """以最近交易日、最近到期月份（月選＋週選）的未平倉，建立 Put 支撐帶／Call 壓力帶，並與前一日比較。"""
    df = _pos_rows(rows)
    if df.empty or not spot:
        return {}
    dates = sorted(df["date"].unique())
    last = dates[-1]
    today = df[df["date"] == last]
    month = min(str(x)[:6] for x in today["contract_date"].astype(str))
    sel = lambda x: x[x["contract_date"].astype(str).str.startswith(month)]  # noqa: E731
    cur = sel(today).groupby(["call_put", "strike_price"])["open_interest"].sum()
    prv = sel(df[df["date"] == dates[-2]]).groupby(["call_put", "strike_price"])["open_interest"].sum() if len(dates) > 1 else None
    total = int(cur.sum())
    exps = sorted(e for e in (_expiry_date(c) for c in today["contract_date"].astype(str).unique()) if e and e >= date.fromisoformat(last))
    out = {"date": last, "month": month, "total_oi": total, "spot": round(spot, 2),
           "next_expiry": exps[0].isoformat() if exps else None,
           "days_to_expiry": (exps[0] - date.fromisoformat(last)).days if exps else None,
           "illiquid": total < min_total}

    def band(cp: str, below: bool) -> list[dict]:
        if cp not in cur.index.get_level_values(0):
            return []
        s = cur.loc[cp]
        s = s[(s.index < spot) if below else (s.index > spot)]
        s = s[s > 0].sort_values(ascending=False).head(3)
        res = []
        for k, v in s.items():
            p = None
            if prv is not None and (cp, k) in prv.index:
                p = int(prv.loc[(cp, k)])
            chg = int(v - p) if p is not None else None
            chg_pct = round((v / p - 1) * 100, 1) if p else None
            dist = round((k / spot - 1) * 100, 2)
            trend = ("新增" if p in (None, 0) else "快速減少（支撐／壓力可能正在消失）" if chg_pct is not None and chg_pct <= -15
                     else "增加中" if chg and chg > 0 else "減少" if chg and chg < 0 else "持平")
            res.append({"strike": float(k), "oi": int(v), "chg": chg, "chg_pct": chg_pct, "dist_pct": dist,
                        "trend": trend, "far": abs(dist) > wide})
        return res

    out["put_band"] = band("put", True)
    out["call_band"] = band("call", False)
    return out


# 回測（2330，2020/10–2026/10，六年）：個股期貨未平倉 5 日變化 × 換手（當日量 ÷ 20 日均量）
OI_BUILD_BIG = 5.0       # 5 日增加 > 5%：正常換手時 10 日超額 +2.1%（t 2.8，7 個年度中 5 個為正；新增的第一年樣本外也成立）
OI_BUILD_SMALL = 2.2     # 小增 2.2–5% 卻放量：10 日超額 −1.7%（t −1.8，6 個年度中 5 個為負）


def oi_build_signal(fut: dict | None, rel: float | None, validated: bool = False) -> dict | None:
    """個股期貨未平倉 5 日累積 × 換手的確認訊號；未平倉太少（< 1,000 口）不判讀。"""
    if not fut or rel is None or (fut.get("oi") or 0) < 1000:
        return None
    pct = fut.get("oi_chg_5d_pct")
    if pct is None:
        return None
    note = "" if validated else "（回測只驗證過台積電，其他個股僅供參考）"
    if pct > OI_BUILD_BIG and 0.8 < rel < 1.3:
        return {"label": "期貨部位穩定累積", "tone": "bull",
                "text": f"個股期貨未平倉 5 日增加 {pct:+.1f}%，現貨換手 {rel:.1f} 倍屬正常：部位在正常成交下累積，"
                        f"六年回測後 10 日平均超額 +2.1%。{note}"}
    if OI_BUILD_SMALL < pct <= OI_BUILD_BIG and rel >= 1.3:
        return {"label": "期貨小增＋現貨放量", "tone": "bear",
                "text": f"個股期貨未平倉 5 日只增加 {pct:+.1f}%，現貨卻放量 {rel:.1f} 倍：追價多於建倉，"
                        f"六年回測後 10 日平均超額 −1.7%。{note}"}
    return None


def structure_map(df: pd.DataFrame, chips: dict | None, rel_turn: float | None, opt_rows: list[dict] | None,
                  fut: dict | None, kind: str = "stock", validated: bool = False) -> dict:
    """支撐／壓力地圖＋決策矩陣。kind='index' 用較窄的距離門檻。"""
    if df is None or len(df) < 21:
        return {}
    near_tol, conf_tol, wide = (1.5, 1.0, 6.0) if kind == "index" else (3.0, 2.0, 10.0)
    close, prev_close = float(df["close"].iloc[-1]), float(df["close"].iloc[-2])
    low = float(df["low"].iloc[-1])
    levels = structure_levels(df, chips)
    up = close > prev_close
    sup_below = [x for x in levels if x["price"] <= close]
    res_above = [x for x in levels if x["price"] > close]
    sup_kind = [x for x in levels if "前高" not in x["name"] and "套牢" not in x["name"]]   # 跌破／收回只看支撐型價位
    broken = [x for x in sup_kind if close < x["price"] <= prev_close]
    reclaimed = [x for x in sup_kind if low < x["price"] <= close and prev_close >= x["price"]]
    sup = max(sup_below, key=lambda x: x["price"]) if sup_below else None
    res = min(res_above, key=lambda x: x["price"]) if res_above else None
    dist_sup = round((close / sup["price"] - 1) * 100, 2) if sup else None
    near = dist_sup is not None and dist_sup <= near_tol
    rel = rel_turn
    hot, calm = (rel or 0) >= 2, rel is not None and rel <= 1.5

    # 第二層：抵達驗證（換手）
    if broken:
        b = max(broken, key=lambda x: x["price"])
        test = {"state": "跌破支撐" + ("且換手暴增" if hot else ""), "tone": "bear",
                "text": f"收盤 {close:,.2f} 跌破{b['name']} {b['price']:,.2f}" +
                        (f"，換手率為 20 日均 {rel:.1f} 倍：停損或恐慌籌碼大幅轉手，不能立即視為支撐。" if hot else
                         "；換手未失控，觀察能否迅速站回。")}
    elif reclaimed:
        b = max(reclaimed, key=lambda x: x["price"])
        test = ({"state": "爆量後收回支撐", "tone": "neutral",
                 "text": f"盤中跌破{b['name']} {b['price']:,.2f} 後收回，換手為 20 日均 {rel:.1f} 倍：可能是洗盤或承接，需等後續不破今日低點 {low:,.2f}。"}
                if hot else
                {"state": "回測支撐守住", "tone": "bull",
                 "text": f"盤中回測{b['name']} {b['price']:,.2f} 後收回" + (f"，換手 {rel:.1f} 倍未失控" if rel else "") + "，支撐初步有效。"})
    elif near:
        if hot:
            test = {"state": "支撐附近換手失控", "tone": "bear",
                    "text": f"距{sup['name']} {sup['price']:,.2f} 僅 {dist_sup:.1f}%，換手卻達 20 日均 {rel:.1f} 倍；依規則需等至少一個交易日確認支撐未失守。"}
        elif rel is not None and rel <= 0.8:
            test = {"state": "接近支撐、量縮", "tone": "neutral",
                    "text": f"距{sup['name']} {sup['price']:,.2f} 僅 {dist_sup:.1f}%，換手僅 20 日均 {rel:.1f} 倍：賣壓可能衰竭，但也可能缺乏承接。"}
        else:
            test = {"state": "支撐附近換手正常", "tone": "neutral",
                    "text": f"距{sup['name']} {sup['price']:,.2f} 僅 {dist_sup:.1f}%，換手 {rel:.1f} 倍在 1.5 倍規則內。" if rel else
                            f"距{sup['name']} {sup['price']:,.2f} 僅 {dist_sup:.1f}%。"}
    else:
        test = {"state": "未在支撐附近", "tone": "neutral",
                "text": (f"距最近支撐{sup['name']} {sup['price']:,.2f} 還有 {dist_sup:.1f}%" if sup else "下方無近期結構支撐") +
                        (f"；距壓力{res['name']} {res['price']:,.2f} {(res['price'] / close - 1) * 100:.1f}%。" if res else "。")}
    test["rule_ok"] = None if rel is None else rel <= 1.5
    test["rule"] = "回測支撐時換手 ≤ 20 日均 1.5 倍；> 2 倍須等後續一個交易日確認"

    # 第一層：期權 OI 地圖與共振
    om = oi_map(opt_rows or [], close, wide) if opt_rows else {}
    conf = []
    if om and not om.get("illiquid"):
        for band, lv_list, role in ((om["put_band"], sup_below + broken, "支撐"), (om["call_band"], res_above, "壓力")):
            for b in band:
                if b["far"]:
                    continue
                hit = [x for x in lv_list if abs(x["price"] / b["strike"] - 1) * 100 <= conf_tol]
                if hit:
                    conf.append({"role": role, "strike": b["strike"], "levels": [x["name"] for x in hit],
                                 "text": f"{'Put' if role == '支撐' else 'Call'} OI {b['strike']:g} 與{'、'.join(x['name'] for x in hit)}重合（{role}共振）"})
    has_opt = bool(om) and not om.get("illiquid")
    put_near = [b for b in (om.get("put_band") or []) if not b["far"]] if has_opt else []
    call_near = [b for b in (om.get("call_band") or []) if not b["far"]] if has_opt else []

    # 第三層之前：決策矩陣
    fut_chg = None
    if fut and fut.get("label") not in (None, "未平倉量小", "資料不足"):
        fut_chg = fut.get("oi_chg_1d_pct")
    rows = []
    held = (near or reclaimed) and not broken and not hot
    if held and (not has_opt or any(c["role"] == "支撐" for c in conf)):
        rows.append({"cond": "支撐附近換手不失控、價格守住" + ("、Put OI 共振" if has_opt else "（無期權佐證）"),
                     "judge": "偏正面", "action": "等 K 棒收回與回測不破後再進場", "tone": "bull"})
    if broken and hot:
        put_up = any(b["trend"] in ("增加中", "新增") for b in put_near)
        rows.append({"cond": "跌破支撐且換手暴增" + ("、Put OI 持續增加" if put_up else ""),
                     "judge": "高風險", "action": "不接刀，等重新站回支撐", "tone": "bear"})
    if reclaimed and hot:
        rows.append({"cond": "盤中跌破後爆量收回", "judge": "可能破底翻", "action": f"右側確認（不破 {low:,.2f}）後小倉", "tone": "neutral"})
    if call_near and not broken:
        c0 = min(call_near, key=lambda b: b["dist_pct"])
        if c0["dist_pct"] <= near_tol:
            rows.append({"cond": f"上方 Call OI 密集在 {c0['strike']:g}（+{c0['dist_pct']:.1f}%）",
                         "judge": "上方空間有限", "action": "降低倉位或等突破壓力", "tone": "neutral"})
    ob = oi_build_signal(fut, rel, validated)
    if ob:
        rows.append({"cond": ob["label"] + f"（未平倉 5 日 {fut['oi_chg_5d_pct']:+.1f}%、換手 {rel:.1f} 倍）",
                     "judge": "偏多（回測驗證）" if ob["tone"] == "bull" else "警訊（回測驗證）",
                     "action": "可續抱或回測時加碼，仍依停損" if ob["tone"] == "bull" else "不追價，等量縮或期貨部位跟上",
                     "tone": ob["tone"]})
    if up and fut_chg is not None and fut_chg >= 1 and (rel or 0) >= 1.3:
        rows.append({"cond": "價漲、期貨 OI 增、量能放大", "judge": "趨勢較有延續性", "action": "可持有，仍依停損", "tone": "bull"})
    if up and fut_chg is not None and fut_chg <= -1 and hot:
        rows.append({"cond": "價漲、期貨 OI 減、換手異常放大", "judge": "可能軋空或獲利了結", "action": "不追高，等回測", "tone": "neutral"})
    if put_near and not any(c["role"] == "支撐" for c in conf):
        rows.append({"cond": "Put OI 支撐帶與現貨支撐不重合", "judge": "訊號分歧", "action": "以現貨結構優先，降低信心", "tone": "neutral"})
    if not rows:
        rows.append({"cond": "沒有符合的組合", "judge": "無明確訊號", "action": "以現貨結構與盤中確認為主", "tone": "neutral"})
    if om.get("days_to_expiry") is not None and om["days_to_expiry"] <= 2 and has_opt:
        rows.append({"cond": f"距 {om['next_expiry']} 結算僅 {om['days_to_expiry']} 天", "judge": "結算風險",
                     "action": "OI 履約價可能磁吸／釘住或快速移動，不當固定支撐", "tone": "neutral"})
    return {
        "close": close, "support": sup, "resistance": res, "dist_support_pct": dist_sup,
        "levels": sorted(levels, key=lambda x: -x["price"]), "turnover_rel": rel,
        "test": test, "oi_map": om, "confluence": conf, "matrix": rows,
        "note": ("以台指期主力合約代替加權指數。" if kind == "index" else "") +
                "換手與期權 OI 是背景風險與位置驗證，不是進場訊號；進場仍看 K 棒收回、回測不破、VWAP 與主動買盤。",
    }


# ---------------------------------------------------------------- MACD × RSI 組合場景（國金期貨四種場景）
def _rsi_parts(close: pd.Series, n: int) -> tuple[float, float]:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return float(up.iloc[-1]), float(dn.iloc[-1])


def rsi_target_price(close: pd.Series, n: int, target: float) -> float | None:
    """明天收盤價要到多少，RSI(n) 才會剛好等於 target（Wilder 平滑反推）。"""
    if len(close) < n + 2 or not 0 < target < 100:
        return None
    up, dn = _rsi_parts(close, n)
    a, prev = 1 / n, float(close.iloc[-1])
    rs = target / (100 - target)
    d_up = (rs * (1 - a) * dn - (1 - a) * up) / a            # 上漲 d 時的解
    if d_up > 0:
        return round(prev + d_up, 2)
    d_dn = ((1 - a) * up / rs - (1 - a) * dn) / a             # 下跌 |d| 時的解
    if d_dn > 0:
        return round(prev - d_dn, 2)
    return round(prev, 2)


def macd_cross_price(close: pd.Series) -> dict:
    """明天收盤價到多少時 DIF = DEA（MACD 交叉）、DIF = 0（零軸）。EMA 更新對明日收盤是線性的。"""
    if len(close) < 40:
        return {}
    a12, a26, a9 = 2 / 13, 2 / 27, 2 / 10
    e12, e26 = float(ema(close, 12).iloc[-1]), float(ema(close, 26).iloc[-1])
    dif_s = ema(close, 12) - ema(close, 26)
    dea = float(ema(dif_s, 9).iloc[-1])
    k = a12 - a26                                             # DIF' = k·c + b
    b = (1 - a12) * e12 - (1 - a26) * e26
    out = {}
    if k:
        out["cross"] = round((dea - b) / k, 2)                # DIF' = DEA' ⇔ DIF' = DEA
        out["zero"] = round(-b / k, 2)
    return out


STOP_PCT = 0.07   # 回測：5%–10% 停損都比不設停損好，7% 夏普最高


def macd_rsi_combo(df: pd.DataFrame, oi_chg_5d_pct: float | None = None) -> dict:
    """MACD 管大方向、RSI 管時機。RSI(6) 判斷超買超賣，RSI(12) 判斷 50 多空分水嶺。"""
    if df is None or len(df) < 60:
        return {}
    c, v = df["close"], df["volume"]
    dif = ema(c, 12) - ema(c, 26)
    dea = ema(dif, 9)
    hist = (dif - dea) * 2
    r6, r12 = rsi(c, 6), rsi(c, 12)
    above = dif > dea
    gc_bars = [i for i in range(1, 6) if not above.iloc[-i - 1] and above.iloc[-i]]       # 近 5 根內金叉
    dc_bars = [i for i in range(1, 6) if above.iloc[-i - 1] and not above.iloc[-i]]
    r_up = [i for i in range(1, 6) if r12.iloc[-i - 1] <= 50 < r12.iloc[-i]]
    r_dn = [i for i in range(1, 6) if r12.iloc[-i - 1] >= 50 > r12.iloc[-i]]
    div = _swing_divergence(c, dif)
    vol_shrink = float(v.iloc[-1]) < float(v.tail(20).mean())
    crosses20 = int((above.astype(int).diff().abs().tail(20) > 0).sum())
    d_, e_, h_, r6_, r12_ = float(dif.iloc[-1]), float(dea.iloc[-1]), float(hist.iloc[-1]), float(r6.iloc[-1]), float(r12.iloc[-1])
    signals = []
    # 場景一：順勢回調
    if d_ > 0 and e_ > 0 and r6_ < 30:
        signals.append({"scenario": "順勢入場", "tone": "bull", "label": "多頭趨勢中的回調買點",
                        "text": f"MACD 的 DIF、DEA 都在零軸上方，RSI(6) {r6_:.0f} 跌破 30：上漲趨勢中的超賣多半是回調而非反轉"
                                + (f"；期貨未平倉 5 日 {oi_chg_5d_pct:+.1f}%，資金回流。" if oi_chg_5d_pct and oi_chg_5d_pct > 0 else "。")})
    pull = [i for i in range(1, 11) if dif.iloc[-i] > 0 and dea.iloc[-i] > 0 and r6.iloc[-i] < 30]
    if gc_bars and gc_bars[0] == 1 and pull and d_ > 0:
        signals.append({"scenario": "順勢入場", "tone": "bull", "label": "回調後金叉確認",
                        "text": f"{pull[-1]} 根前在零軸上方出現 RSI(6) 超賣回調，今天 MACD 金叉：回調結束的確認訊號。"})
    # 場景二：背離反轉
    if div == "底背離" and r6_ < 30:
        signals.append({"scenario": "背離反轉", "tone": "bull", "label": "底背離＋超賣" + ("＋量縮" if vol_shrink else ""),
                        "text": f"股價創低但 DIF 沒有創低，RSI(6) {r6_:.0f}" + ("，成交量萎縮" if vol_shrink else "") + "：底部反轉機率增加的預警。"})
    if div == "頂背離" and r6_ > 80:
        signals.append({"scenario": "背離反轉", "tone": "bear", "label": "頂背離＋強超買",
                        "text": f"股價創高但 DIF 沒有創高，RSI(6) {r6_:.0f} 超過 80：頂部反轉機率增加的預警。"})
    # 場景三：金叉／死叉共振（5 根 K 棒內先後出現，且目前仍維持）
    if gc_bars and r_up and d_ > e_ and r12_ > 50:
        signals.append({"scenario": "共振", "tone": "bull", "label": "多頭共振",
                        "text": f"MACD 金叉（{gc_bars[0]} 根前）與 RSI(12) 上穿 50（{r_up[0]} 根前）在 5 根 K 棒內先後出現。"})
    if dc_bars and r_dn and d_ < e_ and r12_ < 50:
        signals.append({"scenario": "共振", "tone": "bear", "label": "空頭共振",
                        "text": f"MACD 死叉（{dc_bars[0]} 根前）與 RSI(12) 下穿 50（{r_dn[0]} 根前）在 5 根 K 棒內先後出現。"})
    # 場景四：趨勢強度
    h_prev = float(hist.iloc[-2])
    r12_3 = float(r12.iloc[-4])
    if 40 <= r12_ <= 60 and crosses20 >= 3:
        regime, rtone, rtext = "震盪", "neutral", f"RSI(12) {r12_:.0f} 在 40–60 徘徊，近 20 日 MACD 交叉 {crosses20} 次：趨勢訊號容易失效，減少交易。"
    elif r12_ > 50 and h_ > 0 and h_ >= h_prev:
        regime, rtone, rtext = "強勢多頭加速", "bull", f"RSI(12) {r12_:.0f} 在 50 以上，MACD 紅柱放大：上漲動能增強。"
    elif r12_ > 50 and (h_ < h_prev or r12_ < r12_3):
        regime, rtone, rtext = "動能減速", "neutral", f"RSI(12) {r12_:.0f} 仍在 50 以上但{'回落' if r12_ < r12_3 else '持平'}，MACD {'紅柱縮短' if h_ > 0 else '已翻綠柱'}：趨勢還在但後勁不足。"
    elif r12_ < 50 and h_ < 0 and h_ <= h_prev:
        regime, rtone, rtext = "空頭加速", "bear", f"RSI(12) {r12_:.0f} 在 50 以下，MACD 綠柱放大：下跌動能增強。"
    else:
        regime, rtone, rtext = "空頭減速", "neutral", f"RSI(12) {r12_:.0f} 在 50 以下，MACD 綠柱縮短：跌勢放緩，等待確認。"
    # 明日觸發價
    mc = macd_cross_price(c)
    trig = {"rsi6_30": rsi_target_price(c, 6, 30), "rsi6_70": rsi_target_price(c, 6, 70), "rsi6_80": rsi_target_price(c, 6, 80),
            "rsi12_50": rsi_target_price(c, 12, 50), "macd_cross": mc.get("cross"), "dif_zero": mc.get("zero")}
    # 回測驗證過的進出場計畫（2330，2020/10–2026/10）：多頭時掛 RSI(6)=30 的價格限價買，跌 7% 停損，MACD 死叉出場
    last = float(c.iloc[-1])
    plan = None
    if d_ > 0 and e_ > 0 and r6_ >= 30 and trig["rsi6_30"]:
        buy = trig["rsi6_30"]
        plan = {"state": "多頭等回調", "buy_limit": buy, "buy_gap_pct": round((buy / last - 1) * 100, 2), "stop": round(buy * (1 - STOP_PCT), 2),
                "exit_cross": trig["macd_cross"] if d_ > e_ else None,
                "text": f"DIF、DEA 都在零軸上方：可掛 {buy:,.2f}（RSI(6)=30，距收盤 {(buy / last - 1) * 100:+.1f}%）限價買，"
                        f"停損 {buy * (1 - STOP_PCT):,.2f}（−7%），MACD 死叉出場。"}
    elif d_ > 0 and e_ > 0:
        plan = {"state": "多頭回調中", "buy_limit": last, "stop": round(last * (1 - STOP_PCT), 2),
                "exit_cross": trig["macd_cross"] if d_ > e_ else None,
                "text": f"RSI(6) 已在 30 以下，回調買點成立；以收盤 {last:,.2f} 計，停損 {last * (1 - STOP_PCT):,.2f}（−7%），MACD 死叉出場。"}
    else:
        plan = {"state": "不在多頭", "text": "DIF 或 DEA 在零軸下方，順勢回調策略不進場；"
                + (f"DIF 要回到零軸以上，明日收盤約需 ≥ {trig['dif_zero']:,.2f}。" if trig.get("dif_zero") and trig["dif_zero"] > last else "等 MACD 回到零軸上方。")}
    return {
        "date": df.index[-1].strftime("%Y-%m-%d"), "close": float(c.iloc[-1]), "plan": plan,
        "dif": round(d_, 2), "dea": round(e_, 2), "hist": round(h_, 2), "rsi6": round(r6_, 1), "rsi12": round(r12_, 1),
        "macd_state": ("零軸上金叉" if d_ > e_ and d_ > 0 else "零軸下金叉" if d_ > e_ else "零軸上死叉" if d_ > 0 else "零軸下死叉"),
        "divergence": div, "crosses_20d": crosses20, "volume_shrink": vol_shrink,
        "regime": regime, "regime_tone": rtone, "regime_text": rtext, "signals": signals, "triggers": trig,
    }


# ---------------------------------------------------------------- 長波段（持有半年以上）
LS_MIN_HOLD = 126   # 約半年（交易日）
LS_START = "2021-10-08"   # 與回測同一起點重播，路徑才會一致


def _asof_before(series: pd.Series, idx: pd.DatetimeIndex) -> pd.Series:
    """對每個台股日期取「嚴格早於該日」的最近一筆（ADR 用前一個美股收盤）。"""
    s = series.dropna().sort_index()
    s.index = pd.to_datetime(s.index).tz_localize(None) if getattr(s.index, "tz", None) else pd.to_datetime(s.index)
    left = pd.DataFrame({"d": pd.DatetimeIndex(idx).astype("datetime64[ns]")}).sort_values("d")
    right = pd.DataFrame({"d": pd.DatetimeIndex(s.index).astype("datetime64[ns]"), "v": s.values.astype(float)}).sort_values("d")
    m = pd.merge_asof(left, right, on="d", allow_exact_matches=False)
    return pd.Series(m["v"].values, index=idx)


def long_swing(px: pd.DataFrame, adr: pd.Series | None = None, fx: pd.Series | None = None, adr_ratio: int = 5,
               cdf_oi: pd.Series | None = None, tx_fnet: pd.Series | None = None, validated: bool = False) -> dict:
    """五個多頭訊號任一出現且收盤站上 200 日線才進場，至少持有半年，之後週線 MACD 死叉出場。
    以手上的歷史資料重播一次規則，推算目前是持有中還是空手。"""
    if px is None or len(px) < 220:
        return {}
    c, v = px["close"], px["volume"]
    idx = px.index
    rel = v / v.rolling(20).mean()
    norm, hot = (rel > 0.8) & (rel < 1.3), rel >= 1.3
    dif = ema(c, 12) - ema(c, 26)
    dea = ema(dif, 9)
    r6 = rsi(c, 6)
    sig = pd.DataFrame(index=idx)
    sig["MACD×RSI 順勢回調＋換手正常"] = (dif > 0) & (dea > 0) & (r6 < 30) & norm
    wk = c.resample("W-FRI").last().dropna()
    wdif = ema(wk, 12) - ema(wk, 26)
    wdea = ema(wdif, 9)
    wr6 = rsi(wk, 6)
    last_day = pd.Series(idx, index=idx).groupby(idx.to_period("W-FRI")).last()
    wmap = pd.Series(False, index=idx)
    wdc = pd.Series(np.nan, index=idx, dtype=object)
    for wd in wk.index:
        p = wd.to_period("W-FRI")
        if p in last_day.index:
            d = last_day[p]
            wmap[d] = bool(wdif[wd] > 0 and wdea[wd] > 0 and wr6[wd] < 40)
            wdc[d] = bool(wdif[wd] < wdea[wd])
    sig["週線 MACD×RSI 回調"] = wmap
    wdc = wdc.ffill().fillna(False).astype(bool)
    wmap = wmap.astype(bool)
    if adr is not None and fx is not None and len(adr) > 130:
        a, f = _asof_before(adr, idx), _asof_before(fx, idx)
        prem = (a * f / (adr_ratio * c) - 1) * 100
        sig["ADR 溢價偏高＋放量"] = ((prem - prem.rolling(120).mean()) > 3) & hot
    if cdf_oi is not None and len(cdf_oi) > 6:
        oi = cdf_oi.copy(); oi.index = pd.to_datetime(oi.index); oi = oi.reindex(idx)
        sig["個股期貨未平倉 5 日大增＋換手正常"] = ((oi / oi.shift(5) - 1) * 100 > 5.1) & (oi >= 1000) & norm
    if tx_fnet is not None and len(tx_fnet) > 6:
        fn = tx_fnet.copy(); fn.index = pd.to_datetime(fn.index); fn = fn.reindex(idx)
        sig["外資台指期 5 日大增＋換手正常"] = (fn.diff(5) > 4548) & norm
    sig = sig.fillna(False).astype(bool)
    ma200 = c.rolling(200).mean()
    any_bull = sig.any(axis=1)
    entry_ok = any_bull & (c > ma200)
    # 重播
    first = ma200.first_valid_index()
    start = max(idx.get_loc(first), int(idx.searchsorted(pd.Timestamp(LS_START))))
    pos, trades = None, []
    for i in range(start, len(idx)):
        if pos is None:
            if entry_ok.iloc[i]:
                pos = i
        elif i - pos >= LS_MIN_HOLD and wdc.iloc[i]:
            trades.append({"entry_date": idx[pos].strftime("%Y-%m-%d"), "entry_price": float(c.iloc[pos]),
                           "exit_date": idx[i].strftime("%Y-%m-%d"), "exit_price": float(c.iloc[i]),
                           "ret_pct": round(float(c.iloc[i] / c.iloc[pos] - 1) * 100, 1)})
            pos = None
    last = float(c.iloc[-1])
    wk_done = wk if idx[-1].weekday() == 4 else wk.iloc[:-1]      # 週五收盤才算一週完成；否則門檻價套用在本週收盤
    wcross = macd_cross_price(wk_done).get("cross") if len(wk_done) > 40 else None
    active = [k for k in sig.columns if bool(sig[k].iloc[-1])]
    recent = {k: sig.index[sig[k]][-1].strftime("%Y-%m-%d") for k in sig.columns if sig[k].any()}
    out = {"date": idx[-1].strftime("%Y-%m-%d"), "close": last, "ma200": round(float(ma200.iloc[-1]), 2),
           "above_ma200": bool(last > ma200.iloc[-1]), "weekly_macd": "死叉" if bool(wdc.iloc[-1]) else "金叉",
           "weekly_cross_price": wcross, "ma200_gap_pct": round(float(last / ma200.iloc[-1] - 1) * 100, 1), "signals_today": active, "signals_last_seen": recent,
           "signals_checked": list(sig.columns), "history_from": idx[start].strftime("%Y-%m-%d"),
           "past_trades": trades[-8:], "validated": validated}
    if pos is not None:
        held = len(idx) - 1 - pos
        earliest = idx[-1] + pd.tseries.offsets.BDay(max(0, LS_MIN_HOLD - held))   # 約略（未扣國定假日）
        out.update({"state": "持有中", "entry_date": idx[pos].strftime("%Y-%m-%d"), "entry_price": float(c.iloc[pos]),
                    "held_days": int(held), "pnl_pct": round(float(last / float(c.iloc[pos]) - 1) * 100, 1),
                    "min_hold_until": earliest.strftime("%Y-%m-%d")})
        if held < LS_MIN_HOLD:
            out["text"] = (f"{idx[pos]:%Y-%m-%d} 以 {c.iloc[pos]:,.2f} 進場，已持有 {held} 天（{out['pnl_pct']:+.1f}%）。"
                           f"規則要求至少抱到約 {earliest:%Y-%m-%d}，之前不因週線死叉出場。")
        else:
            out["text"] = (f"{idx[pos]:%Y-%m-%d} 以 {c.iloc[pos]:,.2f} 進場，已持有 {held} 天（{out['pnl_pct']:+.1f}%），已過半年。"
                           + (f"週線收盤低於 {wcross:,.2f} 會出現週線 MACD 死叉，即出場。" if wcross else "週線 MACD 死叉即出場。"))
    else:
        out["state"] = "可進場" if bool(entry_ok.iloc[-1]) else "空手觀望"
        if out["state"] == "可進場":
            out["text"] = f"今天出現「{'、'.join(active)}」，且收盤 {last:,.2f} 在 200 日線 {ma200.iloc[-1]:,.2f} 之上：符合長波段進場條件，進場後至少持有半年。"
        elif not out["above_ma200"]:
            out["text"] = f"收盤 {last:,.2f} 在 200 日線 {ma200.iloc[-1]:,.2f} 之下，長波段不進場；站回 200 日線且出現任一多頭訊號再進。"
        else:
            out["text"] = f"收盤在 200 日線之上，但今天沒有多頭訊號；等任一訊號出現再進場。"
    if not validated:
        out["text"] += "（回測只驗證過台積電，其他個股僅供參考）"
    return out


# ================================================================ 日內動能（15 分 K）
# 由 Yahoo 5 分 K 合成 15 分 K：09:00、09:15 … 13:15 共 18 根；最後一根併入日線收盤（13:30 集合競價）。
# 指標跨日連續計算（看盤軟體慣例）；VWAP 與開盤區間（第一根 15 分 K）每天重新起算。
# 動能分數 = 五個面向各 ±1：VWAP 位置、MA20 位置與斜率、MACD 柱、RSI(14)、開盤區間突破。
# 這是觀測指標，尚未回測。
M15_KEEP_DAYS = 10


def _bars15(bars: pd.DataFrame, daily: pd.DataFrame | None) -> pd.DataFrame:
    bars = bars[bars["close"] > 0]
    out = []
    for d in sorted(set(bars.index.date)):
        day = bars[bars.index.date == d]
        t = day.index.strftime("%H:%M")
        day = day[(t >= "09:00") & (t < "13:30")]
        if len(day) < 12:
            continue
        g = day.resample("15min", origin="start_day").agg(
            {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna(subset=["close"])
        ts = pd.Timestamp(d)
        if daily is not None and ts in daily.index and len(g):
            dc = float(daily.loc[ts, "close"])
            i = g.index[-1]
            g.loc[i, "close"] = dc
            g.loc[i, "high"] = max(float(g.loc[i, "high"]), dc)
            g.loc[i, "low"] = min(float(g.loc[i, "low"]), dc)
        out.append(g)
    return pd.concat(out) if out else pd.DataFrame()


def _rsi_series(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(100.0)


def _year_line(daily: pd.DataFrame | None, day, close_now: float) -> dict | None:
    """年線 ＝ 日線 240 日收盤均線（只當參考，不計入動能分數）。用到當天為止的日收盤。"""
    if daily is None or daily.empty or "close" not in daily:
        return None
    c = daily["close"].astype(float)
    c = c[c.index <= pd.Timestamp(day)].dropna()
    if len(c) < 240:
        return None
    ma = float(c.iloc[-240:].mean())
    ma_prev20 = float(c.iloc[-260:-20].mean()) if len(c) >= 260 else None
    deduct = float(c.iloc[-240])                 # 明天會被移出 240 日的那一天收盤
    px_ = float(close_now)
    return {"ma240": round(ma, 2), "gap_pct": round((px_ / ma - 1) * 100, 2),
            "slope": None if ma_prev20 is None else ("上揚" if ma >= ma_prev20 else "下彎"),
            "chg_20d_pct": None if ma_prev20 is None else round((ma / ma_prev20 - 1) * 100, 2),
            "deduct": round(deduct, 2), "deduct_date": c.index[-240].strftime("%Y-%m-%d"),
            "next_ma_if_flat": round(ma + (px_ - deduct) / 240, 2)}


def momentum15(bars5: pd.DataFrame, daily: pd.DataFrame | None = None) -> dict:
    if bars5 is None or bars5.empty:
        return {}
    b = _bars15(bars5, daily)
    if len(b) < 40:
        return {}
    c = b["close"]
    ma20 = c.rolling(20).mean()
    ma5, ma30 = c.rolling(5).mean(), c.rolling(30).mean()
    e12, e26 = c.ewm(span=12, adjust=False).mean(), c.ewm(span=26, adjust=False).mean()
    dif = e12 - e26
    dea = dif.ewm(span=9, adjust=False).mean()
    hist = dif - dea
    rsi = _rsi_series(c, 14)
    dates = pd.Series(b.index.date, index=b.index)
    typ = (b["high"] + b["low"] + b["close"]) / 3
    pv = (typ * b["volume"]).groupby(dates).cumsum()
    vv = b["volume"].groupby(dates).cumsum()
    vwap = (pv / vv.replace(0, np.nan)).fillna(typ)
    first = b.groupby(dates).head(1)
    or_hi = dates.map(dict(zip(first.index.date, first["high"])))
    or_lo = dates.map(dict(zip(first.index.date, first["low"])))
    slot = pd.Series(b.index.strftime("%H:%M"), index=b.index)
    # 同時段相對量：與前 10 個交易日同一時段平均相比
    rvol = pd.Series(np.nan, index=b.index)
    for s, grp in b.groupby(slot):
        avg = grp["volume"].shift(1).rolling(10, min_periods=3).mean()
        rvol.loc[grp.index] = grp["volume"] / avg.replace(0, np.nan)

    def comp(i):
        px, vw = float(c.iloc[i]), float(vwap.iloc[i])
        m, mp = ma20.iloc[i], ma20.iloc[i - 3] if i >= 3 else np.nan
        h, hp = float(hist.iloc[i]), float(hist.iloc[i - 1]) if i >= 1 else 0.0
        r = float(rsi.iloc[i])
        sc = {
            "vwap": 0 if abs(px / vw - 1) < 0.001 else (1 if px > vw else -1),
            "ma20": 0 if pd.isna(m) or pd.isna(mp) else (1 if px > m and m >= mp else -1 if px < m and m <= mp else 0),
            "macd": 1 if h > 0 and h >= hp else -1 if h < 0 and h <= hp else 0,
            "rsi": 1 if r >= 60 else -1 if r <= 40 else 0,
            "orb": 0 if b.index[i] == first.index[first.index.date == b.index[i].date()][0]
            else (1 if px > or_hi.iloc[i] else -1 if px < or_lo.iloc[i] else 0),
        }
        return sc, sum(sc.values())

    def state(s):
        return ("強勢多頭", "bull") if s >= 3 else ("偏多", "bull") if s >= 1 else \
               ("強勢空頭", "bear") if s <= -3 else ("偏空", "bear") if s <= -1 else ("盤整", "neutral")

    keep_days = sorted(set(dates))[-M15_KEEP_DAYS:]
    start = int(np.argmax(dates.isin(keep_days).values))
    scores = [comp(i)[1] for i in range(start, len(b))]
    n = len(b) - 1
    sc, total = comp(n)
    label, tone = state(total)
    r = lambda x, k=2: None if x is None or pd.isna(x) else round(float(x), k)  # noqa: E731

    # 最新一個交易日的轉折事件
    last_day = dates.iloc[-1]
    idx = [i for i in range(len(b)) if dates.iloc[i] == last_day]
    events = []
    vw_side = 0
    for i in idx[1:]:
        tm = b.index[i].strftime("%H:%M")
        if dif.iloc[i - 1] <= dea.iloc[i - 1] and dif.iloc[i] > dea.iloc[i]:
            events.append({"time": tm, "tone": "bull", "text": "MACD 黃金交叉"})
        if dif.iloc[i - 1] >= dea.iloc[i - 1] and dif.iloc[i] < dea.iloc[i]:
            events.append({"time": tm, "tone": "bear", "text": "MACD 死亡交叉"})
        # VWAP 以 ±0.1% 為緩衝帶，價格貼著 VWAP 來回時不重複報
        side = 1 if c.iloc[i] > vwap.iloc[i] * 1.001 else -1 if c.iloc[i] < vwap.iloc[i] * 0.999 else 0
        if side and side != vw_side:
            if vw_side:
                events.append({"time": tm, "tone": "bull" if side > 0 else "bear",
                               "text": f"{'站回' if side > 0 else '跌破'} VWAP {vwap.iloc[i]:,.1f}"})
            vw_side = side
        if c.iloc[i - 1] <= or_hi.iloc[i] < c.iloc[i]:
            events.append({"time": tm, "tone": "bull", "text": f"突破開盤區間高點 {or_hi.iloc[i]:,.1f}"})
        if c.iloc[i - 1] >= or_lo.iloc[i] > c.iloc[i]:
            events.append({"time": tm, "tone": "bear", "text": f"跌破開盤區間低點 {or_lo.iloc[i]:,.1f}"})
        if rsi.iloc[i] >= 80 > rsi.iloc[i - 1]:
            events.append({"time": tm, "tone": "neutral", "text": "RSI 進入 80 以上超買區"})
        if rsi.iloc[i] <= 20 < rsi.iloc[i - 1]:
            events.append({"time": tm, "tone": "neutral", "text": "RSI 進入 20 以下超賣區"})

    names = {"vwap": "VWAP", "ma20": "MA20", "macd": "MACD 柱", "rsi": "RSI(14)", "orb": "開盤區間"}
    px = float(c.iloc[n])
    detail = {
        "vwap": f"收 {px:,.1f} {'高於' if px >= vwap.iloc[n] else '低於'} VWAP {vwap.iloc[n]:,.1f}（{(px / vwap.iloc[n] - 1) * 100:+.2f}%）",
        "ma20": f"MA20 {ma20.iloc[n]:,.1f}，{'上彎' if ma20.iloc[n] >= ma20.iloc[n - 3] else '下彎'}" if not pd.isna(ma20.iloc[n]) else "資料不足",
        "macd": f"柱狀 {hist.iloc[n]:+.2f}，{'擴大' if abs(hist.iloc[n]) >= abs(hist.iloc[n - 1]) else '收斂'}",
        "rsi": f"{rsi.iloc[n]:.0f}" + ("，超買" if rsi.iloc[n] >= 80 else "，超賣" if rsi.iloc[n] <= 20 else ""),
        "orb": f"開盤區間 {or_lo.iloc[n]:,.1f}–{or_hi.iloc[n]:,.1f}",
    }
    rv_last = rvol.iloc[n]

    days = []
    for d in keep_days:
        ii = [i for i in range(len(b)) if dates.iloc[i] == d]
        seg = b.iloc[ii]
        s_end = comp(ii[-1])[1]
        days.append({
            "date": d.isoformat(), "open": r(seg["open"].iloc[0]), "close": r(seg["close"].iloc[-1]),
            "high": r(seg["high"].max()), "low": r(seg["low"].min()),
            "or_high": r(or_hi.iloc[ii[0]]), "or_low": r(or_lo.iloc[ii[0]]),
            "vwap": r(vwap.iloc[ii[-1]]), "close_vs_vwap_pct": r((seg["close"].iloc[-1] / vwap.iloc[ii[-1]] - 1) * 100),
            "end_score": s_end, "end_state": state(s_end)[0],
            "bull_bars": sum(1 for i in ii if comp(i)[1] >= 1), "bear_bars": sum(1 for i in ii if comp(i)[1] <= -1),
        })

    series = []
    for k, i in enumerate(range(start, len(b))):
        ts = b.index[i]
        series.append({"t": int(ts.timestamp()), "o": r(b["open"].iloc[i]), "h": r(b["high"].iloc[i]), "l": r(b["low"].iloc[i]),
                       "c": r(c.iloc[i]), "v": int(round(b["volume"].iloc[i] / LOT)), "vw": r(vwap.iloc[i]), "ma": r(ma20.iloc[i]), "ma5": r(ma5.iloc[i]), "ma30": r(ma30.iloc[i]),
                       "dif": r(dif.iloc[i], 3), "dea": r(dea.iloc[i], 3), "hist": r(hist.iloc[i], 3), "rsi": r(rsi.iloc[i], 1),
                       "s": scores[k]})
    return {
        "date": last_day.isoformat(),
        "time": b.index[n].strftime("%H:%M"),
        "source": "Yahoo Finance 5 分 K 合成 15 分 K（最後一根含 13:30 收盤集合競價）",
        "close": r(px), "score": total, "state": label, "tone": tone,
        "components": [{"key": k, "name": names[k], "score": v, "detail": detail[k]} for k, v in sc.items()],
        "year_line": _year_line(daily, last_day, px),
        "rvol": r(rv_last), "rvol_note": None if pd.isna(rv_last) else
            ("放量" if rv_last >= 1.5 else "量縮" if rv_last <= 0.6 else "量能正常") + f"（同時段 10 日均量的 {rv_last:.1f} 倍）",
        "events": events, "days": days[::-1], "bars": series,
        "edges": edge_bars(b, vwap),
    }


# ---------------------------------------------------------------- 開盤／收盤 15 分 K 價量解讀
# 開盤 K：09:00–09:15；收盤 K：13:15–13:30（含收盤集合競價的價格，但 Yahoo 量不含集合競價量）。
# 相對量：與前 10 個交易日同一根 K 的量相比（Yahoo 量只有官方約六成，只能跟自己比）。
EDGE_RVOL_HI, EDGE_RVOL_LO = 1.5, 0.7


def _vol_word(rv):
    if rv is None:
        return "量能資料不足"
    return f"爆量（{rv:.1f} 倍）" if rv >= EDGE_RVOL_HI else f"量縮（{rv:.1f} 倍）" if rv <= EDGE_RVOL_LO else f"量能正常（{rv:.1f} 倍）"


def edge_bars(b: pd.DataFrame, vwap: pd.Series) -> dict:
    dates = pd.Series(b.index.date, index=b.index)
    sess = []
    for d in sorted(set(dates)):
        seg = b[dates == d]
        if len(seg) < 12:
            continue
        sess.append((d, seg, float(vwap[dates == d].iloc[-1])))
    if len(sess) < 2:
        return {}
    rows = []
    for k, (d, seg, vw) in enumerate(sess):
        f, l = seg.iloc[0], seg.iloc[-1]
        prev_close = float(sess[k - 1][1]["close"].iloc[-1]) if k else None
        hi, lo, close = float(seg["high"].max()), float(seg["low"].min()), float(l.close)
        fv_hist = [float(s[1]["volume"].iloc[0]) for s in sess[max(0, k - 10):k]]
        lv_hist = [float(s[1]["volume"].iloc[-1]) for s in sess[max(0, k - 10):k]]
        rv = lambda v, h: round(v / (sum(h) / len(h)), 2) if len(h) >= 3 and sum(h) else None  # noqa: E731
        pos = lambda x, a, z: round((x - a) / (z - a), 2) if z > a else 0.5  # noqa: E731
        rows.append({
            "date": d, "prev_close": prev_close, "close": close, "day_high": hi, "day_low": lo, "vwap": vw,
            "day_vol": float(seg["volume"].sum()),
            "o": {"open": float(f.open), "high": float(f.high), "low": float(f.low), "close": float(f.close), "vol": float(f.volume),
                  "gap_pct": round((float(f.open) / prev_close - 1) * 100, 2) if prev_close else None,
                  "chg_pct": round((float(f.close) / float(f.open) - 1) * 100, 2),
                  "close_pos": pos(float(f.close), float(f.low), float(f.high)),
                  "rvol": rv(float(f.volume), fv_hist)},
            "c": {"open": float(l.open), "high": float(l.high), "low": float(l.low), "close": close, "vol": float(l.volume),
                  "chg_pct": round((close / float(l.open) - 1) * 100, 2),
                  "close_pos": pos(close, float(l.low), float(l.high)),
                  "day_pos": pos(close, lo, hi),
                  "vs_vwap_pct": round((close / vw - 1) * 100, 2) if vw else None,
                  "rvol": rv(float(l.volume), lv_hist)},
        })

    def move(op, cl):
        """K 棒漲跌是否有意義：至少 2 個升降單位且 ≥ 0.25%，避免一檔跳動就判多空。"""
        need = max(2 * _tick(op), op * 0.0025)
        return 1 if cl - op >= need - 1e-9 else -1 if op - cl >= need - 1e-9 else 0

    def read_open(x):
        o, g, ch = x["o"], x["o"]["gap_pct"], x["o"]["chg_pct"]
        g = g or 0.0
        mv = move(o["open"], o["close"])
        if g >= 0.3:
            lab, tone, why = ("開高走高", "bull", "跳空後仍有買盤追價") if mv > 0 else \
                             ("開高走低", "bear", "開高被賣，開盤追價的買盤被套") if mv < 0 else ("開高後持平", "neutral", "跳空後多空拉鋸")
        elif g <= -0.3:
            lab, tone, why = ("開低走高", "bull", "開低有買盤承接") if mv > 0 else \
                             ("開低走低", "bear", "開低續殺，賣壓未止") if mv < 0 else ("開低後持平", "neutral", "開低後無明顯承接也無續殺")
        else:
            lab, tone, why = ("平開走高", "bull", "開盤買方主動") if mv > 0 else \
                             ("平開走低", "bear", "開盤賣方主動") if mv < 0 else ("平開觀望", "neutral", "開盤無表態")
        reads = [f"{'跳空開高' if g >= 0.3 else '跳空開低' if g <= -0.3 else '平盤附近開出'} {g:+.2f}%，第一根 15 分 K {ch:+.2f}%（{o['open']:,.1f} → {o['close']:,.1f}）",
                 f"收在這根 K 的{'高檔' if o['close_pos'] >= 0.7 else '低檔' if o['close_pos'] <= 0.3 else '中段'}（{o['close_pos'] * 100:.0f}%），{why}",
                 f"開盤 K 成交 {_vol_word(o['rvol'])}；占全日盤中量 {o['vol'] / x['day_vol'] * 100:.0f}%"]
        if o["rvol"] is not None and o["rvol"] <= EDGE_RVOL_LO and tone != "neutral":
            reads.append("量縮，開盤方向的可信度低")
        elif o["rvol"] is not None and o["rvol"] >= EDGE_RVOL_HI and tone != "neutral":
            reads.append(f"放量確認：{'買方' if tone == 'bull' else '賣方'}在開盤積極表態")
        # 全天是否延續
        if x["close"] > o["high"]:
            follow, ft = f"收盤 {x['close']:,.1f} 站在開盤 K 高點 {o['high']:,.1f} 之上，開盤後買方延續", "bull"
        elif x["close"] < o["low"]:
            follow, ft = f"收盤 {x['close']:,.1f} 跌破開盤 K 低點 {o['low']:,.1f}，開盤後賣方延續", "bear"
        else:
            follow, ft = f"收盤 {x['close']:,.1f} 仍在開盤 K 區間 {o['low']:,.1f}–{o['high']:,.1f} 內，全天沒有脫離開盤區間（盤整）", "neutral"
        reads.append(follow)
        if x["prev_close"] and g <= -0.3 and x["day_high"] >= x["prev_close"]:
            reads.append("盤中回補跳空缺口")
        elif x["prev_close"] and g >= 0.3 and x["day_low"] <= x["prev_close"]:
            reads.append("盤中回補跳空缺口（開高的漲幅全吐）")
        elif x["prev_close"] and abs(g) >= 0.3:
            reads.append(f"缺口未回補（前一日收盤 {x['prev_close']:,.1f}）")
        return {"label": lab, "tone": tone, "follow_tone": ft, "reads": reads}

    def read_close(x):
        c, ch, rv = x["c"], x["c"]["chg_pct"], x["c"]["rvol"]
        heavy = rv is not None and rv >= 1.2
        mv = move(c["open"], c["close"])
        if mv > 0:
            lab, tone, why = ("尾盤放量拉抬", "bull", "有人願意加碼留倉過夜") if heavy else ("尾盤小幅拉抬", "bull", "尾盤偏多但量不大")
        elif mv < 0:
            lab, tone, why = ("尾盤放量調節", "bear", "有人不願抱股過夜") if heavy else ("尾盤走弱", "bear", "尾盤偏空但量不大")
        else:
            lab, tone, why = ("量大價平，多空換手", "neutral", "尾盤成交大但價格沒動") if rv is not None and rv >= EDGE_RVOL_HI \
                else ("尾盤持平", "neutral", "尾盤漲跌不到 2 檔，沒有表態")
        reads = [f"最後一根 15 分 K {ch:+.2f}%（{c['open']:,.1f} → {c['close']:,.1f}，含收盤集合競價），{why}",
                 f"收盤 K 成交 {_vol_word(rv)}（不含集合競價量）",
                 f"收在全日區間的{'高檔' if c['day_pos'] >= 0.8 else '低檔' if c['day_pos'] <= 0.2 else '中段'}（{c['day_pos'] * 100:.0f}%，{x['day_low']:,.1f}–{x['day_high']:,.1f}）",
                 f"收盤{'高於' if (c['vs_vwap_pct'] or 0) >= 0 else '低於'}當日 VWAP {x['vwap']:,.1f}（{c['vs_vwap_pct']:+.2f}%）："
                 + ("當天進場者平均是賺的" if (c['vs_vwap_pct'] or 0) >= 0.1 else "當天進場者平均是賠的" if (c['vs_vwap_pct'] or 0) <= -0.1 else "與當天平均成本打平")]
        if c["day_pos"] >= 0.8 and tone == "bull":
            reads.append("收在高點附近且尾盤有買盤：隔日開盤通常較有支撐")
        elif c["day_pos"] <= 0.2 and tone == "bear":
            reads.append("收在低點附近且尾盤有賣壓：隔日開盤通常承壓")
        return {"label": lab, "tone": tone, "reads": reads}

    def combo(ro, rc):
        a, z = ro["tone"], rc["tone"]
        if a == "bull" and z == "bull":
            return "開收同向偏多：開盤買方表態、尾盤再加碼，買盤一路主導", "bull"
        if a == "bear" and z == "bear":
            return "開收同向偏空：開盤賣壓、尾盤續調節，賣方一路主導", "bear"
        if a == "bull" and z == "bear":
            return "開盤承接、尾盤轉弱：開盤的買盤沒有撐到收盤", "bear"
        if a == "bear" and z == "bull":
            return "開盤被賣、尾盤拉回：低檔有買盤，賣壓可能告一段落", "bull"
        if a == "bull":
            return "開盤偏多、尾盤無表態：等下一個交易日確認", "neutral"
        if a == "bear":
            return "開盤偏空、尾盤無表態：等下一個交易日確認", "neutral"
        if z != "neutral":
            return ("開盤無表態、尾盤偏多" if z == "bull" else "開盤無表態、尾盤偏空"), z
        return "開收都沒有表態：盤整", "neutral"

    reads = [(read_open(x), read_close(x)) for x in rows]
    # 歷史對照：近 60 日內，收盤 K 偏多／偏空後的隔日開盤跳空，與開盤 K 偏多／偏空後當天收盤相對開盤 K 收盤
    def avg(xs):
        return {"n": len(xs), "avg_pct": round(sum(xs) / len(xs), 2) if xs else None,
                "up_pct": round(sum(1 for v in xs if v > 0) / len(xs) * 100) if xs else None}
    nxt = {"bull": [], "bear": [], "neutral": []}
    rest = {"bull": [], "bear": [], "neutral": []}
    for k, (x, (ro, rc)) in enumerate(zip(rows, reads)):
        if k + 1 < len(rows) and rows[k + 1]["o"]["gap_pct"] is not None:
            nxt[rc["tone"]].append(rows[k + 1]["o"]["gap_pct"])
        if k:   # 第一天沒有前一日收盤，開盤判讀不完整
            rest[ro["tone"]].append((x["close"] / x["o"]["close"] - 1) * 100)
    x, (ro, rc) = rows[-1], reads[-1]
    cl, ct = combo(ro, rc)
    r2 = lambda v: None if v is None else round(v, 2)  # noqa: E731
    return {
        "date": x["date"].isoformat(),
        "open": {**{k: r2(v) if isinstance(v, float) else v for k, v in x["o"].items()}, "vol": int(round(x["o"]["vol"] / LOT)), **ro},
        "close": {**{k: r2(v) if isinstance(v, float) else v for k, v in x["c"].items()}, "vol": int(round(x["c"]["vol"] / LOT)), **rc},
        "combo": cl, "combo_tone": ct,
        "stats": {"days": len(rows),
                  "next_gap_after_close": {k: avg(v) for k, v in nxt.items()},
                  "rest_of_day_after_open": {k: avg(v) for k, v in rest.items()}},
        "history": [{"date": y["date"].isoformat(), "gap": y["o"]["gap_pct"], "o_chg": y["o"]["chg_pct"], "o_rvol": y["o"]["rvol"],
                     "o_label": a["label"], "o_tone": a["tone"], "c_chg": y["c"]["chg_pct"], "c_rvol": y["c"]["rvol"],
                     "c_label": z["label"], "c_tone": z["tone"],
                     "next_gap": rows[k + 1]["o"]["gap_pct"] if k + 1 < len(rows) else None}
                    for k, (y, (a, z)) in list(enumerate(zip(rows, reads)))[-M15_KEEP_DAYS:]][::-1],
    }


# ================================================================ 盤前外資賣壓預警（2330）
# 用開盤前已知的資訊，預估今天台積電外資買賣超（z ＝ 外資億元 ÷ 過去 60 日外資買賣超標準差，不減均值）：
#   有台指期夜盤時（主模型）：
#     z = −0.112 + 0.135×TSM% − 0.184×美元指數% + 0.270×z_昨日 + 0.335×台指期夜盤%
#   夜盤資料還沒出來時（備援）：
#     z = −0.102 + 0.227×TSM% − 0.297×美元指數% + 0.227×z_昨日
# TSM% ＝ 收盤漲跌＋盤後（16:00 後）漲跌：盤後消息（例如 10/29 Intel 財測、AI 財報）常在收盤後才出現，
#   盤後部分沿用 TSM 的係數（53 日樣本：相關 0.61 → 0.64，樣本小，不另外估係數）。
# 夜盤％ ＝ 夜盤（前一日 15:00 – 當日 05:00）主力合約收盤 ÷ 前一日日盤同合約收盤 − 1。
# 回測 2021/12–2026/10 共 1,171 日（證交所 T86）：主模型預估 z ≤ −1.0 的日子 46% 是外資大賣日（基準 10%）；
#   樣本外（最後一年，用前四年係數）42.5%（基準 16%），與實際的相關 0.58（備援模型 0.50）。
FSW_COEF = (-0.102, 0.227, -0.297, 0.227)              # 備援：常數、TSM、美元指數、昨日外資
FSW_COEF_N = (-0.112, 0.135, -0.184, 0.270, 0.335)     # 主模型：再加台指期夜盤
# 2026-10-30 修正：z > 0.3 原標「偏買」改為「低（偏多）」——該區間只是賣壓低，
# 不是買訊號；強輸入日（如 2026-10-28，TSM +2.95%、夜盤 +1.73%）曾因此被誤讀為偏買，
# 但當日台積電外資實際仍賣超 77 億。5 年回測（1,149 天）：原偏買級買超 75.6%、平均 +63.2 億，
# 原低級買超只有 47.2%、平均 -10.1 億，兩者差距大，故保留「偏多」子標籤以免完全合併後損失區分度。
# tier_key 保留 "buy" 以對應既有回測統計表，標籤與色調改為中性。
FSW_TIERS = ((-1.0, "high", "高", "bear"), (-0.5, "mid", "中", "bear"), (0.3, "low", "低", "neutral"), (99, "buy", "低（偏多）", "neutral"))
FSW_STATS = {   # 備援模型：全期回測（1,171 日）／樣本外最後一年（242 日）
    "high": {"n": 107, "big_sell_n": 47, "oos_n": 27, "oos_big_sell_n": 12, "share_pct": 9.1, "big_sell_pct": 43.9, "avg_flow_bn": -165.3, "avg_fx_pct": 0.184, "avg_ret_pct": -1.59, "oos_big_sell_pct": 44.4, "oos_avg_flow_bn": -308.1},
    "mid": {"n": 193, "big_sell_n": 32, "oos_n": 35, "oos_big_sell_n": 9, "share_pct": 16.5, "big_sell_pct": 16.6, "avg_flow_bn": -80.2, "avg_fx_pct": 0.14, "avg_ret_pct": -0.78, "oos_big_sell_pct": 25.7, "oos_avg_flow_bn": -222.6},
    "low": {"n": 579, "big_sell_n": 35, "oos_n": 108, "oos_big_sell_n": 16, "share_pct": 49.4, "big_sell_pct": 6.0, "avg_flow_bn": -9.6, "avg_fx_pct": 0.016, "avg_ret_pct": 0.21, "oos_big_sell_pct": 14.8, "oos_avg_flow_bn": -70.8},
    "buy": {"n": 292, "big_sell_n": 4, "oos_n": 72, "oos_big_sell_n": 2, "share_pct": 24.9, "big_sell_pct": 1.4, "avg_flow_bn": 54.6, "avg_fx_pct": -0.137, "avg_ret_pct": 1.23, "oos_big_sell_pct": 2.8, "oos_avg_flow_bn": 20.4},
}
FSW_STATS_N = {   # 主模型（含夜盤）：全期回測（1,171 日）／樣本外最後一年（242 日）
    "high": {"n": 123, "big_sell_n": 57, "oos_n": 40, "oos_big_sell_n": 17, "share_pct": 10.5, "big_sell_pct": 46.3, "avg_flow_bn": -193.0, "avg_fx_pct": 0.192, "avg_ret_pct": -1.75, "oos_big_sell_pct": 42.5, "oos_avg_flow_bn": -311.3},
    "mid": {"n": 178, "big_sell_n": 31, "oos_n": 29, "oos_big_sell_n": 10, "share_pct": 15.2, "big_sell_pct": 17.4, "avg_flow_bn": -77.8, "avg_fx_pct": 0.148, "avg_ret_pct": -0.95, "oos_big_sell_pct": 34.5, "oos_avg_flow_bn": -218.3},
    "low": {"n": 551, "big_sell_n": 27, "oos_n": 88, "oos_big_sell_n": 8, "share_pct": 47.1, "big_sell_pct": 4.9, "avg_flow_bn": -9.6, "avg_fx_pct": 0.025, "avg_ret_pct": 0.17, "oos_big_sell_pct": 9.1, "oos_avg_flow_bn": -66.1},
    "buy": {"n": 319, "big_sell_n": 3, "oos_n": 85, "oos_big_sell_n": 4, "share_pct": 27.2, "big_sell_pct": 0.9, "avg_flow_bn": 62.9, "avg_fx_pct": -0.15, "avg_ret_pct": 1.41, "oos_big_sell_pct": 4.7, "oos_avg_flow_bn": 27.2},
}
FSW_BASE_BIG_SELL_PCT = 10.1


def _fsw_tier(z):
    for thr, key, lab, tone in FSW_TIERS:
        if z <= thr:
            return key, lab, tone
    return FSW_TIERS[-1][1:]


def night_session(tx_rows: list[dict]) -> pd.DataFrame:
    """
    台指期夜盤漲跌。FinMind TaiwanFuturesDaily 的 after_market 日期 D ＝ D−1 15:00 至 D 05:00 的夜盤
    （D 日盤開盤前已知）。回傳 index 為台股日期 D：night_pct、close、prev_close、contract。
    """
    if not tx_rows:
        return pd.DataFrame()
    df = pd.DataFrame(tx_rows)
    need = {"date", "contract_date", "close", "trading_session", "volume"}
    if not need <= set(df.columns):
        return pd.DataFrame()
    df = df[df["contract_date"].astype(str).str.fullmatch(r"\d{6}") & (pd.to_numeric(df["close"], errors="coerce") > 0)].copy()
    df["close"] = pd.to_numeric(df["close"]); df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0)
    pos = df[df["trading_session"] == "position"]
    am = df[df["trading_session"] == "after_market"].sort_values("volume").groupby("date").tail(1)
    if pos.empty or am.empty:
        return pd.DataFrame()
    pos_close = {(r.date, str(r.contract_date)): float(r.close) for r in pos.itertuples()}
    pos_days = sorted(pos["date"].unique())
    out = {}
    for r in am.itertuples():
        prior = [d for d in pos_days if d < r.date]
        if not prior:
            continue
        pc = pos_close.get((prior[-1], str(r.contract_date)))
        if pc:
            out[pd.Timestamp(r.date)] = {"night_pct": (float(r.close) / pc - 1) * 100, "close": float(r.close),
                                         "prev_close": pc, "contract": str(r.contract_date), "prev_date": prior[-1]}
    return pd.DataFrame(out).T.sort_index() if out else pd.DataFrame()


def foreign_sell_warning(px: pd.DataFrame, inst_days: list[dict], tsm: pd.Series, dxy: pd.Series,
                         night: pd.DataFrame | None = None, post: dict | None = None) -> dict:
    """
    px：日線（close）；inst_days：inst_by_day 輸出（外資，張）；tsm、dxy：美股日收盤序列；
    night：night_session() 輸出；post：TSM 盤後 {us_date, reg_close, last, time_et, pct}（只用於盤前模式）。
    """
    if px is None or px.empty or not inst_days or tsm is None or dxy is None or len(tsm) < 3 or len(dxy) < 3:
        return {}
    f = pd.Series({pd.Timestamp(r["date"]): float(r["foreign"]) for r in inst_days}).sort_index()
    close = px["close"].reindex(f.index).ffill()
    f_bn = (f * close / 1e5).dropna()                       # 張 × 股價 × 1000 ÷ 1 億
    sd = f_bn.rolling(60, min_periods=40).std().shift(1)
    z = (f_bn / sd).dropna()
    if len(z) < 5:
        return {}
    tsm = tsm.dropna().sort_index(); dxy = dxy.dropna().sort_index()
    dxy_a = dxy.reindex(dxy.index.union(tsm.index)).ffill().reindex(tsm.index)
    nmap = night["night_pct"].astype(float).to_dict() if night is not None and len(night) else {}

    def us_before(t):
        """台股日 t 開盤前最後一個美股收盤日（嚴格早於 t）。"""
        i = tsm.index.searchsorted(t) - 1
        return tsm.index[i] if i >= 0 else None

    def predict(u, u0, zp, t, post_pct=0.0):
        """u：台股日 t 開盤前最後一個美股收盤；u0：前一個台股日開盤前最後一個美股收盤。
        台股連假時，累計這段期間 TSM 與美元指數的變動（平常就是一天）。"""
        if u0 is None or u0 >= u:
            i = tsm.index.get_loc(u)
            if i == 0:
                return None
            u0 = tsm.index[i - 1]
        tc = (float(tsm.loc[u]) / float(tsm.loc[u0]) - 1) * 100
        dc = (float(dxy_a.loc[u]) / float(dxy_a.loc[u0]) - 1) * 100
        if np.isnan(tc) or np.isnan(dc):
            return None
        n_us = tsm.index.get_loc(u) - tsm.index.get_loc(u0)
        tt = tc + post_pct
        nt = nmap.get(pd.Timestamp(t))
        if nt is not None and not np.isnan(nt):
            a, b1, b2, b3, b4 = FSW_COEF_N
            parts = {"TSM": b1 * tt, "美元指數": b2 * dc, "昨日外資": b3 * zp, "夜盤": b4 * nt, "常數": a}
            model = "night"
        else:
            a, b1, b2, b3 = FSW_COEF
            parts = {"TSM": b1 * tt, "美元指數": b2 * dc, "昨日外資": b3 * zp, "常數": a}
            model = "basic"
            nt = None
        return sum(parts.values()), tc, dc, n_us, nt, model, parts

    # 最近 10 個台股日的回放（預估 vs 實際；回放不含當時的盤後價）
    hist = []
    zs = z.index
    for k in range(max(1, len(zs) - 10), len(zs)):
        t, tp = zs[k], zs[k - 1]
        u = us_before(t)
        if u is None or u < tp:
            continue
        p = predict(u, us_before(tp), float(z.iloc[k - 1]), t)
        if not p:
            continue
        key, lab, tone = _fsw_tier(p[0])
        hist.append({"date": t.strftime("%Y-%m-%d"), "us_date": u.strftime("%Y-%m-%d"), "tsm_pct": round(p[1], 2), "dxy_pct": round(p[2], 2),
                     "night_pct": None if p[4] is None else round(p[4], 2),
                     "pred_z": round(p[0], 2), "tier": lab, "tone": tone, "actual_bn": round(float(f_bn.loc[t]), 1),
                     "actual_lots": int(f.loc[t]), "actual_z": round(float(z.iloc[k]), 2)})

    u = tsm.index[-1]
    t_last = zs[-1]
    if u >= t_last:      # 美股收盤在最後一個台股日之後 → 盤前預警
        mode = "pre_open"
        target = u + pd.offsets.BDay(1)
        while target <= t_last:
            target += pd.offsets.BDay(1)
        zp, prev_day = float(z.iloc[-1]), t_last
    else:                # 台股已收盤，回報今天的預估與實際
        mode = "settled"
        target = t_last
        zp, prev_day = float(z.iloc[-2]), zs[-2]
        u = us_before(t_last)
    use_post = (mode == "pre_open" and post and post.get("pct") is not None
                and str(post.get("us_date")) == u.strftime("%Y-%m-%d"))
    post_pct = float(post["pct"]) if use_post else 0.0
    p = predict(u, us_before(prev_day), zp, target, post_pct)
    if not p:
        return {}
    pz, tc, dc, n_us, nt, model, parts = p
    when = "昨夜" if n_us <= 1 else f"台股休市期間 {n_us} 個美股交易日累計"
    key, lab, tone = _fsw_tier(pz)
    sd_now = float(sd.dropna().iloc[-1]) if mode == "pre_open" else float(sd.loc[t_last])
    stats = FSW_STATS_N if model == "night" else FSW_STATS
    push = lambda v: "往買超方向推" if v > 0 else "往賣超方向推"  # noqa: E731
    reads = [f"TSM {when}（美股至 {u:%m/%d}）收盤 {tc:+.2f}%"
             + (f"，盤後再 {post_pct:+.2f}%（截至美東 {post.get('time_et')}，{post.get('last'):,.2f}）" if use_post else "")
             + f"：把預估{push(parts['TSM'])} {abs(parts['TSM']):.2f}"]
    if model == "night":
        nr = night.loc[pd.Timestamp(target)]
        reads.append(f"台指期夜盤（{nr['contract']}）收 {nr['close']:,.0f}，較前一日日盤 {nt:+.2f}%：把預估{push(parts['夜盤'])} {abs(parts['夜盤']):.2f}")
    else:
        reads.append("台指期夜盤資料還沒出來，改用不含夜盤的備援模型（準確度較低）")
    reads += [
        f"美元指數{when} {dc:+.2f}%：{'美元走強，' if dc > 0 else '美元走弱，'}把預估{push(parts['美元指數'])} {abs(parts['美元指數']):.2f}",
        f"前一交易日（{prev_day:%m/%d}）外資 {float(f.loc[prev_day]):+,.0f} 張（{float(f_bn.loc[prev_day]):+,.0f} 億，z {zp:+.2f}）：昨天的買賣超通常會延續到今天",
    ]
    st = stats[key]
    reads.append(f"過去像今天這樣「{lab}」的日子，{st['n']} 天裡有 {st['big_sell_n']} 天（{st['big_sell_pct']:.0f}%）外資大賣，平常是 {FSW_BASE_BIG_SELL_PCT:.0f}%，"
                 f"外資平均 {st['avg_flow_bn']:+.0f} 億、台幣平均{'貶' if st['avg_fx_pct'] > 0 else '升'} {abs(st['avg_fx_pct']):.2f}%")
    out = {
        "mode": mode, "model": model, "target_date": target.strftime("%Y-%m-%d"), "us_date": u.strftime("%Y-%m-%d"),
        "tsm_pct": round(tc, 2), "dxy_pct": round(dc, 2), "us_sessions": int(n_us),
        "post_pct": round(post_pct, 2) if use_post else None, "post_time_et": post.get("time_et") if use_post else None,
        "night_pct": None if nt is None else round(nt, 2),
        "night_close": float(night.loc[pd.Timestamp(target), "close"]) if model == "night" else None,
        "prev_date": prev_day.strftime("%Y-%m-%d"), "prev_lots": int(f.loc[prev_day]), "prev_bn": round(float(f_bn.loc[prev_day]), 1), "prev_z": round(zp, 2),
        "pred_z": round(pz, 2), "pred_bn": round(pz * sd_now, 0), "sd_bn": round(sd_now, 1),
        "tier_key": key, "tier": lab, "tone": tone, "contrib": {k: round(v, 2) for k, v in parts.items()}, "reads": reads,
        "stats": stats, "base_big_sell_pct": FSW_BASE_BIG_SELL_PCT, "history": hist[::-1],
    }
    if mode == "settled":
        out["actual_lots"] = int(f.loc[t_last]); out["actual_bn"] = round(float(f_bn.loc[t_last]), 1); out["actual_z"] = round(float(z.iloc[-1]), 2)
    return out


# ================================================================ 隔夜費半 → 開盤跳空（歷史情境參考）
# 樣本外驗證：係數用 2016-08–2021-10 估計，2021-11–2026-10 測試（證交所加權指數開盤、FinMind 台積電）。
#   跳空 ＝ 開盤 ÷ 前一日收盤 − 1；費半隔夜 ＝ 前一個台股日開盤前到今天開盤前的最後一個美股收盤（連假累計）。
#   加權指數跳空平均誤差 0.305 個百分點（基準 0.403）；台積電 0.831（基準 1.161）。
#   加 S&P500／VOO／道瓊／美元兌台幣幾乎沒有改善，所以只用費半。
#   隔夜資訊預測的是跳空，不是盤中：台積電跳空與盤中相關 −0.03，盤中方向約五五波。
# 預估區間：近 250 個交易日殘差的 p10–p90（測試期實際涵蓋約 78%）。
# 情境表：2016-08–2026-10 依費半隔夜漲跌分組，全日與盤中分開統計，附樣本數與 Wilson 95% 區間；
#   這是歷史頻率，不是下一次的機率。
GAP_MODEL = {"taiex": {"a": 0.035, "b": 0.1449, "mae_test": 0.305, "mae_base": 0.403, "n_train": 1286, "n_test": 1211, "cover_roll_test": 78.3, "gap_intra_corr_test": 0.371, "buckets": [{"bin": "≤−3%", "n": 177, "gap_median": -0.57, "gap_p10": -1.67, "gap_p90": -0.13, "intra_mean": -0.6, "day_down_k": 154, "day_down_ci": [81.3, 91.2], "intra_down_k": 119, "intra_down_ci": [60.0, 73.7], "years": {"2016": 2, "2017": 3, "2018": 14, "2019": 8, "2020": 22, "2021": 13, "2022": 34, "2023": 9, "2024": 22, "2025": 19, "2026": 31}}, {"bin": "−3～−1.5%", "n": 261, "gap_median": -0.25, "gap_p10": -0.73, "gap_p90": 0.15, "intra_mean": -0.3, "day_down_k": 193, "day_down_ci": [68.3, 78.9], "intra_down_k": 163, "intra_down_ci": [56.4, 68.1], "years": {"2016": 4, "2017": 13, "2018": 24, "2019": 23, "2020": 24, "2021": 30, "2022": 43, "2023": 32, "2024": 24, "2025": 26, "2026": 18}}, {"bin": "−1.5～−0.5%", "n": 386, "gap_median": -0.04, "gap_p10": -0.42, "gap_p90": 0.27, "intra_mean": -0.02, "day_down_k": 197, "day_down_ci": [46.1, 56.0], "intra_down_k": 174, "intra_down_ci": [40.2, 50.1], "years": {"2016": 18, "2017": 37, "2018": 48, "2019": 48, "2020": 35, "2021": 36, "2022": 35, "2023": 43, "2024": 40, "2025": 28, "2026": 18}}, {"bin": "±0.5%", "n": 656, "gap_median": 0.05, "gap_p10": -0.25, "gap_p90": 0.36, "intra_mean": 0.01, "day_down_k": 299, "day_down_ci": [41.8, 49.4], "intra_down_k": 323, "intra_down_ci": [45.4, 53.1], "years": {"2016": 41, "2017": 107, "2018": 65, "2019": 70, "2020": 57, "2021": 64, "2022": 38, "2023": 63, "2024": 51, "2025": 68, "2026": 32}}, {"bin": "0.5～1.5%", "n": 473, "gap_median": 0.15, "gap_p10": -0.12, "gap_p90": 0.49, "intra_mean": 0.15, "day_down_k": 153, "day_down_ci": [28.3, 36.7], "intra_down_k": 192, "intra_down_ci": [36.3, 45.1], "years": {"2016": 32, "2017": 62, "2018": 62, "2019": 43, "2020": 41, "2021": 49, "2022": 31, "2023": 37, "2024": 44, "2025": 42, "2026": 30}}, {"bin": "1.5～3%", "n": 359, "gap_median": 0.29, "gap_p10": -0.0, "gap_p90": 0.83, "intra_mean": 0.16, "day_down_k": 91, "day_down_ci": [21.1, 30.1], "intra_down_k": 135, "intra_down_ci": [32.7, 42.7], "years": {"2016": 7, "2017": 23, "2018": 23, "2019": 38, "2020": 42, "2021": 33, "2022": 32, "2023": 38, "2024": 42, "2025": 42, "2026": 39}}, {"bin": "≥3%", "n": 185, "gap_median": 0.63, "gap_p10": 0.13, "gap_p90": 1.56, "intra_mean": 0.41, "day_down_k": 28, "day_down_ci": [10.7, 21.0], "intra_down_k": 61, "intra_down_ci": [26.6, 40.0], "years": {"2016": 2, "2017": 1, "2018": 11, "2019": 12, "2020": 24, "2021": 19, "2022": 33, "2023": 17, "2024": 19, "2025": 18, "2026": 29}}]}, "2330": {"a": 0.0611, "b": 0.381, "mae_test": 0.831, "mae_base": 1.161, "n_train": 1286, "n_test": 1212, "cover_roll_test": 77.3, "gap_intra_corr_test": -0.025, "buckets": [{"bin": "≤−3%", "n": 177, "gap_median": -1.85, "gap_p10": -3.98, "gap_p90": -0.53, "intra_mean": 0.11, "day_down_k": 154, "day_down_ci": [81.3, 91.2], "intra_down_k": 69, "intra_down_ci": [32.1, 46.3], "years": {"2016": 2, "2017": 3, "2018": 14, "2019": 8, "2020": 22, "2021": 13, "2022": 34, "2023": 9, "2024": 22, "2025": 19, "2026": 31}}, {"bin": "−3～−1.5%", "n": 261, "gap_median": -0.87, "gap_p10": -2.01, "gap_p90": 0.38, "intra_mean": 0.01, "day_down_k": 184, "day_down_ci": [64.7, 75.7], "intra_down_k": 113, "intra_down_ci": [37.4, 49.4], "years": {"2016": 4, "2017": 13, "2018": 24, "2019": 23, "2020": 24, "2021": 30, "2022": 43, "2023": 32, "2024": 24, "2025": 26, "2026": 18}}, {"bin": "−1.5～−0.5%", "n": 387, "gap_median": -0.22, "gap_p10": -1.25, "gap_p90": 0.86, "intra_mean": -0.0, "day_down_k": 216, "day_down_ci": [50.8, 60.7], "intra_down_k": 183, "intra_down_ci": [42.4, 52.3], "years": {"2016": 18, "2017": 37, "2018": 48, "2019": 48, "2020": 35, "2021": 36, "2022": 35, "2023": 43, "2024": 40, "2025": 28, "2026": 19}}, {"bin": "±0.5%", "n": 656, "gap_median": 0.0, "gap_p10": -0.85, "gap_p90": 1.03, "intra_mean": -0.0, "day_down_k": 283, "day_down_ci": [39.4, 47.0], "intra_down_k": 304, "intra_down_ci": [42.6, 50.2], "years": {"2016": 41, "2017": 107, "2018": 65, "2019": 70, "2020": 57, "2021": 64, "2022": 38, "2023": 63, "2024": 51, "2025": 68, "2026": 32}}, {"bin": "0.5～1.5%", "n": 473, "gap_median": 0.44, "gap_p10": -0.69, "gap_p90": 1.4, "intra_mean": 0.04, "day_down_k": 150, "day_down_ci": [27.7, 36.0], "intra_down_k": 205, "intra_down_ci": [38.9, 47.8], "years": {"2016": 32, "2017": 62, "2018": 62, "2019": 43, "2020": 41, "2021": 49, "2022": 31, "2023": 37, "2024": 44, "2025": 42, "2026": 30}}, {"bin": "1.5～3%", "n": 359, "gap_median": 0.87, "gap_p10": -0.34, "gap_p90": 2.17, "intra_mean": -0.02, "day_down_k": 85, "day_down_ci": [19.6, 28.3], "intra_down_k": 172, "intra_down_ci": [42.8, 53.1], "years": {"2016": 7, "2017": 23, "2018": 23, "2019": 38, "2020": 42, "2021": 33, "2022": 32, "2023": 38, "2024": 42, "2025": 42, "2026": 39}}, {"bin": "≥3%", "n": 185, "gap_median": 1.87, "gap_p10": 0.43, "gap_p90": 3.77, "intra_mean": -0.26, "day_down_k": 25, "day_down_ci": [9.3, 19.2], "intra_down_k": 101, "intra_down_ci": [47.4, 61.6], "years": {"2016": 2, "2017": 1, "2018": 11, "2019": 12, "2020": 24, "2021": 19, "2022": 33, "2023": 17, "2024": 19, "2025": 18, "2026": 29}}]}}
GAP_BINS = [-99, -3, -1.5, -0.5, 0.5, 1.5, 3, 99]


def _overnight_series(days: pd.DatetimeIndex, us: pd.Series) -> pd.Series:
    ref = us.index
    out = []
    for i, t in enumerate(days):
        if i == 0:
            out.append(np.nan); continue
        ia, ib = ref.searchsorted(days[i - 1]) - 1, ref.searchsorted(t) - 1
        out.append((us.iloc[ib] / us.iloc[ia] - 1) * 100 if ia >= 0 and ib > ia else (0.0 if ib == ia and ia >= 0 else np.nan))
    return pd.Series(out, index=days)


# 台積電開盤缺口：ADR＋台指期夜盤（gap_validation/README.md 2026-11-04 定版的生產規格）
# 係數：2021-01～2026-11-03 全資料重估（n=1,412）；誤差用樣本外數字（訓練 2021–2023、測試 2024-01～2026-11，n=684）。
# 夜盤缺資料時退回只用 ADR（2021-11～2026-11 單變數回歸）。
ADR_GAP_MODEL = {"a": 0.0305, "b_adr": 0.2170, "b_night": 0.9639, "a_adr": 0.07, "b_adr_only": 0.473,
                 "mae_test": 0.726, "mae_adr_only": 0.879, "mae_base": 1.269, "n_fit": 1412, "n_test": 684,
                 "test_window": "2024-01～2026-11", "adr_corr": 0.69, "adr_same_dir_pct": 79.6}


def adr_night_gap(px: pd.DataFrame, tsm: pd.Series, night: pd.DataFrame | None = None) -> dict:
    """
    px：台積電日線（open, close）；tsm：TSM ADR 日收盤（美股日期）；night：night_session() 輸出（index＝台股日 D）。
    台股最後一天之後已有新的 ADR 收盤 → 盤前模式（預估下一個台股日）；否則為已收盤模式（對照實際）。
    """
    if px is None or px.empty or tsm is None or len(tsm) < 30:
        return {}
    M = ADR_GAP_MODEL
    tsm = tsm.dropna().sort_index()
    df = px[["open", "close"]].astype(float).sort_index()
    df = df[(df["open"] > 0) & (df["close"] > 0)]
    if len(df) < 30:
        return {}
    prev = df["close"].shift(1)
    gap = (df["open"] / prev - 1) * 100
    intra = (df["close"] / df["open"] - 1) * 100
    adr = _overnight_series(df.index, tsm)
    ns = (night["night_pct"].astype(float) if night is not None and not night.empty and "night_pct" in night
          else pd.Series(dtype=float))
    ns.index = pd.to_datetime(ns.index)
    nt = ns.reindex(df.index)
    pred_full = M["a"] + M["b_adr"] * adr + M["b_night"] * nt
    pred_adr = M["a_adr"] + M["b_adr_only"] * adr

    def band(pred):
        r = (gap - pred).dropna().iloc[-250:]
        return ((float(r.quantile(0.1)), float(r.quantile(0.9))), len(r), float(r.abs().mean())) if len(r) >= 40 else (None, len(r), None)

    u, t_last = tsm.index[-1], df.index[-1]
    if u >= t_last:
        mode = "pre_open"
        target = u + pd.offsets.BDay(1)
        while target <= t_last:
            target += pd.offsets.BDay(1)
        ia = tsm.index.searchsorted(t_last) - 1
        a_pct = (float(tsm.iloc[-1]) / float(tsm.iloc[ia]) - 1) * 100 if ia >= 0 else None
        later = ns[ns.index > t_last]
        n_pct = float(later.iloc[-1]) if len(later) else None
        n_date = later.index[-1].strftime("%Y-%m-%d") if len(later) else None
        ref_close = float(df["close"].iloc[-1])
    else:
        mode = "settled"
        target = t_last
        a_pct = float(adr.iloc[-1]) if not np.isnan(adr.iloc[-1]) else None
        n_pct = float(nt.iloc[-1]) if not np.isnan(nt.iloc[-1]) else None
        n_date = t_last.strftime("%Y-%m-%d") if n_pct is not None else None
        ref_close = float(prev.iloc[-1])
    if a_pct is None:
        return {}
    full = n_pct is not None
    pg = M["a"] + M["b_adr"] * a_pct + M["b_night"] * n_pct if full else M["a_adr"] + M["b_adr_only"] * a_pct
    (bd, n_res, mae_recent) = band(pred_full if full else pred_adr)
    out = {"mode": mode, "target_date": target.strftime("%Y-%m-%d"), "us_date": u.strftime("%Y-%m-%d"),
           "model": "adr_night" if full else "adr_only", "adr_pct": round(a_pct, 2),
           "night_pct": round(n_pct, 2) if full else None, "night_date": n_date,
           "ref_close": round(ref_close, 2), "pred_gap_pct": round(pg, 2), "pred_open": round(ref_close * (1 + pg / 100), 1),
           "band_pct": [round(pg + bd[0], 2), round(pg + bd[1], 2)] if bd else None,
           "open_band": [round(ref_close * (1 + (pg + bd[0]) / 100), 1), round(ref_close * (1 + (pg + bd[1]) / 100), 1)] if bd else None,
           "recent": {"n": n_res, "mae": round(mae_recent, 3) if mae_recent is not None else None},
           "coef": {k: M[k] for k in M}}
    if mode == "settled":
        out["actual"] = {"gap_pct": round(float(gap.iloc[-1]), 2), "intra_pct": round(float(intra.iloc[-1]), 2),
                         "in_band": bool(bd is not None and pg + bd[0] <= gap.iloc[-1] <= pg + bd[1])}
    hist = []
    for t in (df.index[-11:-1] if mode == "settled" else df.index[-10:]):
        if np.isnan(adr.get(t, np.nan)) or np.isnan(gap.get(t, np.nan)):
            continue
        nv = nt.get(t, np.nan)
        p_ = float(pred_full.loc[t]) if not np.isnan(nv) else float(pred_adr.loc[t])
        hist.append({"date": t.strftime("%Y-%m-%d"), "adr_pct": round(float(adr.loc[t]), 2),
                     "night_pct": None if np.isnan(nv) else round(float(nv), 2), "pred_gap_pct": round(p_, 2),
                     "gap_pct": round(float(gap.loc[t]), 2), "intra_pct": round(float(intra.loc[t]), 2)})
    out["history"] = hist[::-1]
    return out


def overnight_gap(sox: pd.Series, frames: dict) -> dict:
    """
    sox：費半日收盤（美股日期）；frames：{"taiex": df, "2330": df}，df 為台股日線（open, close）。
    台股最後一天之後已有新的美股收盤 → 盤前模式（預估下一個台股日）；否則為已收盤模式（對照實際）。
    """
    if sox is None or len(sox) < 30:
        return {}
    sox = sox.dropna().sort_index()
    u = sox.index[-1]
    out = {"us_date": u.strftime("%Y-%m-%d"), "items": {}}
    for key, df in frames.items():
        if df is None or df.empty or key not in GAP_MODEL or len(df) < 30:
            continue
        M = GAP_MODEL[key]
        df = df[["open", "close"]].astype(float).sort_index()
        df = df[(df["open"] > 0) & (df["close"] > 0)]
        prev = df["close"].shift(1)
        gap = (df["open"] / prev - 1) * 100
        intra = (df["close"] / df["open"] - 1) * 100
        ov = _overnight_series(df.index, sox)
        pred = M["a"] + M["b"] * ov
        resid = (gap - pred).dropna().iloc[-250:]
        lo, hi = (float(resid.quantile(0.1)), float(resid.quantile(0.9))) if len(resid) >= 120 else (None, None)
        t_last = df.index[-1]
        if u >= t_last:
            mode = "pre_open"
            target = u + pd.offsets.BDay(1)
            while target <= t_last:
                target += pd.offsets.BDay(1)
            ia, ib = sox.index.searchsorted(t_last) - 1, len(sox) - 1
            sx = (float(sox.iloc[ib]) / float(sox.iloc[ia]) - 1) * 100 if ia >= 0 else None
            n_us = ib - ia
            ref_close = float(df["close"].iloc[-1])
        else:
            mode = "settled"
            target = t_last
            sx = float(ov.iloc[-1]) if not np.isnan(ov.iloc[-1]) else None
            n_us = int(sox.index.searchsorted(t_last) - sox.index.searchsorted(df.index[-2])) if len(df) > 1 else 1
            ref_close = float(prev.iloc[-1])
        if sx is None:
            continue
        pg = M["a"] + M["b"] * sx
        i = int(np.searchsorted(GAP_BINS, sx, side="left")) - 1
        i = min(max(i, 0), len(M["buckets"]) - 1)
        bk = M["buckets"][i]
        item = {"mode": mode, "target_date": target.strftime("%Y-%m-%d"), "sox_pct": round(sx, 2), "us_sessions": int(n_us),
                "ref_close": round(ref_close, 2), "pred_gap_pct": round(pg, 2),
                "band_pct": [round(pg + lo, 2), round(pg + hi, 2)] if lo is not None else None,
                "pred_open": round(ref_close * (1 + pg / 100), 1),
                "open_band": [round(ref_close * (1 + (pg + lo) / 100), 1), round(ref_close * (1 + (pg + hi) / 100), 1)] if lo is not None else None,
                "scenario": bk, "model": {k: M[k] for k in ("mae_test", "mae_base", "n_train", "n_test", "cover_roll_test", "gap_intra_corr_test")}}
        if mode == "settled":
            item["actual"] = {"gap_pct": round(float(gap.iloc[-1]), 2), "intra_pct": round(float(intra.iloc[-1]), 2),
                              "ret_pct": round(float((df["close"].iloc[-1] / prev.iloc[-1] - 1) * 100), 2),
                              "in_band": bool(lo is not None and pg + lo <= gap.iloc[-1] <= pg + hi)}
        hist = []
        for t in df.index[-11:-1] if mode == "settled" else df.index[-10:]:
            if np.isnan(ov.get(t, np.nan)) or np.isnan(gap.get(t, np.nan)):
                continue
            p_ = M["a"] + M["b"] * float(ov.loc[t])
            hist.append({"date": t.strftime("%Y-%m-%d"), "sox_pct": round(float(ov.loc[t]), 2), "pred_gap_pct": round(p_, 2),
                         "gap_pct": round(float(gap.loc[t]), 2), "intra_pct": round(float(intra.loc[t]), 2)})
        item["history"] = hist[::-1]
        out["items"][key] = item
    return out if out["items"] else {}
