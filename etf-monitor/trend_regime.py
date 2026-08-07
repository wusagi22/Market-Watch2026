# ============================================================
# trend_regime.py — 多時間框架趨勢政權 + 轉折預警 + 動態執行
#
# 原則：不「空手避險」。Bull 滿倉 / Transition 半倉 / Bear ~25% 曝險。
# ============================================================

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from strategy_params import MA_WINDOW, calc_rsi

# 倉位地板：永遠不全空
EXPOSURE = {
    "bull": {"equityPct": 1.00, "coreWeight": 0.75, "satWeight": 0.25, "defenseWeight": 0.00},
    "transition": {"equityPct": 0.50, "coreWeight": 0.40, "satWeight": 0.10, "defenseWeight": 0.50},
    "bear": {"equityPct": 0.25, "coreWeight": 0.25, "satWeight": 0.00, "defenseWeight": 0.75},
    "unknown": {"equityPct": 0.60, "coreWeight": 0.60, "satWeight": 0.20, "defenseWeight": 0.20},
}

# 停損倍數（相對 v7.3 ATR mult）：多頭放寬、轉折/空頭收緊
STOP_MULT = {"bull": 1.25, "transition": 0.75, "bear": 0.60, "unknown": 1.0}

WEEKLY_MA_FAST = 10
WEEKLY_MA_SLOW = 40
VIX_ELEVATED = 20.0
VIX_SPIKE = 25.0
WARNING_TRANSITION_SCORE = 2  # ≥2 條預警 → 至少升為 transition


def _safe_float(value: Any) -> float | None:
    try:
        if value is None or (isinstance(value, float) and np.isnan(value)):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def resample_weekly(daily: pd.DataFrame) -> pd.DataFrame:
    """日線 → 週線（週五）。"""
    if daily.empty:
        return pd.DataFrame()
    cols = [c for c in ("Open", "High", "Low", "Close") if c in daily.columns]
    if "Close" not in cols:
        return pd.DataFrame()
    agg = {"Open": "first", "High": "max", "Low": "min", "Close": "last"}
    use = {k: agg[k] for k in cols}
    weekly = daily[cols].resample("W-FRI").agg(use).dropna()
    return weekly.astype("float64")


def classify_weekly_trend(weekly: pd.DataFrame) -> dict[str, Any]:
    """
    週線大方向：快線(10) / 慢線(40) 與收盤相對位置。
    up / down / neutral
    """
    if weekly.empty or len(weekly) < WEEKLY_MA_SLOW:
        return {
            "direction": "neutral",
            "label": "週線資料不足",
            "close": None,
            "maFast": None,
            "maSlow": None,
            "aboveFast": None,
            "aboveSlow": None,
        }

    close = weekly["Close"]
    ma_fast = close.rolling(WEEKLY_MA_FAST).mean()
    ma_slow = close.rolling(WEEKLY_MA_SLOW).mean()
    c = float(close.iloc[-1])
    f = float(ma_fast.iloc[-1])
    s = float(ma_slow.iloc[-1])
    above_fast = c > f
    above_slow = c > s
    slope_slow = float(ma_slow.iloc[-1] - ma_slow.iloc[-4]) if len(ma_slow) >= 4 else 0.0

    if above_slow and above_fast and slope_slow >= 0:
        direction, label = "up", "週線多頭（大方向向上）"
    elif (not above_slow) and (not above_fast) and slope_slow <= 0:
        direction, label = "down", "週線空頭（大方向向下）"
    else:
        direction, label = "neutral", "週線糾結／換手"

    return {
        "direction": direction,
        "label": label,
        "close": round(c, 2),
        "maFast": round(f, 2),
        "maSlow": round(s, 2),
        "aboveFast": above_fast,
        "aboveSlow": above_slow,
        "slowSlope": round(slope_slow, 3),
    }


def detect_momentum_divergence(
    close: pd.Series,
    lookback: int = 60,
) -> dict[str, Any]:
    """
    簡化動能背離：近 lookback 內
    - 價格創新高但 RSI 未創新高 → 看跌背離
    - 價格創新低但 RSI 未創新低 → 看漲背離
    """
    if len(close) < lookback + 5:
        return {
            "status": "insufficient",
            "bearish": False,
            "bullish": False,
            "label": "背離樣本不足",
            "score": 0,
        }

    window = close.iloc[-(lookback + 1) :]
    rsi = calc_rsi(window)
    price = window
    if len(rsi.dropna()) < 20:
        return {
            "status": "insufficient",
            "bearish": False,
            "bullish": False,
            "label": "RSI 不足",
            "score": 0,
        }

    # 切成前後兩半找 swing
    mid = len(price) // 2
    p1, p2 = price.iloc[:mid], price.iloc[mid:]
    r1, r2 = rsi.iloc[:mid], rsi.iloc[mid:]

    p_hi_1, p_hi_2 = float(p1.max()), float(p2.max())
    p_lo_1, p_lo_2 = float(p1.min()), float(p2.min())
    r_hi_1 = float(r1.max()) if r1.notna().any() else np.nan
    r_hi_2 = float(r2.max()) if r2.notna().any() else np.nan
    r_lo_1 = float(r1.min()) if r1.notna().any() else np.nan
    r_lo_2 = float(r2.min()) if r2.notna().any() else np.nan

    bearish = (
        p_hi_2 > p_hi_1 * 1.001
        and not np.isnan(r_hi_1)
        and not np.isnan(r_hi_2)
        and r_hi_2 < r_hi_1 - 1.0
    )
    bullish = (
        p_lo_2 < p_lo_1 * 0.999
        and not np.isnan(r_lo_1)
        and not np.isnan(r_lo_2)
        and r_lo_2 > r_lo_1 + 1.0
    )

    if bearish and not bullish:
        label, score = "看跌動能背離（價高 RSI 未確認）", 2
    elif bullish and not bearish:
        label, score = "看漲動能背離（價低 RSI 未確認）", 1
    elif bearish and bullish:
        label, score = "背離訊號混雜", 1
    else:
        label, score = "無明顯動能背離", 0

    return {
        "status": "ok",
        "bearish": bool(bearish),
        "bullish": bool(bullish),
        "label": label,
        "score": score,
        "rsiLast": round(float(rsi.iloc[-1]), 1) if not np.isnan(rsi.iloc[-1]) else None,
    }


def vix_warning(vix_level: float | None, vix_series: pd.Series | None = None) -> dict[str, Any]:
    """VIX 水位與短期斜率預警。"""
    if vix_level is None:
        return {
            "status": "unavailable",
            "elevated": False,
            "spike": False,
            "rising": False,
            "label": "VIX 資料不足",
            "score": 0,
            "level": None,
        }

    rising = False
    if vix_series is not None and len(vix_series) >= 6:
        try:
            rising = float(vix_series.iloc[-1]) > float(vix_series.iloc[-6]) + 1.5
        except (TypeError, ValueError, IndexError):
            rising = False

    spike = vix_level >= VIX_SPIKE
    elevated = vix_level >= VIX_ELEVATED
    if spike:
        label, score = f"VIX 恐慌區 {vix_level:.1f}", 2
    elif elevated and rising:
        label, score = f"VIX 偏高且上升 {vix_level:.1f}", 2
    elif elevated:
        label, score = f"VIX 偏高 {vix_level:.1f}", 1
    elif rising:
        label, score = f"VIX 低檔上升中 {vix_level:.1f}", 1
    else:
        label, score = f"VIX 平靜 {vix_level:.1f}", 0

    return {
        "status": "ok",
        "elevated": elevated,
        "spike": spike,
        "rising": rising,
        "label": label,
        "score": score,
        "level": round(vix_level, 2),
    }


def defense_rotation_warning(
    defense_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    借用 defense_rotation RS Z-score：避險情緒偏強 → 轉折／空頭預警。
    優先使用傳入的報告（或既有 JSON），避免重複抓行情。
    """
    report = defense_report
    if report is None:
        try:
            from pathlib import Path
            import json

            path = (
                Path(__file__).parent.parent
                / "docs"
                / "reports"
                / "defense-rotation.json"
            )
            if path.exists():
                report = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            print(f"⚠️ 讀取 defense-rotation.json 失敗：{exc}")
            report = None

    if not report:
        return {
            "status": "unavailable",
            "label": "防禦輪動預警暫不可用",
            "score": 0,
            "hedgeSignals": 0,
            "riskOnSignals": 0,
            "details": [],
            "defenseRegime": None,
        }

    try:
        regime_txt = str(report.get("regime") or "")
        hedge = 0
        risk = 0
        details: list[str] = []
        for item in report.get("relativeStrength") or []:
            m = item.get("metrics") or {}
            tone = m.get("tone")
            sig = m.get("significance")
            if tone == "hedge" and sig in ("mild", "strong"):
                hedge += 1
                details.append(f"{item.get('label')}: {m.get('signal')}")
            elif tone == "risk_on" and sig in ("mild", "strong"):
                risk += 1

        if "避險" in regime_txt or hedge >= 2:
            score = 2 if hedge >= 2 or "偏強" in regime_txt else 1
            label = f"防禦輪動偏強（{regime_txt}）"
        elif risk >= 2:
            score = 0
            label = f"風險偏好偏強（{regime_txt}）"
        else:
            score = 0
            label = f"防禦輪動中性（{regime_txt or '—'}）"

        return {
            "status": "ok",
            "label": label,
            "score": score,
            "hedgeSignals": hedge,
            "riskOnSignals": risk,
            "details": details[:4],
            "defenseRegime": regime_txt,
        }
    except Exception as exc:
        print(f"⚠️ 防禦輪動預警略過：{exc}")
        return {
            "status": "unavailable",
            "label": "防禦輪動預警暫不可用",
            "score": 0,
            "hedgeSignals": 0,
            "riskOnSignals": 0,
            "details": [],
            "defenseRegime": None,
        }


def classify_daily_regime(
    weekly: dict[str, Any],
    daily: pd.DataFrame,
    warning_score: int,
) -> dict[str, Any]:
    """
    日線政權：Bull / Transition / Bear
    結合週線方向、日線 vs MA200、轉折預警分數。
    """
    if daily.empty or "Close" not in daily.columns or len(daily) < MA_WINDOW:
        return {
            "state": "unknown",
            "label": "日線資料不足",
            "aboveMa200": None,
            "ma200": None,
            "close": None,
        }

    close = daily["Close"]
    ma = close.rolling(MA_WINDOW).mean()
    c = float(close.iloc[-1])
    m = float(ma.iloc[-1])
    above = c > m
    wdir = weekly.get("direction") or "neutral"

    if warning_score >= WARNING_TRANSITION_SCORE and wdir == "up" and above:
        state, label = "transition", "轉折期（多頭中出現預警）"
    elif wdir == "up" and above and warning_score < WARNING_TRANSITION_SCORE:
        state, label = "bull", "多頭政權（週線↑ · 日線站上 MA200）"
    elif wdir == "down" and not above:
        state, label = "bear", "空頭政權（週線↓ · 日線跌破 MA200）"
    elif wdir == "down" and above:
        state, label = "transition", "轉折期（週線空 · 日線仍在均線上）"
    elif wdir == "up" and not above:
        state, label = "transition", "轉折期（週線多 · 日線跌破均線）"
    elif warning_score >= WARNING_TRANSITION_SCORE:
        state, label = "transition", "轉折期（預警升溫）"
    elif above:
        state, label = "bull", "偏多（日線站上 MA200）"
    else:
        state, label = "bear", "偏空（日線跌破 MA200）"

    return {
        "state": state,
        "label": label,
        "aboveMa200": above,
        "ma200": round(m, 2),
        "close": round(c, 2),
        "distMa200Pct": round((c / m - 1) * 100, 2),
    }


def execution_plan(state: str) -> dict[str, Any]:
    """動態執行：倉位% × 停損倍數 × 進場邏輯。永不 0% 曝險。"""
    weights = EXPOSURE.get(state, EXPOSURE["unknown"])
    stop_mult = STOP_MULT.get(state, 1.0)

    if state == "bull":
        entry_mode = "trend_pullback"
        entry_note = "滿倉進攻：回檔買／趨勢追蹤；寬停損讓利潤奔跑"
        allow_offense = True
        allow_defense_sat = True
        quality_only = False
    elif state == "transition":
        entry_mode = "high_quality_only"
        entry_note = "減半曝險：只留高品質藍燈；收緊停損；防禦袖套加大"
        allow_offense = False
        allow_defense_sat = True
        quality_only = True
    elif state == "bear":
        entry_mode = "defensive_only"
        entry_note = "降至 ~25% 權益曝險：避開接飛刀；衛星改防禦／短債"
        allow_offense = False
        allow_defense_sat = True
        quality_only = True
    else:
        entry_mode = "neutral"
        entry_note = "資料不足：沿用偏中性配置"
        allow_offense = True
        allow_defense_sat = True
        quality_only = False

    return {
        **weights,
        "stopMult": stop_mult,
        "entryMode": entry_mode,
        "entryNote": entry_note,
        "allowOffense": allow_offense,
        "allowDefenseSat": allow_defense_sat,
        "qualityOnly": quality_only,
        "neverFlat": True,
        "floorNote": "最低權益曝險 25%（Bear）；Transition 50%；Bull 100% — 不空手",
    }


def build_transition_warnings(
    daily: pd.DataFrame,
    vix_level: float | None,
    vix_series: pd.Series | None = None,
    defense_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    close = daily["Close"] if not daily.empty and "Close" in daily.columns else pd.Series(dtype=float)
    mom = detect_momentum_divergence(close)
    vix_w = vix_warning(vix_level, vix_series)
    defense_w = defense_rotation_warning(defense_report)

    items = [
        {"id": "momentumDivergence", **mom},
        {"id": "vix", **vix_w},
        {"id": "defenseRotation", **defense_w},
    ]
    total = int(sum(int(i.get("score") or 0) for i in items))
    active = [i for i in items if int(i.get("score") or 0) > 0]

    if total >= 4:
        severity, severity_label = "high", "轉折預警偏高"
    elif total >= 2:
        severity, severity_label = "medium", "轉折預警中等"
    elif total >= 1:
        severity, severity_label = "low", "輕度預警"
    else:
        severity, severity_label = "none", "無明顯轉折預警"

    return {
        "score": total,
        "severity": severity,
        "label": severity_label,
        "items": items,
        "activeCount": len(active),
    }


def build_trend_regime(
    daily: pd.DataFrame,
    vix_level: float | None = None,
    vix_series: pd.Series | None = None,
    defense_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    完整模組輸出：
      週線趨勢 → 日線政權 → 轉折預警 → 動態執行計畫
    """
    weekly_df = resample_weekly(daily)
    weekly = classify_weekly_trend(weekly_df)
    warnings = build_transition_warnings(
        daily, vix_level, vix_series, defense_report=defense_report
    )
    daily_regime = classify_daily_regime(weekly, daily, int(warnings["score"]))
    state = str(daily_regime.get("state") or "unknown")
    plan = execution_plan(state)

    exit_rule = {
        "bull": "寬 ATR 停損讓利奔跑；衛星可用回檔／藍燈加碼",
        "transition": "收緊 ATR×0.75；只做高品質藍燈；其餘轉防禦袖套",
        "bear": "嚴格風控：權益≤25%；禁止進攻接飛刀；防禦／短債為主",
        "unknown": "紅燈賣出 / ATR 移動停損 / 時間停損",
    }.get(state, "紅燈賣出 / ATR 移動停損 / 時間停損")

    return {
        "state": state,
        "label": daily_regime.get("label") or state,
        "aboveMa200": daily_regime.get("aboveMa200"),
        "vix": round(vix_level, 2) if vix_level is not None else None,
        "exitRule": exit_rule,
        "weekly": weekly,
        "daily": daily_regime,
        "warnings": warnings,
        "execution": plan,
        "pipeline": [
            "週線趨勢 (大方向)",
            "日線政權 (Bull / Transition / Bear)",
            "轉折預警 (動能背離 + VIX + 防禦輪動)",
            "動態執行 (倉位% × 停損倍數 × 進場邏輯)",
        ],
    }
