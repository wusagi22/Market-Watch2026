"""
tw_analytics.py — 台股個股技術面 / 籌碼面 / 綜合判讀（純計算，不做網路請求）

輸入都是 FinMind 原始 rows（list[dict]），輸出可直接 JSON 化的 dict。
所有判讀都是規則式、可重現的觀察，不是買賣建議。
"""
from __future__ import annotations

import math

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
             rev: dict, val: dict, adr: dict) -> dict:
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
