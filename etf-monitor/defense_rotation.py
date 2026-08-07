# ============================================================
# defense_rotation.py — S&P 500 下跌策略與避險相對強度
# ============================================================

from __future__ import annotations

import datetime
import json
from pathlib import Path
from typing import Any

import pandas as pd
import yfinance as yf

# 400 日曆天 ≈ 260+ 交易日，撐住 RS_WINDOW(20) + Z_LOOKBACK(120)
LOOKBACK_CALENDAR_DAYS = 400
RS_WINDOW = 20  # trading days for relative strength
RATIO_SERIES_DAYS = 60  # trading days exported for charts
Z_LOOKBACK = 120  # RS 價差歷史分布（約半年交易日）
Z_HISTORY_EXPORT = 60  # recent Z path for UI sparkline
Z_MIN_SAMPLES = 30  # 低於此則退回固定 ±1% 門檻

SCENARIOS: list[dict[str, Any]] = [
    {
        "id": "cyclical_pullback",
        "title": "週期性回調",
        "drawdown_range": "-5% ~ -15%",
        "condition": "景氣仍佳",
        "min_dd": 0.05,
        "max_dd": 0.20,
        "flows": ["XLU", "XLP", "SCHD", "USMV"],
        "flow_note": "防禦輪動",
    },
    {
        "id": "systemic_crash",
        "title": "系統性股災",
        "drawdown_range": "-20% 以上",
        "condition": "經濟衰退",
        "min_dd": 0.20,
        "max_dd": None,
        "flows": ["TLT", "GLD", "BIL", "SH"],
        "flow_note": "債券+黃金+現金+做空",
    },
    {
        "id": "stock_bond_selloff",
        "title": "股債雙殺",
        "drawdown_range": "升息環境（如 2022）",
        "condition": "股債同步承壓",
        "min_dd": None,
        "max_dd": None,
        "flows": ["SGOV", "BIL", "GLD", "XLU"],
        "flow_note": "短債+黃金+公用事業",
        "manual": True,
    },
]

RS_PAIRS: list[dict[str, str]] = [
    {
        "id": "xlu_spy",
        "numerator": "XLU",
        "denominator": "SPY",
        "label": "XLU / SPY",
        "meaning": "公用事業相對大盤走強 = 避險情緒升溫",
    },
    {
        "id": "tlt_spy",
        "numerator": "TLT",
        "denominator": "SPY",
        "label": "TLT / SPY",
        "meaning": "長債相對大盤走強 = 資金湧入債市",
    },
    {
        "id": "gld_spy",
        "numerator": "GLD",
        "denominator": "SPY",
        "label": "GLD / SPY",
        "meaning": "黃金相對大盤走強 = 極端恐慌或地緣風險",
    },
    {
        "id": "sh_spy",
        "numerator": "SH",
        "denominator": "SPY",
        "label": "SH / SPY",
        "meaning": "做空 ETF 相對走強 / 量增 = 避險對沖需求",
    },
]

PAGES_REPORT_PATH = (
    Path(__file__).parent.parent / "docs" / "reports" / "defense-rotation.json"
)


def _fetch_history(symbol: str, days: int) -> pd.DataFrame:
    end = datetime.date.today()
    start = end - datetime.timedelta(days=days)
    try:
        df = yf.Ticker(symbol).history(start=str(start), end=str(end))
    except Exception as exc:
        print(f"⚠️ 無法抓取 {symbol}：{exc}")
        return pd.DataFrame()

    if df.empty:
        return pd.DataFrame()
    cols = [c for c in ("Close", "Volume") if c in df.columns]
    return df[cols].dropna()


def _spy_drawdown(spy_close: pd.Series) -> float | None:
    if spy_close.empty:
        return None
    peak = float(spy_close.max())
    latest = float(spy_close.iloc[-1])
    if peak <= 0:
        return None
    return (peak - latest) / peak


def _classify_scenario(drawdown: float | None) -> str | None:
    if drawdown is None:
        return None
    if drawdown >= 0.20:
        return "systemic_crash"
    if drawdown >= 0.05:
        return "cyclical_pullback"
    return None


def _rolling_rs_spreads(
    num: pd.Series,
    den: pd.Series,
    window: int = RS_WINDOW,
) -> pd.Series:
    """每日計算一次 window 日 RS 價差（num 報酬 − den 報酬）。"""
    aligned = pd.concat([num.rename("num"), den.rename("den")], axis=1).dropna()
    if len(aligned) < window + 1:
        return pd.Series(dtype=float)
    num_ret = aligned["num"].pct_change(window)
    den_ret = aligned["den"].pct_change(window)
    return (num_ret - den_ret).dropna()


def _zscore_from_spreads(
    spreads: pd.Series,
    lookback: int = Z_LOOKBACK,
) -> dict[str, Any] | None:
    """
    用最近 lookback 筆 RS 價差建立滾動分佈，回傳目前值的 Z-score。
    |Z|<1 正常；1≤|Z|<2 輕度；|Z|≥2 顯著。
    """
    if len(spreads) < Z_MIN_SAMPLES:
        return None

    hist = spreads.iloc[-lookback:] if len(spreads) >= lookback else spreads
    current = float(hist.iloc[-1])
    mean = float(hist.mean())
    std = float(hist.std(ddof=1))
    sample_n = int(len(hist))

    if std == 0 or pd.isna(std):
        z_score = 0.0
        label = "無波動"
        tone = "neutral"
        significance = "none"
    else:
        z_score = (current - mean) / std
        abs_z = abs(z_score)
        if abs_z >= 2:
            if z_score > 0:
                label, tone, significance = "顯著避險", "hedge", "strong"
            else:
                label, tone, significance = "顯著風險偏好", "risk_on", "strong"
        elif abs_z >= 1:
            if z_score > 0:
                label, tone, significance = "輕度避險", "hedge", "mild"
            else:
                label, tone, significance = "輕度風險偏好", "risk_on", "mild"
        else:
            label, tone, significance = "中性(正常波動)", "neutral", "normal"

    # 滾動 Z 路徑（每點相對同一 lookback 末端視窗會太重；改為 expand 最近 lookback 內逐日 Z）
    z_path: list[dict[str, Any]] = []
    if len(hist) >= Z_MIN_SAMPLES and std > 0:
        # 用固定視窗 hist 的 mean/std 標註近期路徑，避免每點重算過重
        tail = hist.iloc[-Z_HISTORY_EXPORT:] if len(hist) >= Z_HISTORY_EXPORT else hist
        for idx, value in tail.items():
            date_str = (
                idx.strftime("%Y-%m-%d") if hasattr(idx, "strftime") else str(idx)[:10]
            )
            z_path.append(
                {
                    "date": date_str,
                    "spread": round(float(value), 4),
                    "zScore": round((float(value) - mean) / std, 2),
                }
            )

    return {
        "zScore": round(z_score, 2),
        "mean": round(mean, 4),
        "stdDev": round(std, 4),
        "sampleSize": sample_n,
        "lookbackDays": lookback,
        "label": label,
        "tone": tone,
        "significance": significance,
        "thresholds": {"mild": 1.0, "strong": 2.0},
        "history": z_path,
    }


def _fixed_threshold_signal(rs_spread: float) -> tuple[str, str]:
    """舊版固定 ±1% 門檻，保留以便比對。"""
    if rs_spread > 0.01:
        return "避險偏強", "hedge"
    if rs_spread < -0.01:
        return "風險偏好", "risk_on"
    return "中性", "neutral"


def _relative_strength(
    num: pd.Series,
    den: pd.Series,
    window: int = RS_WINDOW,
) -> dict[str, Any] | None:
    spreads = _rolling_rs_spreads(num, den, window)
    if spreads.empty:
        return None

    current = float(spreads.iloc[-1])
    aligned = pd.concat([num.rename("num"), den.rename("den")], axis=1).dropna()
    window_df = aligned.iloc[-(window + 1) :]
    num_ret = float(window_df["num"].iloc[-1] / window_df["num"].iloc[0] - 1)
    den_ret = float(window_df["den"].iloc[-1] / window_df["den"].iloc[0] - 1)
    ratio_now = float(window_df["num"].iloc[-1] / window_df["den"].iloc[-1])
    ratio_then = float(window_df["num"].iloc[0] / window_df["den"].iloc[0])
    ratio_chg = (ratio_now / ratio_then - 1) if ratio_then else None

    fixed_signal, fixed_tone = _fixed_threshold_signal(current)
    z_meta = _zscore_from_spreads(spreads)

    if z_meta is None:
        zscore_block = {
            "zScore": None,
            "mean": None,
            "stdDev": None,
            "sampleSize": int(len(spreads)),
            "label": f"{fixed_signal}（樣本不足）",
            "tone": fixed_tone,
            "significance": "insufficient",
        }
        return {
            "numReturn": round(num_ret, 4),
            "denReturn": round(den_ret, 4),
            "rsSpread": round(current, 4),
            "ratioChange": round(ratio_chg, 4) if ratio_chg is not None else None,
            "signal": zscore_block["label"],
            "tone": fixed_tone,
            "windowDays": window,
            "fixedThresholdSignal": fixed_signal,
            "zscore": zscore_block,
            "zScore": None,
            "zMean": None,
            "zStdDev": None,
            "zSampleSize": len(spreads),
            "zLookback": Z_LOOKBACK,
            "significance": "insufficient",
            "zHistory": [],
            "thresholds": {"mild": 1.0, "strong": 2.0},
        }

    zscore_block = {
        "zScore": z_meta["zScore"],
        "mean": z_meta["mean"],
        "stdDev": z_meta["stdDev"],
        "sampleSize": z_meta["sampleSize"],
        "label": z_meta["label"],
        "tone": z_meta["tone"],
        "significance": z_meta["significance"],
    }
    return {
        "numReturn": round(num_ret, 4),
        "denReturn": round(den_ret, 4),
        "rsSpread": round(current, 4),
        "ratioChange": round(ratio_chg, 4) if ratio_chg is not None else None,
        "signal": z_meta["label"],
        "tone": z_meta["tone"],
        "windowDays": window,
        "fixedThresholdSignal": fixed_signal,
        "zscore": zscore_block,
        "zScore": z_meta["zScore"],
        "zMean": z_meta["mean"],
        "zStdDev": z_meta["stdDev"],
        "zSampleSize": z_meta["sampleSize"],
        "zLookback": z_meta["lookbackDays"],
        "significance": z_meta["significance"],
        "zHistory": z_meta["history"],
        "thresholds": z_meta["thresholds"],
    }


def _return_vs_spy(
    close: pd.Series,
    spy_close: pd.Series,
    window: int = RS_WINDOW,
) -> dict[str, Any] | None:
    aligned = pd.concat([close.rename("sym"), spy_close.rename("spy")], axis=1).dropna()
    if len(aligned) < window + 1:
        return None

    window_df = aligned.iloc[-(window + 1) :]
    sym_ret = float(window_df["sym"].iloc[-1] / window_df["sym"].iloc[0] - 1)
    spy_ret = float(window_df["spy"].iloc[-1] / window_df["spy"].iloc[0] - 1)
    rs = sym_ret - spy_ret
    fixed_signal, fixed_tone = _fixed_threshold_signal(rs)

    spreads = _rolling_rs_spreads(close, spy_close, window)
    z_meta = _zscore_from_spreads(spreads) if not spreads.empty else None
    if z_meta is None:
        zscore_block = {
            "zScore": None,
            "mean": None,
            "stdDev": None,
            "sampleSize": int(len(spreads)),
            "label": f"{fixed_signal}（樣本不足）",
            "tone": fixed_tone,
            "significance": "insufficient",
        }
        tone = fixed_tone
    else:
        zscore_block = {
            "zScore": z_meta["zScore"],
            "mean": z_meta["mean"],
            "stdDev": z_meta["stdDev"],
            "sampleSize": z_meta["sampleSize"],
            "label": z_meta["label"],
            "tone": z_meta["tone"],
            "significance": z_meta["significance"],
        }
        tone = z_meta["tone"]

    return {
        "return20d": round(sym_ret, 4),
        "spyReturn20d": round(spy_ret, 4),
        "rsSpread": round(rs, 4),
        "tone": tone,
        "fixedThresholdSignal": fixed_signal,
        "zscore": zscore_block,
    }


def _ratio_series(
    num: pd.Series,
    den: pd.Series,
    days: int = RATIO_SERIES_DAYS,
) -> list[dict[str, Any]] | None:
    aligned = pd.concat([num.rename("num"), den.rename("den")], axis=1).dropna()
    if len(aligned) < 2:
        return None

    window_df = aligned.iloc[-days:] if len(aligned) >= days else aligned
    ratio = window_df["num"] / window_df["den"]
    base = float(ratio.iloc[0])
    if base <= 0:
        return None

    out: list[dict[str, Any]] = []
    for idx, value in ratio.items():
        date_str = idx.strftime("%Y-%m-%d") if hasattr(idx, "strftime") else str(idx)[:10]
        out.append(
            {
                "date": date_str,
                "ratio": round(float(value), 6),
                "indexed": round(float(value / base * 100), 2),
            }
        )
    return out


def _volume_spike(volume: pd.Series, window: int = RS_WINDOW) -> dict[str, Any] | None:
    if len(volume) < window + 1:
        return None
    recent = float(volume.iloc[-1])
    avg = float(volume.iloc[-(window + 1) : -1].mean())
    if avg <= 0:
        return None
    multiple = recent / avg
    return {
        "latest": int(recent),
        "avg": int(avg),
        "multiple": round(multiple, 2),
        "spike": multiple >= 1.8,
    }


def build_defense_rotation_report() -> dict[str, Any]:
    """計算 SPY 回撤情境與避險相對強度。"""
    symbols = sorted(
        {
            "SPY",
            *[s for pair in RS_PAIRS for s in (pair["numerator"], pair["denominator"])],
            *[f for sc in SCENARIOS for f in sc["flows"]],
        }
    )
    histories: dict[str, pd.DataFrame] = {
        sym: _fetch_history(sym, LOOKBACK_CALENDAR_DAYS) for sym in symbols
    }

    spy = histories.get("SPY", pd.DataFrame())
    spy_close = spy["Close"] if not spy.empty and "Close" in spy else pd.Series(dtype=float)
    drawdown = _spy_drawdown(spy_close)
    active = _classify_scenario(drawdown)

    scenarios_out: list[dict[str, Any]] = []
    for sc in SCENARIOS:
        scenarios_out.append(
            {
                "id": sc["id"],
                "title": sc["title"],
                "drawdownRange": sc["drawdown_range"],
                "condition": sc["condition"],
                "flows": sc["flows"],
                "flowNote": sc["flow_note"],
                "manual": bool(sc.get("manual")),
                "active": sc["id"] == active,
            }
        )

    rs_out: list[dict[str, Any]] = []
    for pair in RS_PAIRS:
        num_df = histories.get(pair["numerator"], pd.DataFrame())
        den_df = histories.get(pair["denominator"], pd.DataFrame())
        if num_df.empty or den_df.empty:
            rs_out.append(
                {
                    **pair,
                    "status": "unavailable",
                    "metrics": None,
                    "volume": None,
                }
            )
            continue

        metrics = _relative_strength(num_df["Close"], den_df["Close"])
        volume = None
        if pair["numerator"] == "SH" and "Volume" in num_df.columns:
            volume = _volume_spike(num_df["Volume"])

        rs_out.append(
            {
                "id": pair["id"],
                "label": pair["label"],
                "numerator": pair["numerator"],
                "denominator": pair["denominator"],
                "meaning": pair["meaning"],
                "status": "ok" if metrics else "insufficient_data",
                "metrics": metrics,
                "volume": volume,
            }
        )

    hedge_count = sum(
        1
        for item in rs_out
        if item.get("metrics")
        and item["metrics"].get("tone") == "hedge"
        and item["metrics"].get("significance") in ("mild", "strong")
    )
    risk_count = sum(
        1
        for item in rs_out
        if item.get("metrics")
        and item["metrics"].get("tone") == "risk_on"
        and item["metrics"].get("significance") in ("mild", "strong")
    )
    strong_hedge = sum(
        1
        for item in rs_out
        if item.get("metrics") and item["metrics"].get("significance") == "strong"
        and item["metrics"].get("tone") == "hedge"
    )
    if strong_hedge >= 2 or hedge_count >= 3:
        regime = "避險情緒偏強"
    elif risk_count >= 3 and hedge_count == 0:
        regime = "風險偏好偏強"
    elif hedge_count == 0 and risk_count == 0:
        regime = "訊號中性（正常波動）"
    else:
        regime = "訊號分歧"

    flow_symbols: dict[str, list[str]] = {}
    for sc in SCENARIOS:
        for sym in sc["flows"]:
            flow_symbols.setdefault(sym, []).append(sc["id"])

    fund_flow_out: list[dict[str, Any]] = []
    for sym, scenario_ids in sorted(flow_symbols.items()):
        sym_df = histories.get(sym, pd.DataFrame())
        if sym_df.empty or spy.empty:
            fund_flow_out.append(
                {
                    "symbol": sym,
                    "scenarios": scenario_ids,
                    "status": "unavailable",
                    "metrics": None,
                }
            )
            continue

        metrics = _return_vs_spy(sym_df["Close"], spy_close)
        fund_flow_out.append(
            {
                "symbol": sym,
                "scenarios": scenario_ids,
                "status": "ok" if metrics else "insufficient_data",
                "metrics": metrics,
            }
        )

    ratio_series_out: dict[str, list[dict[str, Any]]] = {}
    for pair in RS_PAIRS:
        num_df = histories.get(pair["numerator"], pd.DataFrame())
        den_df = histories.get(pair["denominator"], pd.DataFrame())
        if num_df.empty or den_df.empty:
            continue
        series = _ratio_series(num_df["Close"], den_df["Close"])
        if series:
            ratio_series_out[pair["id"]] = series

    try:
        from spy_market_pulse import build_spy_market_pulse

        spy_pulse = build_spy_market_pulse()
    except Exception as exc:
        print(f"⚠️ SPY 盤面脈搏失敗：{exc}")
        spy_pulse = None

    return {
        "version": 4,
        "updatedAt": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "spy": {
            "price": round(float(spy_close.iloc[-1]), 2) if len(spy_close) else None,
            "drawdownFromHigh": round(drawdown, 4) if drawdown is not None else None,
            "drawdownPct": f"-{drawdown * 100:.1f}%" if drawdown is not None else None,
            "activeScenarioId": active,
        },
        "regime": regime,
        "spyPulse": spy_pulse,
        "zScoreGuide": {
            "lookback": Z_LOOKBACK,
            "rsWindow": RS_WINDOW,
            "mild": 1.0,
            "strong": 2.0,
            "note": "Z = (目前RS價差 − 近120日均值) / 標準差；|Z|≥2 約為 5% 尾端顯著訊號",
        },
        "scenarios": scenarios_out,
        "relativeStrength": rs_out,
        "fundFlowComparison": fund_flow_out,
        "ratioSeries": ratio_series_out,
    }


def write_defense_rotation_json(report: dict[str, Any] | None = None) -> Path:
    """寫入 docs/reports/defense-rotation.json。"""
    payload = report or build_defense_rotation_report()
    PAGES_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    PAGES_REPORT_PATH.write_text(
        f"{json.dumps(payload, ensure_ascii=False, indent=2)}\n",
        encoding="utf-8",
    )
    print(f"📄 {PAGES_REPORT_PATH.relative_to(Path(__file__).parent.parent)} 已更新")
    return PAGES_REPORT_PATH
