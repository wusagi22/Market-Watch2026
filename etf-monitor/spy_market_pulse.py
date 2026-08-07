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
        "note": note,
    }


def _options_oi_block(ticker: yf.Ticker) -> dict[str, Any]:
    try:
        expiries = list(ticker.options or [])
    except Exception as exc:
        print(f"⚠️ 期權到期日抓取失敗：{exc}")
        return {"status": "unavailable", "note": "無法取得期權鏈"}

    if not expiries:
        return {"status": "unavailable", "note": "無期權到期日"}

    # 近月（含 0DTE）常回傳 OI=0；往後掃到期日直到找到有 OI 的合約
    call_oi = put_oi = 0
    call_vol = put_vol = 0
    details: list[dict[str, Any]] = []
    use: list[str] = []
    scanned = 0
    for exp in expiries:
        if len(use) >= 2:
            break
        scanned += 1
        if scanned > 8:
            break
        try:
            chain = ticker.option_chain(exp)
            c_oi = int(chain.calls["openInterest"].fillna(0).sum())
            p_oi = int(chain.puts["openInterest"].fillna(0).sum())
            c_vol = int(chain.calls["volume"].fillna(0).sum())
            p_vol = int(chain.puts["volume"].fillna(0).sum())
            # 跳過 OI 全 0（常見於當日到期或 Yahoo 延遲）
            if c_oi + p_oi <= 0:
                continue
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
    elif pc_ratio >= 1.2:
        bias = "Put 偏多（避險／看空情緒升溫）"
    elif pc_ratio <= 0.8:
        bias = "Call 偏多（追漲／看多情緒）"
    else:
        bias = "多空相對均衡"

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
        "byExpiry": details,
        "note": "近月有 OI 的到期日合計；PC>1.2 偏避險，PC<0.8 偏追漲",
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
    options = (
        _options_oi_block(ticker)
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
        "turnover": _turnover_block(daily, ticker),
        "optionsOi": options,
        "vwap": session.get("vwap", {"status": "unavailable"}),
        "openingRange": session.get("openingRange", {"status": "unavailable"}),
        "lateFib": session.get("lateFib", {"status": "unavailable"}),
        "sessionDate": session.get("sessionDate"),
    }


def build_spy_market_pulse() -> dict[str, Any]:
    """彙整 SPY 均線、換手、期權 OI、VWAP、開盤量、尾盤 Fib。"""
    return build_symbol_market_pulse(SYMBOL)
