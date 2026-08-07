# ============================================================
# volume_profile.py — 日 K 近似 Volume Profile（POC / VAH / VAL）
# ============================================================

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

VALUE_AREA_PCT = 0.70
DEFAULT_BINS = 48

# 多重時間框架（交易日近似）
VP_WINDOWS: dict[str, int] = {
    "1m": 21,
    "3m": 63,
    "1y": 252,
}


def _build_profile(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    volume: pd.Series,
    n_bins: int = DEFAULT_BINS,
) -> tuple[np.ndarray, np.ndarray] | tuple[None, None]:
    """將每日高低區間內的成交量均勻分配到價格 bin。"""
    if len(close) < 5:
        return None, None
    hi = float(high.max())
    lo = float(low.min())
    if not np.isfinite(hi) or not np.isfinite(lo) or hi <= lo:
        return None, None

    edges = np.linspace(lo, hi, n_bins + 1)
    centers = (edges[:-1] + edges[1:]) / 2.0
    hist = np.zeros(n_bins, dtype=float)

    for i in range(len(close)):
        day_lo = float(low.iloc[i])
        day_hi = float(high.iloc[i])
        vol = float(volume.iloc[i])
        if vol <= 0 or day_hi < day_lo:
            continue
        # 落在當日區間內的 bin
        mask = (centers >= day_lo) & (centers <= day_hi)
        if not mask.any():
            # 退回最接近收盤價的 bin
            idx = int(np.clip(np.searchsorted(edges, float(close.iloc[i])) - 1, 0, n_bins - 1))
            hist[idx] += vol
            continue
        hist[mask] += vol / float(mask.sum())

    if hist.sum() <= 0:
        return None, None
    return centers, hist


def _value_area(
    centers: np.ndarray, hist: np.ndarray
) -> tuple[float, float, float]:
    """回傳 (poc, vah, val)。"""
    poc_idx = int(np.argmax(hist))
    poc = float(centers[poc_idx])
    target = float(hist.sum()) * VALUE_AREA_PCT
    selected = {poc_idx}
    accumulated = float(hist[poc_idx])
    lo_i = hi_i = poc_idx

    while accumulated < target and (lo_i > 0 or hi_i < len(hist) - 1):
        left = float(hist[lo_i - 1]) if lo_i > 0 else -1.0
        right = float(hist[hi_i + 1]) if hi_i < len(hist) - 1 else -1.0
        if right >= left and hi_i < len(hist) - 1:
            hi_i += 1
            selected.add(hi_i)
            accumulated += float(hist[hi_i])
        elif lo_i > 0:
            lo_i -= 1
            selected.add(lo_i)
            accumulated += float(hist[lo_i])
        else:
            break

    vah = float(centers[max(selected)])
    val = float(centers[min(selected)])
    return poc, vah, val


def compute_volume_profile(
    daily: pd.DataFrame, window: int, label: str
) -> dict[str, Any]:
    if daily is None or daily.empty:
        return {"status": "unavailable", "window": label}
    need = ["High", "Low", "Close", "Volume"]
    if any(c not in daily.columns for c in need):
        return {"status": "unavailable", "window": label, "note": "缺少 OHLC/Volume"}

    work = daily.tail(window)
    if len(work) < 10:
        return {"status": "unavailable", "window": label, "note": "樣本不足"}

    centers, hist = _build_profile(
        work["High"], work["Low"], work["Close"], work["Volume"]
    )
    if centers is None or hist is None:
        return {"status": "unavailable", "window": label}

    poc, vah, val = _value_area(centers, hist)
    last = float(work["Close"].iloc[-1])
    dist_poc_pct = (last / poc - 1) * 100 if poc else None

    if last > vah:
        zone = "above_vah"
        zone_label = "VAH 之上（偏貴）"
    elif last < val:
        zone = "below_val"
        zone_label = "VAL 之下（偏便宜）"
    elif abs(last - poc) / poc <= 0.01:
        zone = "at_poc"
        zone_label = "POC 附近（公允價值）"
    elif last >= poc:
        zone = "poc_to_vah"
        zone_label = "POC～VAH"
    else:
        zone = "val_to_poc"
        zone_label = "VAL～POC"

    return {
        "status": "ok",
        "window": label,
        "bars": len(work),
        "poc": round(poc, 2),
        "vah": round(vah, 2),
        "val": round(val, 2),
        "last": round(last, 2),
        "distPocPct": round(dist_poc_pct, 2) if dist_poc_pct is not None else None,
        "zone": zone,
        "zoneLabel": zone_label,
        "note": "日 K 近似 VP（非 tick）；POC=最大成交量價位，VA≈70% 成交量區間",
    }


def analyze_multi_tf_volume_profile(daily: pd.DataFrame) -> dict[str, Any]:
    """近 1 個月 / 3 個月 / 1 年 Volume Profile，並標示 POC 匯聚與補倉建議。"""
    profiles: dict[str, Any] = {}
    for key, bars in VP_WINDOWS.items():
        profiles[key] = compute_volume_profile(daily, bars, key)

    ok = [profiles[k] for k in ("1m", "3m", "1y") if profiles[k].get("status") == "ok"]
    if not ok:
        return {
            "status": "unavailable",
            "profiles": profiles,
            "note": "Volume Profile 資料不足",
        }

    last = float(ok[0]["last"])
    pocs = [p["poc"] for p in ok if p.get("poc") is not None]
    cluster = None
    if len(pocs) >= 2:
        span = max(pocs) - min(pocs)
        mid = sum(pocs) / len(pocs)
        # 相對中樞 3% 內視為匯聚
        if mid > 0 and span / mid <= 0.03:
            cluster = {
                "low": round(min(pocs), 2),
                "high": round(max(pocs), 2),
                "mid": round(mid, 2),
                "converged": True,
            }
        else:
            cluster = {
                "low": round(min(pocs), 2),
                "high": round(max(pocs), 2),
                "mid": round(mid, 2),
                "converged": False,
            }

    short = profiles.get("1m") or {}
    mid_p = profiles.get("3m") or {}
    long_p = profiles.get("1y") or {}

    # 52 週高低（用現有日線窗口）
    hi_52 = float(daily["High"].tail(252).max()) if len(daily) >= 20 else float(daily["High"].max())
    lo_52 = float(daily["Low"].tail(252).min()) if len(daily) >= 20 else float(daily["Low"].min())
    near_high = last >= hi_52 * 0.98

    refill: list[dict[str, Any]] = []
    if short.get("status") == "ok":
        refill.append(
            {
                "level": short["poc"],
                "label": "短期 POC（1M）第一批觀察",
                "priority": 1,
            }
        )
        refill.append(
            {
                "level": short["val"],
                "label": "短期 VAL 第二批加碼區",
                "priority": 2,
            }
        )
    if mid_p.get("status") == "ok" and (
        not short.get("poc") or abs(mid_p["poc"] - short["poc"]) / short["poc"] > 0.01
    ):
        refill.append(
            {
                "level": mid_p["poc"],
                "label": "3M POC 價值支撐",
                "priority": 2,
            }
        )
    if cluster and cluster.get("converged"):
        refill.append(
            {
                "level": cluster["mid"],
                "label": "多週期 POC 匯聚區（高信賴）",
                "priority": 1,
            }
        )

    if near_high:
        advice = (
            f"現價 {last:.2f} 接近 52 週高 {hi_52:.2f}，非補倉甜蜜點；"
            f"宜等回測短期 POC（{short.get('poc', '—')}）並出現價跌量縮再分批。"
        )
        tone = "warn"
    elif short.get("zone") == "at_poc":
        advice = "現價貼近短期 POC，可視為第一批小量補倉觀察點（需量縮止跌確認）。"
        tone = "bull"
    elif short.get("zone") == "below_val":
        advice = "現價低於短期 VAL，偏極端便宜；等量能止跌後再補，避免追跌。"
        tone = "warn"
    elif short.get("zone") == "above_vah":
        advice = "現價在 VAH 之上偏貴，觀望為主，等回落 POC／VAL。"
        tone = "neutral"
    else:
        advice = "依分批表：POC 附近第一批，VAL 附近第二批；跌破 VAL 爆量則暫緩。"
        tone = "neutral"

    return {
        "status": "ok",
        "last": round(last, 2),
        "high52w": round(hi_52, 2),
        "low52w": round(lo_52, 2),
        "near52wHigh": near_high,
        "profiles": profiles,
        "pocCluster": cluster,
        "refillLevels": refill,
        "advice": advice,
        "tone": tone,
        "note": "日 K 近似 Volume Profile；ETF 參考力道弱於個股，請搭配大盤與價量",
    }
