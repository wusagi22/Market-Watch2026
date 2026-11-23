# ============================================================
# test_taiwan_vix.py — 臺指選擇權波動率指數（TAIFEX 主／FinMind 備援）測試
# 執行：python3 test_taiwan_vix.py
# 夾具：testdata-taifex-vix-202610.txt / testdata-taifex-vix-202611.txt
#   （TAIFEX 官方月檔原文，Big5 轉 UTF-8；2026-11-23 直接抓取驗證：
#   11/20 52.13、11/23 55.36、+3.23；10 月 19 個交易日、11 月 16 個）
# ============================================================

import datetime
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import taiwan_vix as tv

HERE = Path(__file__).parent
FIX_OCT = HERE / "testdata-taifex-vix-202610.txt"
FIX_NOV = HERE / "testdata-taifex-vix-202611.txt"


def _fixture_month(yyyymm):
    if yyyymm == "202610":
        return tv._parse_taifex_text(FIX_OCT.read_text(encoding="utf-8"))
    if yyyymm == "202611":
        return tv._parse_taifex_text(FIX_NOV.read_text(encoding="utf-8"))
    raise RuntimeError(f"TAIFEX {yyyymm}: 404")


def _patch_taifex(fake):
    orig = tv._fetch_taifex_month
    tv._fetch_taifex_month = fake
    return orig


def _patch_finmind(fake):
    orig = tv._fetch_finmind_vix
    tv._fetch_finmind_vix = fake
    return orig


def test_taifex_parse_november():
    rows = tv._parse_taifex_text(FIX_NOV.read_text(encoding="utf-8"))
    assert len(rows) == 16, rows
    d = dict(rows)
    assert d["2026-11-02"] == 31.30, d
    assert d["2026-11-20"] == 52.13, d
    assert d["2026-11-23"] == 55.36, d
    assert rows[0][0] == "2026-11-02" and rows[-1][0] == "2026-11-23"
    rows_oct = tv._parse_taifex_text(FIX_OCT.read_text(encoding="utf-8"))
    assert len(rows_oct) == 19, rows_oct
    assert dict(rows_oct)["2026-10-30"] == 30.95


def test_fetch_history_20_days():
    orig = _patch_taifex(_fixture_month)
    try:
        s = tv.fetch_taiwan_vix(ref_date=datetime.date(2026, 11, 23))
    finally:
        tv._fetch_taifex_month = orig
    assert s is not None
    assert s["source"] == "TAIFEX", s
    assert s["date"] == "2026-11-23" and s["value"] == 55.36, s
    assert s["change"] == 3.23 and s["prev_value"] == 52.13, s
    assert s["prev_date"] == "2026-11-20", s
    assert s["band"] == "極端", s
    assert len(s["history"]) == 20, s["history"]
    assert s["history"][0] == {"date": "2026-10-27", "value": 29.86}, s["history"][0]
    assert s["history"][-1] == {"date": "2026-11-23", "value": 55.36}
    assert s["history"][16] == {"date": "2026-11-18", "value": 45.77}


def test_month_missing_skips_to_prior():
    def fake(yyyymm):
        if yyyymm == "202611":
            raise RuntimeError("TAIFEX 202611: 404")
        return _fixture_month(yyyymm)
    orig = _patch_taifex(fake)
    try:
        s = tv.fetch_taiwan_vix(ref_date=datetime.date(2026, 11, 23))
    finally:
        tv._fetch_taifex_month = orig
    assert s is not None and s["source"] == "TAIFEX"
    assert s["date"] == "2026-10-30" and s["value"] == 30.95, s
    assert len(s["history"]) == 19  # 只有 10 月檔


def test_taifex_failure_falls_back_to_finmind():
    def boom(yyyymm):
        raise RuntimeError("TAIFEX down")
    fm_rows = [
        ("2026-11-19", 21.5), ("2026-11-20", 22.0), ("2026-11-21", 22.8),
        ("2026-11-22", 21.9), ("2026-11-23", 23.0),
    ]
    orig_tx = _patch_taifex(boom)
    orig_fm = _patch_finmind(lambda start, token=None: list(fm_rows))
    try:
        s = tv.fetch_taiwan_vix(ref_date=datetime.date(2026, 11, 23))
    finally:
        tv._fetch_taifex_month = orig_tx
        tv._fetch_finmind_vix = orig_fm
    assert s is not None and s["source"] == "FinMind", s
    assert s["date"] == "2026-11-23" and s["value"] == 23.0, s
    assert s["change"] == 1.1 and s["prev_value"] == 21.9, s
    assert s["band"] == "偏高", s


def test_both_fail_returns_none():
    def boom(*a, **k):
        raise RuntimeError("down")
    orig_tx = _patch_taifex(boom)
    orig_fm = _patch_finmind(boom)
    try:
        assert tv.fetch_taiwan_vix(ref_date=datetime.date(2026, 11, 23)) is None
    finally:
        tv._fetch_taifex_month = orig_tx
        tv._fetch_finmind_vix = orig_fm


def test_single_day_change_none():
    orig_tx = _patch_taifex(lambda yyyymm: [("2026-11-23", 55.36)] if yyyymm == "202611" else (_ for _ in ()).throw(RuntimeError("404")))
    orig_fm = _patch_finmind(lambda start, token=None: (_ for _ in ()).throw(RuntimeError("down")))
    try:
        s = tv.fetch_taiwan_vix(ref_date=datetime.date(2026, 11, 23))
    finally:
        tv._fetch_taifex_month = orig_tx
        tv._fetch_finmind_vix = orig_fm
    assert s is not None and s["date"] == "2026-11-23"
    assert s["change"] is None and s["prev_value"] is None and s["prev_date"] is None
    assert len(s["history"]) == 1


def test_json_roundtrip():
    orig = _patch_taifex(_fixture_month)
    try:
        s = tv.fetch_taiwan_vix(ref_date=datetime.date(2026, 11, 23))
    finally:
        tv._fetch_taifex_month = orig
    tmp = Path("/tmp/taiwan-vix-test.json")
    tv.write_taiwan_vix_json(s, path=tmp)
    payload = json.loads(tmp.read_text(encoding="utf-8"))
    assert payload["version"] == 1 and payload["taiwan_vix"]["value"] == 55.36
    assert payload["taiwan_vix"]["change"] == 3.23
    assert len(payload["taiwan_vix"]["history"]) == 20
    tv.write_taiwan_vix_json(None, path=tmp)
    payload = json.loads(tmp.read_text(encoding="utf-8"))
    assert payload["taiwan_vix"] is None


def test_big5_and_crlf_decode():
    raw = FIX_NOV.read_bytes()
    big5 = raw.decode("utf-8").encode("big5")
    rows = tv._parse_taifex_text(tv._decode_taifex_bytes(big5))
    assert len(rows) == 16 and dict(rows)["2026-11-23"] == 55.36
    crlf = FIX_NOV.read_text(encoding="utf-8").replace("\n", "\r\n")
    rows2 = tv._parse_taifex_text(crlf)
    assert rows2 == rows


def test_band_boundaries():
    assert tv._band(19.99) == "偏平靜"
    assert tv._band(20.0) == "偏高" and tv._band(29.99) == "偏高"
    assert tv._band(30.0) == "高度恐慌" and tv._band(49.99) == "高度恐慌"
    assert tv._band(50.0) == "極端" and tv._band(55.36) == "極端"


def test_card_contract():
    """卡片 JS（renderTaiwanVix）讀到的欄位齊全、型別正確。"""
    orig = _patch_taifex(_fixture_month)
    try:
        s = tv.fetch_taiwan_vix(ref_date=datetime.date(2026, 11, 23))
    finally:
        tv._fetch_taifex_month = orig
    assert isinstance(s["date"], str) and isinstance(s["value"], (int, float))
    assert isinstance(s["change"], (int, float)) and isinstance(s["prev_value"], (int, float))
    assert isinstance(s["prev_date"], str) and isinstance(s["band"], str)
    assert isinstance(s["source"], str) and isinstance(s["history"], list)
    for h in s["history"]:
        assert isinstance(h["date"], str) and isinstance(h["value"], (int, float))


TESTS = [
    test_taifex_parse_november,
    test_fetch_history_20_days,
    test_month_missing_skips_to_prior,
    test_taifex_failure_falls_back_to_finmind,
    test_both_fail_returns_none,
    test_single_day_change_none,
    test_json_roundtrip,
    test_big5_and_crlf_decode,
    test_band_boundaries,
    test_card_contract,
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
