# ============================================================
# spy_market_pulse.py — SPY 盤面脈搏（均線 / VWAP / 開盤量 / 尾盤 Fib / OI）
# ============================================================

from __future__ import annotations

import datetime
from typing import Any

import numpy as np
import pandas as pd
import yfinance as yf

from price_volume_analysis import analyze_price_volume

SYMBOL = "SPY"
DAILY_LOOKBACK_DAYS = 90
INTRADAY_INTERVAL = "5m"
OPENING_RANGE_MINUTES = 30
LATE_SESSION_MINUTES = 90  # 尾盤視窗


def _session_timezone(symbol: str) -> str:
    s = symbol.upper()
    if s.endswith(".TW"):
        return "Asia/Taipei"
    if s.endswith(".SI"):
        return "Asia/Singapore"
    return "America/New_York"


def _supports_options(symbol: str) -> bool:
    """期權鏈以美股為主。"""
    upper = symbol.upper()
    return not (upper.endswith(".TW") or upper.endswith(".SI"))


def _index_dates(idx: pd.Index, tz: str) -> pd.Index:
    try:
        return idx.tz_convert(tz).date
    except Exception:
        try:
            return idx.tz_localize("UTC").tz_convert(tz).date
        except Exception:
            return pd.Index([i.date() for i in idx])


def _safe_float(value: Any) -> float | None:
    try:
        if value is None or (isinstance(value, float) and np.isnan(value)):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _fetch_daily(symbol: str = SYMBOL) -> pd.DataFrame:
    end = datetime.date.today() + datetime.timedelta(days=1)
    start = end - datetime.timedelta(days=DAILY_LOOKBACK_DAYS)
    try:
        df = yf.Ticker(symbol).history(
            start=str(start), end=str(end), auto_adjust=True
        )
    except Exception as exc:
        print(f"⚠️ {symbol} 日線抓取失敗：{exc}")
        return pd.DataFrame()
    if df.empty:
        return pd.DataFrame()
    cols = [c for c in ("Open", "High", "Low", "Close", "Volume") if c in df.columns]
    return df[cols].dropna().astype("float64")


def _fetch_intraday(symbol: str = SYMBOL) -> pd.DataFrame:
    """近數日 5 分鐘 K，取最後一個有成交的交易日。"""
    tz = _session_timezone(symbol)
    try:
        df = yf.Ticker(symbol).history(
            period="5d", interval=INTRADAY_INTERVAL, auto_adjust=True
        )
    except Exception as exc:
        print(f"⚠️ {symbol} 盤中資料抓取失敗：{exc}")
        return pd.DataFrame()
    if df.empty:
        return pd.DataFrame()
    cols = [c for c in ("Open", "High", "Low", "Close", "Volume") if c in df.columns]
    df = df[cols].dropna().astype("float64")
    if df.empty:
        return df
    dates = _index_dates(df.index, tz)
    last_day = dates[-1]
    mask = np.array([d == last_day for d in dates])
    return df.loc[mask].copy()


def _ma_block(daily: pd.DataFrame) -> dict[str, Any]:
    if daily.empty or "Close" not in daily.columns:
        return {"status": "unavailable"}
    close = daily["Close"]
    price = float(close.iloc[-1])
    ma5 = float(close.rolling(5).mean().iloc[-1]) if len(close) >= 5 else None
    ma20 = float(close.rolling(20).mean().iloc[-1]) if len(close) >= 20 else None
    ma30 = float(close.rolling(30).mean().iloc[-1]) if len(close) >= 30 else None

    def rel(ma: float | None) -> str | None:
        if ma is None:
            return None
        if price > ma * 1.002:
            return "above"
        if price < ma * 0.998:
            return "below"
        return "flat"

    stack = [m for m in (ma5, ma20, ma30) if m is not None]
    if len(stack) == 3:
        if ma5 > ma20 > ma30:
            structure = "多頭排列"
        elif ma5 < ma20 < ma30:
            structure = "空頭排列"
        else:
            structure = "糾結"
    else:
        structure = "資料不足"

    return {
        "status": "ok",
        "price": round(price, 2),
        "ma5": round(ma5, 2) if ma5 is not None else None,
        "ma20": round(ma20, 2) if ma20 is not None else None,
        "ma30": round(ma30, 2) if ma30 is not None else None,
        "vsMa5": rel(ma5),
        "vsMa20": rel(ma20),
        "vsMa30": rel(ma30),
        "structure": structure,
        "distMa20Pct": round((price / ma20 - 1) * 100, 2) if ma20 else None,
    }


def _spot_price(ticker: yf.Ticker, daily: pd.DataFrame | None = None) -> float | None:
    try:
        fast = getattr(ticker, "fast_info", None)
        if fast is not None:
            px = _safe_float(fast.get("lastPrice") or fast.get("last_price"))
            if px and px > 0:
                return px
    except Exception:
        pass
    try:
        info = ticker.info or {}
        px = _safe_float(
            info.get("regularMarketPrice")
            or info.get("currentPrice")
            or info.get("previousClose")
        )
        if px and px > 0:
            return px
    except Exception:
        pass
    if daily is not None and not daily.empty and "Close" in daily.columns:
        return float(daily["Close"].iloc[-1])
    return None


def _turnover_label(volume_vs_avg: float | None, turnover_pct: float | None) -> str:
    if volume_vs_avg is None:
        return "資料不足"
    if volume_vs_avg >= 3.0:
        return "極高"
    if volume_vs_avg >= 2.0:
        return "脈衝型"
    if volume_vs_avg >= 1.3:
        return "偏高"
    if volume_vs_avg >= 0.85:
        return "穩定"
    return "穩定（低）"


def _turnover_block(daily: pd.DataFrame, ticker: yf.Ticker) -> dict[str, Any]:
    if daily.empty or "Volume" not in daily.columns:
        return {"status": "unavailable"}
    vol = float(daily["Volume"].iloc[-1])
    avg20 = float(daily["Volume"].tail(20).mean()) if len(daily) >= 5 else None
    shares = None
    try:
        info = ticker.info or {}
        shares = _safe_float(info.get("sharesOutstanding") or info.get("floatShares"))
    except Exception:
        shares = None

    turnover_pct = None
    if shares and shares > 0:
        turnover_pct = vol / shares * 100

    rel = None
    if avg20 and avg20 > 0:
        rel = vol / avg20

    label = _turnover_label(rel, turnover_pct)
    note = (
        f"日量相對 20 日均 {rel:.2f}x" if rel is not None else "量能資料不足"
    )
    if turnover_pct is not None:
        note = f"換手約 {turnover_pct:.3f}% · {note}"

    return {
        "status": "ok",
        "volume": int(vol),
        "avgVolume20d": int(avg20) if avg20 is not None else None,
        "volumeVsAvg": round(rel, 2) if rel is not None else None,
        "sharesOutstanding": int(shares) if shares is not None else None,
        "turnoverPct": round(turnover_pct, 4) if turnover_pct is not None else None,
        "label": label,
        "note": note,
    }


def _find_oi_walls(
    calls: pd.DataFrame, puts: pd.DataFrame, spot: float
) -> dict[str, Any]:
    """找出現價上下方最大 OI 的 Call / Put 牆。"""
    call_wall = put_wall = None
    try:
        c = calls.copy()
        p = puts.copy()
        c["openInterest"] = c["openInterest"].fillna(0)
        p["openInterest"] = p["openInterest"].fillna(0)
        above = c[c["strike"] >= spot]
        below = p[p["strike"] <= spot]
        if not above.empty:
            row = above.loc[above["openInterest"].idxmax()]
            call_wall = {
                "strike": float(row["strike"]),
                "oi": int(row["openInterest"]),
            }
        if not below.empty:
            row = below.loc[below["openInterest"].idxmax()]
            put_wall = {
                "strike": float(row["strike"]),
                "oi": int(row["openInterest"]),
            }
        # ATM 附近最大總 OI 壓力位
        band = 0.05  # ±5%
        c_near = c[(c["strike"] >= spot * (1 - band)) & (c["strike"] <= spot * (1 + band))]
        p_near = p[(p["strike"] >= spot * (1 - band)) & (p["strike"] <= spot * (1 + band))]
        pressure = None
        if not c_near.empty or not p_near.empty:
            # 合併同 strike 的 call+put OI
            strikes: dict[float, int] = {}
            for _, r in c_near.iterrows():
                k = float(r["strike"])
                strikes[k] = strikes.get(k, 0) + int(r["openInterest"])
            for _, r in p_near.iterrows():
                k = float(r["strike"])
                strikes[k] = strikes.get(k, 0) + int(r["openInterest"])
            if strikes:
                best = max(strikes.items(), key=lambda kv: kv[1])
                pressure = {"strike": best[0], "oi": best[1]}
    except Exception as exc:
        print(f"⚠️ OI 壓力位計算失敗：{exc}")
        return {"callWall": None, "putWall": None, "pressure": None}

    return {"callWall": call_wall, "putWall": put_wall, "pressure": pressure}


def _pressure_label(
    spot: float | None, walls: dict[str, Any], pc_ratio: float | None
) -> str:
    if spot is None:
        return "現價不足，無法定位壓力位"
    call_wall = walls.get("callWall")
    put_wall = walls.get("putWall")
    pressure = walls.get("pressure")
    parts: list[str] = []
    if call_wall and call_wall["oi"] > 0:
        dist = (call_wall["strike"] / spot - 1) * 100
        parts.append(
            f"上方 Call 堡壘 {call_wall['strike']:.0f}（OI {call_wall['oi']:,} · +{dist:.1f}%）"
        )
    if put_wall and put_wall["oi"] > 0:
        dist = (put_wall["strike"] / spot - 1) * 100
        parts.append(
            f"下方 Put 牆 {put_wall['strike']:.0f}（OI {put_wall['oi']:,} · {dist:.1f}%）"
        )
    if pressure and pressure["oi"] > 0 and not parts:
        parts.append(f"窄幅區間多空對峙 @ {pressure['strike']:.0f}")
    if not parts:
        return "近月 OI 分佈分散，無明顯單點壓力"
    return "；".join(parts)


def _oi_percentile_label(pct: float | None) -> str:
    if pct is None:
        return "—"
    if pct >= 90:
        return f"{pct:.0f}%（極高）"
    if pct >= 70:
        return f"{pct:.0f}%（偏高）"
    if pct >= 40:
        return f"{pct:.0f}%（中軸）"
    return f"{pct:.0f}%（偏低）"


def _sentiment_interpretation(
    pc_ratio: float | None,
    oi_pct: float | None,
    call_oi: int,
    put_oi: int,
    walls: dict[str, Any],
) -> str:
    bits: list[str] = []
    if pc_ratio is None:
        bits.append("P/C 資料不足")
    elif pc_ratio <= 0.5:
        bits.append(f"P/C {pc_ratio:.2f} 極低，情緒偏極端樂觀／警惕")
    elif pc_ratio <= 0.8:
        bits.append(f"P/C {pc_ratio:.2f} 偏低，Call 籌碼偏多、防守看漲")
    elif pc_ratio >= 1.5:
        bits.append(f"P/C {pc_ratio:.2f} 偏高，避險／Put 需求強")
    elif pc_ratio >= 1.2:
        bits.append(f"P/C {pc_ratio:.2f}，偏審慎避險")
    else:
        bits.append(f"P/C {pc_ratio:.2f}，多空相對均衡")

    if oi_pct is not None:
        if oi_pct >= 90:
            bits.append("OI 接近鏈內最高百分位，突破任一方向可能引發 Gamma 擠壓")
        elif oi_pct >= 70:
            bits.append("OI 處於偏高區，籌碼密集")
        elif oi_pct < 40:
            bits.append("OI 相對偏低，選擇權參與度一般")
        else:
            bits.append("OI 處於鏈內中軸附近")

    call_wall = walls.get("callWall")
    put_wall = walls.get("putWall")
    if call_wall and put_wall and call_wall["oi"] and put_wall["oi"]:
        if call_wall["oi"] > put_wall["oi"] * 1.3:
            bits.append("上方 Call 牆較厚，短線阻力明顯")
        elif put_wall["oi"] > call_wall["oi"] * 1.3:
            bits.append("下方 Put 牆較厚，下跌有緩衝／支撐")

    return "。".join(bits) + "。"


def _options_oi_block(
    ticker: yf.Ticker, spot: float | None = None
) -> dict[str, Any]:
    try:
        expiries = list(ticker.options or [])
    except Exception as exc:
        print(f"⚠️ 期權到期日抓取失敗：{exc}")
        return {"status": "unavailable", "note": "無法取得期權鏈"}

    if not expiries:
        return {"status": "unavailable", "note": "無期權到期日"}

    if spot is None:
        spot = _spot_price(ticker)

    # 掃近月到期，略過 OI=0；保留最多 2 檔合計，並記錄各到期 OI 以估百分位
    call_oi = put_oi = 0
    call_vol = put_vol = 0
    details: list[dict[str, Any]] = []
    use: list[str] = []
    expiry_totals: list[int] = []
    wall_source: dict[str, Any] | None = None
    scanned = 0
    for exp in expiries:
        scanned += 1
        if scanned > 12:
            break
        try:
            chain = ticker.option_chain(exp)
            c_oi = int(chain.calls["openInterest"].fillna(0).sum())
            p_oi = int(chain.puts["openInterest"].fillna(0).sum())
            c_vol = int(chain.calls["volume"].fillna(0).sum())
            p_vol = int(chain.puts["volume"].fillna(0).sum())
            total_exp = c_oi + p_oi
            if total_exp <= 0:
                continue
            expiry_totals.append(total_exp)
            if len(use) < 2:
                use.append(exp)
                call_oi += c_oi
                put_oi += p_oi
                call_vol += c_vol
                put_vol += p_vol
                details.append(
                    {
                        "expiry": exp,
                        "callOi": c_oi,
                        "putOi": p_oi,
                        "putCallOiRatio": round(p_oi / c_oi, 2) if c_oi else None,
                    }
                )
                if wall_source is None and spot is not None:
                    wall_source = {
                        "expiry": exp,
                        "walls": _find_oi_walls(chain.calls, chain.puts, spot),
                    }
        except Exception as exc:
            print(f"⚠️ 期權鏈 {exp} 失敗：{exc}")

    if not use:
        return {
            "status": "unavailable",
            "note": "近月期權 OI 暫為 0（Yahoo 延遲／0DTE），請稍後重跑報告",
            "expiries": expiries[:2],
        }

    total = call_oi + put_oi
    pc_ratio = (put_oi / call_oi) if call_oi else None
    if pc_ratio is None:
        bias = "資料不足"
        bias_tone = "neutral"
    elif pc_ratio >= 1.2:
        bias = "Put 偏多（避險／看空情緒升溫）"
        bias_tone = "bear"
    elif pc_ratio <= 0.8:
        bias = "Call 偏多（追漲／看多情緒）"
        bias_tone = "bull"
    else:
        bias = "多空相對均衡"
        bias_tone = "neutral"

    # 鏈內百分位：近月合計相對所有可掃到期日 OI 分佈（非真 52 週，但可用）
    oi_percentile = None
    if expiry_totals:
        ranked = sorted(expiry_totals)
        # 用近月合計 vs 單到期分佈：改以「最大單到期」對齊比較
        front_total = details[0]["callOi"] + details[0]["putOi"] if details else total
        below = sum(1 for x in ranked if x <= front_total)
        oi_percentile = round(below / len(ranked) * 100, 1)

    walls = (wall_source or {}).get("walls") or {
        "callWall": None,
        "putWall": None,
        "pressure": None,
    }
    pressure = _pressure_label(spot, walls, pc_ratio)
    interpretation = _sentiment_interpretation(
        pc_ratio, oi_percentile, call_oi, put_oi, walls
    )
    oi_status = (
        "OI 接近鏈內最高百分位"
        if oi_percentile is not None and oi_percentile >= 90
        else (
            "OI 總量偏高"
            if oi_percentile is not None and oi_percentile >= 70
            else (
                "OI 處於鏈內中軸"
                if oi_percentile is not None and oi_percentile >= 40
                else "OI 總量維持常態／偏低水準"
            )
        )
    )

    return {
        "status": "ok",
        "expiries": use,
        "callOi": call_oi,
        "putOi": put_oi,
        "totalOi": total,
        "putCallOiRatio": round(pc_ratio, 2) if pc_ratio is not None else None,
        "callVolume": call_vol,
        "putVolume": put_vol,
        "bias": bias,
        "biasTone": bias_tone,
        "spot": round(spot, 2) if spot is not None else None,
        "oiPercentile": oi_percentile,
        "oiPercentileLabel": _oi_percentile_label(oi_percentile),
        "pressureLevel": pressure,
        "callWall": walls.get("callWall"),
        "putWall": walls.get("putWall"),
        "wallExpiry": (wall_source or {}).get("expiry"),
        "interpretation": interpretation,
        "oiStatus": oi_status,
        "byExpiry": details,
        "note": "OI 百分位為近月相對可掃到期日鏈內排名（非完整 52 週）；壓力位取最大 Call/Put OI 牆",
    }


def _turnover_oi_dynamics(
    turnover: dict[str, Any], options: dict[str, Any]
) -> dict[str, Any]:
    """換手率與期權未平倉動態分析（對照研究表欄位）。"""
    if turnover.get("status") != "ok" and options.get("status") not in (
        "ok",
        "unsupported",
        "unavailable",
    ):
        return {"status": "unavailable"}

    turn_label = turnover.get("label") or "資料不足"
    turn_detail = turnover.get("note") or ""
    if turnover.get("turnoverPct") is not None:
        turn_label = f"{turn_label} · {turnover['turnoverPct']}%"

    if options.get("status") == "unsupported":
        oi_status = options.get("note") or "非美股期權標的"
        pc_bias = "—"
        tone = "neutral"
    elif options.get("status") != "ok":
        oi_status = options.get("note") or "期權鏈暫不可用"
        pc_bias = "—"
        tone = "neutral"
    else:
        oi_status = options.get("oiStatus") or options.get("bias") or "—"
        if options.get("totalOi") is not None:
            oi_status = f"{oi_status}（總 OI {options['totalOi']:,}）"
        pc = options.get("putCallOiRatio")
        pc_bias = options.get("bias") or "—"
        if pc is not None:
            pc_bias = f"{pc_bias} · P/C {pc}"
        tone = options.get("biasTone") or "neutral"

    return {
        "status": "ok",
        "turnoverLabel": turn_label,
        "turnoverDetail": turn_detail,
        "volumeVsAvg": turnover.get("volumeVsAvg"),
        "turnoverPct": turnover.get("turnoverPct"),
        "oiStatus": oi_status,
        "pcBias": pc_bias,
        "tone": tone,
        "note": "預估日換手＝日量/流通股；OI 狀態與 P/C 來自近月期權鏈",
    }


def _vwap_and_session(intraday: pd.DataFrame, tz: str = "America/New_York") -> dict[str, Any]:
    if intraday.empty or len(intraday) < 3:
        return {
            "vwap": {"status": "unavailable"},
            "openingRange": {"status": "unavailable"},
            "lateFib": {"status": "unavailable"},
        }

    typical = (intraday["High"] + intraday["Low"] + intraday["Close"]) / 3.0
    vol = intraday["Volume"].clip(lower=0)
    cum_vol = vol.cumsum()
    cum_pv = (typical * vol).cumsum()
    vwap_series = cum_pv / cum_vol.replace(0, np.nan)
    vwap = _safe_float(vwap_series.iloc[-1])
    last = float(intraday["Close"].iloc[-1])
    if vwap and vwap > 0:
        bias_pct = (last / vwap - 1) * 100
        if bias_pct > 0.05:
            bias = "價在 VWAP 上方（盤中偏多）"
            tone = "bull"
        elif bias_pct < -0.05:
            bias = "價在 VWAP 下方（盤中偏空）"
            tone = "bear"
        else:
            bias = "貼近 VWAP（中性）"
            tone = "neutral"
    else:
        bias_pct = None
        bias = "VWAP 不足"
        tone = "neutral"

    # Opening range：前 30 分鐘
    bars_or = max(1, OPENING_RANGE_MINUTES // 5)
    or_df = intraday.iloc[:bars_or]
    or_high = float(or_df["High"].max())
    or_low = float(or_df["Low"].min())
    or_vol = float(or_df["Volume"].sum())
    day_vol = float(vol.sum())
    or_share = (or_vol / day_vol * 100) if day_vol > 0 else None
    or_break = (
        "向上突破開盤區間"
        if last > or_high
        else ("向下跌破開盤區間" if last < or_low else "仍在開盤區間內")
    )

    # Late-session Fibonacci：尾盤視窗高低
    bars_late = max(2, LATE_SESSION_MINUTES // 5)
    late = intraday.iloc[-bars_late:]
    hi = float(late["High"].max())
    lo = float(late["Low"].min())
    span = hi - lo
    fibs: dict[str, float] = {}
    position = None
    nearest = None
    if span > 0:
        # 由高往低回測（下跌回撤）與由低往高（上漲回撤）並列
        for name, ratio in [
            ("0", 0.0),
            ("0.236", 0.236),
            ("0.382", 0.382),
            ("0.5", 0.5),
            ("0.618", 0.618),
            ("1", 1.0),
        ]:
            # 尾盤由高點回撤價位
            fibs[name] = round(hi - span * ratio, 2)
        # 價格在高→低回撤中的位置（0=高點, 1=低點）
        position = round((hi - last) / span, 3)
        # 最近 fib
        nearest_level = min(fibs.items(), key=lambda kv: abs(kv[1] - last))
        nearest = {"level": nearest_level[0], "price": nearest_level[1]}

    session_date = None
    try:
        session_date = str(intraday.index[-1].tz_convert(tz).date())
    except Exception:
        session_date = str(intraday.index[-1])[:10]

    return {
        "sessionDate": session_date,
        "vwap": {
            "status": "ok",
            "value": round(vwap, 2) if vwap is not None else None,
            "last": round(last, 2),
            "biasPct": round(bias_pct, 3) if bias_pct is not None else None,
            "bias": bias,
            "tone": tone,
        },
        "openingRange": {
            "status": "ok",
            "minutes": OPENING_RANGE_MINUTES,
            "high": round(or_high, 2),
            "low": round(or_low, 2),
            "volume": int(or_vol),
            "volumeSharePct": round(or_share, 1) if or_share is not None else None,
            "breakout": or_break,
            "note": "前 30 分鐘高低與量能佔全日比；量能過高常伴隨方向選擇",
        },
        "lateFib": {
            "status": "ok" if span > 0 else "insufficient",
            "windowMinutes": LATE_SESSION_MINUTES,
            "high": round(hi, 2),
            "low": round(lo, 2),
            "levels": fibs,
            "retracementFromHigh": position,
            "nearest": nearest,
            "note": "尾盤區間由高點回撤比例；接近 0.382/0.618 常成短線攻防",
        },
    }


def build_symbol_market_pulse(symbol: str) -> dict[str, Any]:
    """彙整單一標的：均線、量能、VWAP、開盤量、尾盤 Fib、換手、期權 OI。"""
    sym = symbol.strip().upper()
    tz = _session_timezone(sym)
    ticker = yf.Ticker(sym)
    daily = _fetch_daily(sym)
    intraday = _fetch_intraday(sym)
    session = _vwap_and_session(intraday, tz=tz)
    spot = _spot_price(ticker, daily)
    turnover = _turnover_block(daily, ticker)
    options = (
        _options_oi_block(ticker, spot=spot)
        if _supports_options(sym)
        else {
            "status": "unsupported",
            "note": "此市場不提供美股式期權 OI 鏈",
        }
    )

    return {
        "symbol": sym,
        "updatedAt": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "movingAverages": _ma_block(daily),
        "priceVolume": analyze_price_volume(daily),
        "turnover": turnover,
        "optionsOi": options,
        "turnoverOiDynamics": _turnover_oi_dynamics(turnover, options),
        "vwap": session.get("vwap", {"status": "unavailable"}),
        "openingRange": session.get("openingRange", {"status": "unavailable"}),
        "lateFib": session.get("lateFib", {"status": "unavailable"}),
        "sessionDate": session.get("sessionDate"),
    }


def build_spy_market_pulse() -> dict[str, Any]:
    """彙整 SPY 均線、換手、期權 OI、VWAP、開盤量、尾盤 Fib。"""
    return build_symbol_market_pulse(SYMBOL)
