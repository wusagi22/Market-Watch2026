"""Unit tests for tw_analytics.py indicator and analysis logic."""
import numpy as np
import pandas as pd

import tw_analytics as ta


def frame(close, vol=1_000_000):
    idx = pd.bdate_range("2025-01-01", periods=len(close))
    c = pd.Series(close, index=idx, dtype=float)
    return pd.DataFrame({"open": c * 0.998, "high": c * 1.005, "low": c * 0.995, "close": c, "volume": vol}, index=idx)


def test_rsi_bounds_and_extremes():
    up = frame(np.linspace(100, 200, 120))
    dn = frame(np.linspace(200, 100, 120))
    assert ta.rsi(up["close"], 6).iloc[-1] > 95
    assert ta.rsi(dn["close"], 6).iloc[-1] < 5


def test_trend_readings():
    ind = ta.indicators(frame(np.linspace(100, 200, 260)))
    assert ind["ma_alignment"] == "多頭排列"
    labels = {r["name"]: r["label"] for r in ind["readings"]}
    assert labels["RSI(6)"] == "超買" and labels["PSY"] == "超買"
    ind = ta.indicators(frame(np.linspace(200, 100, 260)))
    assert ind["ma_alignment"] == "空頭排列"


def test_top_divergence():
    # 先大漲，再緩慢創新高（動能變弱）→ MACD 頂背離
    a = np.linspace(100, 150, 50)
    b = np.linspace(150, 140, 20)
    c = np.linspace(140, 152, 30)
    ind = ta.indicators(frame(np.concatenate([np.full(60, 100.0), a, b, c])))
    assert ind["macd"]["divergence"] == "頂背離"


def test_cost_distribution():
    df = frame(np.concatenate([np.full(60, 100.0), np.full(60, 120.0)]))
    cd = ta.cost_distribution(df)
    assert 45 <= cd["profit_ratio_pct"] <= 100
    assert 100 <= cd["avg_cost"] <= 120
    assert abs(sum(x["v"] for x in cd["profile"]) - 100) < 0.5


def test_weekly_monthly_resample():
    df = frame(np.linspace(100, 200, 400))
    k = ta.kline_sets(df)
    w = k["weekly"][-2]
    assert w["h"] >= max(w["o"], w["c"]) and w["l"] <= min(w["o"], w["c"])
    assert len(k["monthly"]) <= 48


def test_adr_premium():
    idx = pd.bdate_range("2026-01-01", periods=60)
    tw = pd.Series(1000.0, index=idx)
    adr = pd.Series(170.0, index=idx)
    fx = pd.Series(31.0, index=idx)
    out = ta.adr_premium(tw, adr, fx, 5)
    assert abs(out["premium_pct"] - (170 * 31 / 5000 - 1) * 100) < 0.01


def test_analysis_overheated_uptrend():
    ind = ta.indicators(frame(np.linspace(100, 200, 260)))
    an = ta.analysis(ind, {}, {}, {}, {}, {}, {}, {})
    tones = {s["area"]: s["tone"] for s in an["sections"]}
    assert tones["趨勢"] == "bull" and tones["動能"] == "bear"
    assert "過熱" in an["summary"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ALL TESTS PASSED")
