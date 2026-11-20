# ============================================================
# test_night_open.py — 夜盤開盤分析（FinMind TX/CDF + Yahoo）測試
# 執行：python3 test_night_open.py
# 夾具：testdata-finmind-futures-20261120.json
#   （FinMind TaiwanFuturesDaily TX/CDF 真實列，2026-11-19/11-20）
# 11-20 真值：TX 夜盤 38,107（前結算 38,607，−1.30%）；台積電期貨夜盤
#   2,091（前結算 2,111，−0.95%）；ADR −2.90%；缺口 −0.65%/−1.85%；
#   推算開盤 38,177 點／2,061 元；夜盤基差 −319.89。
# ============================================================

import copy
import datetime
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import night_open as no

FIXTURE = Path(__file__).parent / "testdata-finmind-futures-20261120.json"

YAHOO = {
    "TSM": [("2026-11-18", 362.62), ("2026-11-19", 352.09)],
    "2330.TW": [("2026-11-18", 2175.0), ("2026-11-19", 2100.0)],
}

FMTQIK = {"20261119": 38426.89, "20261118": 40194.91}
STOCK_DAY = ("2026-11-19", 2100.0)


def _load_fixture():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _patch(monkey_fm=None, monkey_yh=None, monkey_fmt=None, monkey_sd=None):
    orig = (no._finmind_fetch, no._yahoo_closes, no._twse_fmtqik,
            no._twse_stock_day_close)
    if monkey_fm is not None:
        no._finmind_fetch = monkey_fm
    if monkey_yh is not None:
        no._yahoo_closes = monkey_yh
    if monkey_fmt is not None:
        no._twse_fmtqik = monkey_fmt
    if monkey_sd is not None:
        no._twse_stock_day_close = monkey_sd
    return orig


def _unpatch(orig):
    (no._finmind_fetch, no._yahoo_closes, no._twse_fmtqik,
     no._twse_stock_day_close) = orig


def _std_patch(fx):
    return _patch(_fm_from_fixture(fx),
                  lambda s, period="10d": list(YAHOO[s]),
                  lambda d: FMTQIK.get(d),
                  lambda stock, prev: STOCK_DAY)


def _fm_from_fixture(fixture):
    def fake(dataset, data_id, start, token=None, retries=2):
        return copy.deepcopy(fixture.get(data_id, []))
    return fake


def test_compute_20261120():
    fx = _load_fixture()
    orig = _std_patch(fx)
    try:
        s = no.fetch_night_open(ref_date=datetime.date(2026, 11, 20))
    finally:
        _unpatch(orig)
    assert s is not None, "11-20 夜盤應取得到"
    assert s["night_date"] == "2026-11-20", s["night_date"]
    assert s["target_date"] == "2026-11-20" and s["target_weekday"] == "五"
    tx = s["tx"]
    assert tx["contract"] == "202612" and tx["night_close"] == 38107.0, tx
    assert tx["prev_settle"] == 38607.0 and tx["night_base"] == "settlement"
    assert tx["night_pct"] == -1.30 and tx["chg_pts"] == -500.0, tx
    assert tx["volume"] == 74153, tx
    fut = s["tsmc_fut"]
    assert fut is not None and fut["night_close"] == 2091.0, fut
    assert fut["prev_settle"] == 2111.0 and fut["night_pct"] == -0.95, fut
    assert fut["chg_pts"] == -20.0 and fut["volume"] == 4323, fut
    assert s["adr"]["pct"] == -2.90 and s["adr"]["close"] == 352.09
    assert s["gap"]["taiex_pct"] == -0.65 and s["gap"]["taiex_open"] == 38177.0, s["gap"]
    assert s["gap"]["tsmc_pct"] == -1.85 and s["gap"]["tsmc_open"] == 2061.0, s["gap"]


def test_weekend_rollforward():
    fx = _load_fixture()
    # 週五夜盤在 FinMind 標為週六 11-21：把 11-20 夜盤列改寫成 11-21
    for rows in fx.values():
        for r in rows:
            if r.get("trading_session") == "after_market" and r.get("date") == "2026-11-20":
                r["date"] = "2026-11-21"
    orig = _std_patch(fx)
    try:
        s = no.fetch_night_open(ref_date=datetime.date(2026, 11, 23))
    finally:
        _unpatch(orig)
    assert s is not None
    assert s["night_date"] == "2026-11-21", s["night_date"]
    assert s["target_date"] == "2026-11-23" and s["target_weekday"] == "一", s


def test_missing_night_returns_none():
    fx = _load_fixture()
    # 只留 11-15 以前的夜盤列（超出 4 天往回找）→ None
    for rows in fx.values():
        rows[:] = [r for r in rows if not (
            r.get("trading_session") == "after_market" and r.get("date") >= "2026-11-16")]
    orig = _std_patch(fx)
    try:
        assert no.fetch_night_open(ref_date=datetime.date(2026, 11, 20)) is None
    finally:
        _unpatch(orig)


def test_settlement_fallback_to_close():
    fx = _load_fixture()
    for r in fx["TX"]:
        if r.get("trading_session") == "position" and r.get("date") == "2026-11-19" \
                and str(r.get("contract_date")) == "202612":
            r["settlement_price"] = 0
    orig = _std_patch(fx)
    try:
        s = no.fetch_night_open(ref_date=datetime.date(2026, 11, 20))
    finally:
        _unpatch(orig)
    assert s is not None and s["tx"]["night_base"] == "close", s["tx"]
    assert s["tx"]["night_pct"] == -1.40, s["tx"]  # 38107/38649-1
    assert s["gap"]["tsmc_pct"] == -1.95, s["gap"]


def test_cdf_missing_still_works():
    fx = _load_fixture()
    fx["CDF"] = []
    orig = _std_patch(fx)
    try:
        s = no.fetch_night_open(ref_date=datetime.date(2026, 11, 20))
    finally:
        _unpatch(orig)
    assert s is not None and s["tsmc_fut"] is None
    assert s["gap"]["tsmc_pct"] == -1.85
    lines = no.build_night_open_lines(s)
    assert not any("台積電期貨" in x for x in lines)


def test_lines_and_json():
    fx = _load_fixture()
    orig = _std_patch(fx)
    try:
        s = no.fetch_night_open(ref_date=datetime.date(2026, 11, 20))
    finally:
        _unpatch(orig)
    text = "\n".join(no.build_night_open_lines(s))
    for needle in ["38,107", "2,091", "38,177", "2,061", "-319.89", "逆價差",
                   "352.09", "推算不是預測", "如何解讀夜盤開盤分析"]:
        assert needle in text, f"缺：{needle}\n{text}"
    assert any("未能取得" in x for x in no.build_night_open_lines(None))
    tmp = Path("/tmp/night-open-test.json")
    no.write_night_open_json(None, path=tmp)
    payload = json.loads(tmp.read_text(encoding="utf-8"))
    assert payload["night_open"] is None and payload["version"] == 1
    no.write_night_open_json(s, path=tmp)
    payload = json.loads(tmp.read_text(encoding="utf-8"))
    assert payload["night_open"]["gap"]["tsmc_open"] == 2061.0


def test_fmtqik_walkback():
    fx = _load_fixture()
    orig = _patch(_fm_from_fixture(fx),
                  lambda s, period="10d": list(YAHOO[s]),
                  lambda d: None if d == "20261119" else FMTQIK.get(d),
                  lambda stock, prev: STOCK_DAY)
    try:
        s = no.fetch_night_open(ref_date=datetime.date(2026, 11, 20))
    finally:
        _unpatch(orig)
    assert s is not None and s["prev_close"]["taiex"] == 40194.91, s["prev_close"]
    assert s["gap"]["taiex_open"] == 39934.0, s["gap"]  # 40194.91 × (1−0.65%)


def test_stock_day_fallback_to_yahoo():
    fx = _load_fixture()
    orig = _patch(_fm_from_fixture(fx),
                  lambda s, period="10d": list(YAHOO[s]),
                  lambda d: FMTQIK.get(d),
                  lambda stock, prev: None)
    try:
        s = no.fetch_night_open(ref_date=datetime.date(2026, 11, 20))
    finally:
        _unpatch(orig)
    assert s is not None and s["prev_close"]["tsmc"] == 2100.0, s["prev_close"]
    assert s["gap"]["tsmc_open"] == 2061.0


def test_adr_stale_returns_none():
    fx = _load_fixture()
    stale_yahoo = {
        "TSM": [("2026-11-12", 360.0), ("2026-11-13", 358.0)],
        "2330.TW": [("2026-11-18", 2175.0), ("2026-11-19", 2100.0)],
    }
    orig = _patch(_fm_from_fixture(fx),
                  lambda s, period="10d": list(stale_yahoo[s]),
                  lambda d: FMTQIK.get(d),
                  lambda stock, prev: STOCK_DAY)
    try:
        assert no.fetch_night_open(ref_date=datetime.date(2026, 11, 20)) is None
    finally:
        _unpatch(orig)


TESTS = [
    test_compute_20261120,
    test_weekend_rollforward,
    test_missing_night_returns_none,
    test_settlement_fallback_to_close,
    test_cdf_missing_still_works,
    test_lines_and_json,
    test_fmtqik_walkback,
    test_stock_day_fallback_to_yahoo,
    test_adr_stale_returns_none,
]


if __name__ == "__main__":
    failed = 0
    for t in TESTS:
        try:
            t()
            print(f"PASS {t.__name__}")
        except AssertionError as exc:
            failed += 1
            print(f"FAIL {t.__name__}: {exc}")
    print(f"{len(TESTS) - failed}/{len(TESTS)} passed")
    sys.exit(1 if failed else 0)
