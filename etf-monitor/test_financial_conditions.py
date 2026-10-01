"""Offline test for financial_conditions.py using synthetic FRED-shaped CSVs."""
import numpy as np
import pandas as pd

import financial_conditions as fc


def fred_csv(series, idx, values, header="observation_date"):
    vals = ["." if (v is None or np.isnan(v)) else f"{v:.4f}" for v in values]
    rows = [f"{header},{series}"] + [f"{d.date()},{v}" for d, v in zip(idx, vals)]
    return "\n".join(rows)


def synthetic():
    rng = np.random.default_rng(0)
    d_daily = pd.bdate_range("2004-01-01", "2026-09-30")
    d_week = pd.date_range("2004-01-07", "2026-09-23", freq="W-WED")
    d_month = pd.date_range("2004-01-01", "2026-08-01", freq="MS")
    d_q = pd.date_range("2004-01-01", "2026-07-01", freq="QS")

    def stress(idx, base, amp):
        x = np.full(len(idx), base, dtype=float)
        # 2008、2020、以及 2026 年中的壓力
        for a, b in (("2008-09-01", "2009-06-30"), ("2020-03-01", "2020-06-30"), ("2026-06-01", "2026-09-30")):
            x[(idx >= a) & (idx <= b)] += amp
        return x + rng.normal(0, abs(amp) * 0.05, len(idx))

    hy = stress(d_daily, 4.0, 5.0)
    hy[100] = np.nan  # 測試 "." 缺值
    raw_text = {
        "BAMLH0A0HYM2": fred_csv("BAMLH0A0HYM2", d_daily, hy),
        "BAMLC0A0CM": fred_csv("BAMLC0A0CM", d_daily, stress(d_daily, 1.2, 1.5), header="DATE"),
        "VIXCLS": fred_csv("VIXCLS", d_daily, stress(d_daily, 16, 20)),
        "DTWEXBGS": fred_csv("DTWEXBGS", d_daily, 100 * np.exp(np.cumsum(rng.normal(0, 0.003, len(d_daily))))),
        # 數量端：持續成長 → 寬鬆
        "TOTLL": fred_csv("TOTLL", d_week, 5000 * np.exp(np.arange(len(d_week)) * 0.0012)),
        "M2SL": fred_csv("M2SL", d_month, 6000 * np.exp(np.arange(len(d_month)) * 0.005)),
        "DRTSCILM": fred_csv("DRTSCILM", d_q, stress(d_q, 0, 40)),
    }
    return {k: fc.parse_fred_csv(v, k) for k, v in raw_text.items()}


def test_build():
    raw = synthetic()
    assert raw["BAMLH0A0HYM2"].isna().sum() == 0  # "." 已被丟棄
    report, hist = fc.build(raw)
    assert report["asOf"] == "2026-09"
    assert len(report["indicators"]) == 7
    # 2026 年中加入價格壓力 → 價格端應為負（緊縮）
    assert report["priceScore"] < 0, report["priceScore"]
    # 2020/4 應該是價格緊縮
    assert hist.loc["2020-04"].price_score.iloc[0] < -0.5
    # 平靜期（2017）價格端應寬鬆或中性
    assert hist.loc["2017-06"].price_score.iloc[0] > -0.25
    assert report["regime"]["name"] in {v[0] for v in fc.REGIMES.values()}
    # 最新月份即使 M2 落後一個月也要有數量分數
    assert not np.isnan(report["quantityScore"])
    md = fc.to_markdown(report)
    assert "金融條件 Regime" in md
    print(md)


def test_missing_series_tolerated():
    raw = synthetic()
    raw.pop("M2SL")
    report, _ = fc.build(raw)
    assert len(report["indicators"]) == 6


def test_whole_side_missing_raises():
    raw = {k: v for k, v in synthetic().items() if k in ("TOTLL", "M2SL", "DRTSCILM")}
    try:
        fc.build(raw)
    except RuntimeError:
        return
    raise AssertionError("expected RuntimeError")


def test_parse_fred_api():
    body = {"observations": [{"date": "2026-08-01", "value": "21.5"},
                             {"date": "2026-07-01", "value": "."},
                             {"date": "2026-06-01", "value": "20.1"}]}
    s = fc.parse_fred_api(body, "M2SL")
    assert list(s.values) == [20.1, 21.5] and s.name == "M2SL"


if __name__ == "__main__":
    test_parse_fred_api()
    test_build()
    test_missing_series_tolerated()
    test_whole_side_missing_raises()
    print("\nALL TESTS PASSED")
