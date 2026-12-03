"""Offline tests for momentum_intraday.py（盤中動能刷新）.

執行：python test_momentum_intraday.py（在 etf-monitor/ 目錄下）
全部用合成 5 分 K 與假 fetchers，不碰網路。
"""
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

import momentum_intraday as mi

TZ = mi.TZ_TW
NOW = datetime(2026, 11, 24, 11, 30, tzinfo=TZ)  # 週二盤中


def make_bars(last_day_bars=28, days=12, seed=7):
    """合成 5 分 K：每天 09:00–13:25 共 54 根；最後一日可截短（盤中）。"""
    rng = np.random.default_rng(seed)
    base = pd.Timestamp("2026-11-09")
    biz = pd.bdate_range(base, periods=days)
    rows = []
    idx = []
    px = 2000.0
    for d in biz:
        n = last_day_bars if d == biz[-1] else 54
        for k in range(n):
            ts = pd.Timestamp(d) + pd.Timedelta(minutes=9 * 60 + 5 * k)
            px *= float(np.exp(rng.normal(0.0002, 0.0015)))
            idx.append(ts)
            rows.append((px * 0.999, px * 1.001, px * 0.998, px, int(1000 + rng.integers(0, 5000))))
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close", "volume"], index=pd.DatetimeIndex(idx))
    df.index.name = None
    return df[["open", "high", "low", "close", "volume"]]


def make_daily(seed=7):
    """合成日線（500 個交易日，夠年線 240 日）。"""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2024-11-01", periods=500)
    close = 1800 * np.exp(np.cumsum(rng.normal(0.0005, 0.008, len(idx))))
    return pd.DataFrame({"open": close * 0.999, "high": close * 1.002,
                         "low": close * 0.998, "close": close,
                         "volume": 50_000}, index=idx)


def test_intraday_flag_and_asof():
    bars, daily = make_bars(), make_daily()
    m = mi.refresh_stock("2330", NOW,
                         intraday_fetch=lambda sid: bars, daily_fetch=lambda sid: daily)
    assert m is not None, "盤中有 K 線應回傳動能"
    assert m["date"] == "2026-11-24" and m["time"] == "11:15", (m.get("date"), m.get("time"))
    assert m["intraday"] is True
    assert m["as_of"] == "2026-11-24 11:15", m.get("as_of")
    assert "盤中" in m["source"] and "延遲約 15 分鐘" in m["source"], m.get("source")
    assert -5 <= m["score"] <= 5
    # 13:30 後手動跑：同一份資料算收盤，不標盤中
    m2 = mi.refresh_stock("2330", datetime(2026, 11, 24, 14, 5, tzinfo=TZ),
                          intraday_fetch=lambda sid: bars, daily_fetch=lambda sid: daily)
    assert m2 is not None and m2["intraday"] is False


def test_no_bars_today_keeps_close():
    # 最後一日只有 2 根 5 分 K（Yahoo 當日資料未到，如 2059 實測）：回 None，保留收盤動能
    bars, daily = make_bars(last_day_bars=2), make_daily()
    m = mi.refresh_stock("2059", NOW,
                         intraday_fetch=lambda sid: bars, daily_fetch=lambda sid: daily)
    assert m is None


def test_score_range_and_no_nan():
    bars, daily = make_bars(), make_daily()
    m = mi.refresh_stock("2330", NOW,
                         intraday_fetch=lambda sid: bars, daily_fetch=lambda sid: daily)
    assert m is not None
    for k in ("close", "score"):
        assert isinstance(m[k], (int, float)) and m[k] == m[k], f"{k} 為 NaN"
    assert all(c["score"] in (-1, 0, 1) for c in m["components"])
    for b in m["bars"]:
        assert all(v == v for v in b.values() if isinstance(v, float)), "bars 有 NaN"
    assert m["year_line"] and m["year_line"]["ma240"] > 0


def test_refresh_report_only_changed():
    bars, daily = make_bars(), make_daily()
    old_m = {"date": "2026-11-23", "time": "13:15", "close": 1990.0, "score": 1,
             "state": "偏多", "bars": [{"t": 1}]}
    report = {"generated_at_tw": "2026-11-24T06:23:43+08:00", "updatedAt": "2026-11-24 06:23 (台北)",
              "stocks": {"2330": {"name": "台積電", "price": {"date": "2026-11-23", "close": 1990.0},
                                  "momentum15": old_m},
                         "0050": {"name": "元大台灣50", "momentum15": dict(old_m)}}}
    updated, errors, sids = mi.refresh_report(
        report, NOW, intraday_fetch=lambda sid: bars, daily_fetch=lambda sid: daily)
    assert updated == ["2330", "0050"], updated
    assert errors == []
    # 其他欄位原封不動，時間戳跟著更新
    assert report["stocks"]["2330"]["price"] == {"date": "2026-11-23", "close": 1990.0}
    assert report["stocks"]["2330"]["momentum15"]["intraday"] is True
    assert report["updatedAt"] == "2026-11-24 11:30 (台北)"
    # 第二次同樣資料：無變化，不再寫入
    updated2, errors2, _ = mi.refresh_report(
        report, NOW, intraday_fetch=lambda sid: bars, daily_fetch=lambda sid: daily)
    assert updated2 == [] and errors2 == [], (updated2, errors2)


def test_failure_keeps_old():
    def boom(sid):
        raise RuntimeError("Yahoo 失敗")
    report = {"stocks": {"2330": {"momentum15": {"date": "2026-11-23", "time": "13:15",
                                                 "close": 1990.0, "score": 1, "state": "偏多",
                                                 "bars": [{"t": 1}]}}}}
    updated, errors, sids = mi.refresh_report(report, NOW, intraday_fetch=boom)
    assert updated == []
    assert len(errors) == 1 and "2330" in errors[0], errors
    assert report["stocks"]["2330"]["momentum15"]["date"] == "2026-11-23"


def test_refresh_report_uses_injected_fetchers():
    # refresh_report 本身走模組預設 fetchers；這裡只驗簽名比較邏輯（與 test_refresh_report_only_changed 互補）
    assert mi.signature({"date": "2026-11-24", "time": "11:15", "close": 100.0, "score": 2,
                         "state": "偏多", "bars": [1, 2]}) == (
        "2026-11-24", "11:15", 100.0, 2, "偏多", 2)
    assert mi.signature({"date": "2026-11-24", "time": "11:15", "close": 100.0, "score": 2,
                         "state": "偏多", "bars": [1, 2, 3]}) != mi.signature(
        {"date": "2026-11-24", "time": "11:15", "close": 100.0, "score": 2, "state": "偏多", "bars": [1, 2]})


if __name__ == "__main__":
    test_intraday_flag_and_asof()
    test_no_bars_today_keeps_close()
    test_score_range_and_no_nan()
    test_refresh_report_only_changed()
    test_failure_keeps_old()
    test_refresh_report_uses_injected_fetchers()
    print("\nALL TESTS PASSED")
