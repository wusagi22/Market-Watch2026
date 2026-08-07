# ============================================================
# price_volume_analysis.py — 價量關係（型態 / 位置 / 均量 / 背離）
# ============================================================

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

POSITION_LOOKBACK = 60
VOL_EXPAND_RATIO = 1.05
VOL_SHRINK_RATIO = 0.95
PRICE_UP_RATIO = 1.001
PRICE_DOWN_RATIO = 0.999


def _classify_pattern(price_up: bool, price_down: bool, vol_up: bool, vol_down: bool) -> tuple[str, str]:
    if price_up and vol_up:
        return "價漲量增", "up_vol_up"
    if price_up and vol_down:
        return "價漲量縮", "up_vol_down"
    if price_down and vol_up:
        return "價跌量增", "down_vol_up"
    if price_down and vol_down:
        return "價跌量縮", "down_vol_down"
    return "價量平穩", "flat"


def _classify_position(close: pd.Series) -> tuple[str, float | None]:
    lookback = min(POSITION_LOOKBACK, len(close))
    window = close.tail(lookback)
    hi = float(window.max())
    lo = float(window.min())
    last = float(close.iloc[-1])
    if hi <= lo:
        return "盤整", 0.5
    pct = (last - lo) / (hi - lo)
    if pct < 0.35:
        return "低檔", round(pct, 3)
    if pct > 0.65:
        return "高檔", round(pct, 3)
    return "盤整", round(pct, 3)


def _count_days_above_vol_ma5(volume: pd.Series, vol_ma5: pd.Series) -> int:
    count = 0
    for i in range(len(volume) - 1, -1, -1):
        vma = vol_ma5.iloc[i]
        if vma is None or np.isnan(vma) or vma <= 0:
            break
        if float(volume.iloc[i]) >= float(vma):
            count += 1
        else:
            break
    return count


def _detect_divergence(close: pd.Series, volume: pd.Series) -> str | None:
    if len(close) < 21:
        return None
    recent = close.tail(21)
    vol_recent = volume.tail(21)
    last_close = float(recent.iloc[-1])
    prev = recent.iloc[:-1]
    prev_vol = vol_recent.iloc[:-1]
    prev_high_idx = prev.idxmax()
    prev_high = float(prev.max())
    vol_at_prev_high = float(volume.loc[prev_high_idx])

    if last_close >= prev_high * 0.998 and float(volume.iloc[-1]) < vol_at_prev_high * 0.92:
        return "量縮價漲背離"

    prev_low_idx = prev.idxmin()
    prev_low = float(prev.min())
    vol_at_prev_low = float(volume.loc[prev_low_idx])
    if last_close <= prev_low * 1.002 and float(volume.iloc[-1]) > vol_at_prev_low * 1.08:
        return "量增價跌背離"

    return None


def _interpret(
    pattern: str,
    position: str,
    divergence: str | None,
    days_above_vol_ma5: int,
    vol_ma_cross: str,
) -> tuple[str, str, int]:
    """回傳 (interpretation, tone, score)。"""
    score = 0
    tone = "neutral"

    matrix: dict[str, dict[str, tuple[str, str, int]]] = {
        "低檔": {
            "價漲量增": ("止跌訊號偏強，籌碼可能由弱手轉強手", "bull", 2),
            "價跌量增": ("恐慌殺盤或洗盤，接近甩轎尾聲需觀察止穩", "warn", 0),
            "價漲量縮": ("惜售或追價不足，低檔可觀察是否打底", "neutral", 0),
            "價跌量縮": ("賣壓減輕，跌勢趨緩，接近止跌", "bull", 1),
        },
        "高檔": {
            "價漲量增": ("需慎防出貨或假突破，留意量大不漲", "warn", -1),
            "價跌量增": ("主力棄守，趨勢轉弱訊號", "bear", -2),
            "價漲量縮": ("量價背離風險，買盤動能可能衰竭", "warn", -1),
            "價跌量縮": ("高檔量縮陰跌，多頭乏力", "bear", -1),
        },
        "盤整": {
            "價漲量增": ("量增價漲，準備向上表態", "bull", 1),
            "價跌量增": ("量增價跌，準備向下表態", "bear", -1),
            "價漲量縮": ("區間內上漲但量能不足，待突破確認", "neutral", 0),
            "價跌量縮": ("區間內賣壓減輕，等待方向", "neutral", 0),
        },
    }

    base = matrix.get(position, matrix["盤整"]).get(
        pattern, ("價量訊號中性，需搭配位置與均線", "neutral", 0)
    )
    interp, tone, score = base

    if divergence == "量縮價漲背離":
        interp = f"{interp}；{divergence}，趨勢可信度下降"
        tone = "warn" if tone == "bull" else tone
        score = min(score, 0)
    elif divergence == "量增價跌背離":
        if position == "低檔":
            interp = f"{interp}；低檔{divergence}，可能為洗盤"
        else:
            interp = f"{interp}；{divergence}"
            score = min(score, -1)

    if days_above_vol_ma5 >= 3 and pattern in ("價漲量增", "價跌量增"):
        interp = f"{interp}（連 {days_above_vol_ma5} 日超 5 均量）"
        if pattern == "價漲量增" and position in ("低檔", "盤整"):
            score = min(score + 1, 2)
        elif pattern == "價跌量增" and position == "高檔":
            score = max(score - 1, -2)

    if vol_ma_cross == "golden" and pattern == "價漲量增":
        interp = f"{interp}；5 均量上穿 20 均量"
        score = min(score + 1, 2)
    elif vol_ma_cross == "death" and pattern == "價跌量增":
        interp = f"{interp}；5 均量下穿 20 均量"
        score = max(score - 1, -2)

    return interp, tone, score


def analyze_price_volume(df: pd.DataFrame) -> dict[str, Any]:
    """
    價量關係分析：四大型態、相對位置、均量交叉、連續量增、量價背離。
    需至少 20 根日 K（含 Close / Volume）。
    """
    if df is None or df.empty or len(df) < 20:
        return {"status": "unavailable", "detail": "資料不足，無法分析價量"}

    work = df.copy()
    if "Close" not in work.columns or "Volume" not in work.columns:
        return {"status": "unavailable", "detail": "缺少收盤價或成交量欄位"}

    close = work["Close"].astype("float64")
    volume = work["Volume"].astype("float64")
    vol_ma5 = volume.rolling(5).mean()
    vol_ma20 = volume.rolling(20).mean()

    prev_close = float(close.iloc[-2])
    last_close = float(close.iloc[-1])
    last_vol = float(volume.iloc[-1])
    avg_vol20 = float(vol_ma20.iloc[-1])

    price_up = last_close > prev_close * PRICE_UP_RATIO
    price_down = last_close < prev_close * PRICE_DOWN_RATIO
    vol_up = last_vol > avg_vol20 * VOL_EXPAND_RATIO if avg_vol20 > 0 else False
    vol_down = last_vol < avg_vol20 * VOL_SHRINK_RATIO if avg_vol20 > 0 else False

    pattern, pattern_code = _classify_pattern(price_up, price_down, vol_up, vol_down)
    position, position_pct = _classify_position(close)

    vma5 = float(vol_ma5.iloc[-1]) if not np.isnan(vol_ma5.iloc[-1]) else None
    vma20 = avg_vol20 if avg_vol20 > 0 else None
    vol_ma_cross = "neutral"
    if vma5 and vma20:
        if vma5 > vma20 * 1.03:
            vol_ma_cross = "golden"
        elif vma5 < vma20 * 0.97:
            vol_ma_cross = "death"

    days_above = _count_days_above_vol_ma5(volume, vol_ma5)
    divergence = _detect_divergence(close, volume)
    price_change_pct = round((last_close / prev_close - 1) * 100, 2) if prev_close else None
    volume_vs_avg20 = round(last_vol / avg_vol20, 2) if avg_vol20 > 0 else None

    interpretation, tone, score = _interpret(
        pattern, position, divergence, days_above, vol_ma_cross
    )

    detail = f"{pattern} · {position}"
    if divergence:
        detail = f"{detail} · {divergence}"

    return {
        "status": "ok",
        "pattern": pattern,
        "patternCode": pattern_code,
        "position": position,
        "positionPct": position_pct,
        "priceChangePct": price_change_pct,
        "volumeVsAvg20": volume_vs_avg20,
        "volMa5": int(vma5) if vma5 else None,
        "volMa20": int(vma20) if vma20 else None,
        "volMaCross": vol_ma_cross,
        "daysAboveVolMa5": days_above,
        "divergence": divergence,
        "interpretation": interpretation,
        "tone": tone,
        "score": score,
        "detail": detail,
        "note": "以 20 日均量判斷量增縮；位置為近 60 日高低區間；連 3 日超 5 均量較具參考性",
    }
