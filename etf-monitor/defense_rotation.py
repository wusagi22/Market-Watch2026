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

LOOKBACK_CALENDAR_DAYS = 180
RS_WINDOW = 20  # trading days for relative strength
RATIO_SERIES_DAYS = 60  # trading days exported for charts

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


def _relative_strength(
    num: pd.Series,
    den: pd.Series,
    window: int = RS_WINDOW,
) -> dict[str, Any] | None:
    aligned = pd.concat([num.rename("num"), den.rename("den")], axis=1).dropna()
    if len(aligned) < window + 1:
        return None

    window_df = aligned.iloc[-(window + 1) :]
    num_ret = float(window_df["num"].iloc[-1] / window_df["num"].iloc[0] - 1)
    den_ret = float(window_df["den"].iloc[-1] / window_df["den"].iloc[0] - 1)
    rs = num_ret - den_ret
    ratio_now = float(window_df["num"].iloc[-1] / window_df["den"].iloc[-1])
    ratio_then = float(window_df["num"].iloc[0] / window_df["den"].iloc[0])
    ratio_chg = (ratio_now / ratio_then - 1) if ratio_then else None

    if rs > 0.01:
        signal = "避險偏強"
        tone = "hedge"
    elif rs < -0.01:
        signal = "風險偏好"
        tone = "risk_on"
    else:
        signal = "中性"
        tone = "neutral"

    return {
        "numReturn": round(num_ret, 4),
        "denReturn": round(den_ret, 4),
        "rsSpread": round(rs, 4),
        "ratioChange": round(ratio_chg, 4) if ratio_chg is not None else None,
        "signal": signal,
        "tone": tone,
        "windowDays": window,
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

    if rs > 0.01:
        tone = "hedge"
    elif rs < -0.01:
        tone = "risk_on"
    else:
        tone = "neutral"

    return {
        "return20d": round(sym_ret, 4),
        "spyReturn20d": round(spy_ret, 4),
        "rsSpread": round(rs, 4),
        "tone": tone,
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
        if item.get("metrics") and item["metrics"].get("tone") == "hedge"
    )
    if hedge_count >= 3:
        regime = "避險情緒偏強"
    elif hedge_count == 0:
        regime = "風險偏好偏強"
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

    return {
        "version": 2,
        "updatedAt": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "spy": {
            "price": round(float(spy_close.iloc[-1]), 2) if len(spy_close) else None,
            "drawdownFromHigh": round(drawdown, 4) if drawdown is not None else None,
            "drawdownPct": f"-{drawdown * 100:.1f}%" if drawdown is not None else None,
            "activeScenarioId": active,
        },
        "regime": regime,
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
