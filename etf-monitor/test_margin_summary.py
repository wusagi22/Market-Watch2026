# ============================================================
# test_margin_summary.py — 全市場融資餘額（TWSE MI_MARGN）測試
# 執行：python3 test_margin_summary.py
# 夾具：testdata-mi-margn-20261119.json（TWSE 官方 11-19 原始回傳）
# 11-19 真值：融資餘額 4,843.68 億（−236.58 億，−4.66%）；
#   融資張數 8,947,619（−144,646，−1.59%）；
#   融券餘額 209,819（+16,275，+8.41%）。
# ============================================================

import copy
import datetime
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import margin_summary as ms

FIXTURE = Path(__file__).parent / "testdata-mi-margn-20261119.json"


def _load_fixture():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_parse_20261119():
    s = ms._parse_margin_payload(_load_fixture())
    assert s is not None, "11-19 夾具應解析成功"
    assert s["date"] == "2026-11-19", s["date"]
    assert s["margin_balance_100m"] == 4843.68, s["margin_balance_100m"]
    assert s["margin_balance_chg_100m"] == -236.58, s["margin_balance_chg_100m"]
    assert s["margin_balance_pct"] == -4.66, s["margin_balance_pct"]
    assert s["margin_shares"] == 8947619, s["margin_shares"]
    assert s["margin_shares_chg"] == -144646, s["margin_shares_chg"]
    assert s["margin_shares_pct"] == -1.59, s["margin_shares_pct"]
    assert s["short_shares"] == 209819, s["short_shares"]
    assert s["short_shares_chg"] == 16275, s["short_shares_chg"]
    assert s["short_shares_pct"] == 8.41, s["short_shares_pct"]


def test_parse_rejects_tampered():
    bad = _load_fixture()
    # 竄改融資今日餘額一張：算術自查應失敗
    bad["tables"][0]["data"][0][5] = "8,947,618"
    assert ms._parse_margin_payload(bad) is None
    assert ms._parse_margin_payload({"stat": "OK", "tables": []}) is None
    assert ms._parse_margin_payload({"stat": "很抱歉，沒有符合條件的資料"}) is None


def test_interpret_20261119():
    s = ms._parse_margin_payload(_load_fixture())
    lines = ms.interpret(s)
    assert any("去槓桿" in x for x in lines), lines
    assert any("新開空單" in x for x in lines), lines
    assert any("高價買進" in x for x in lines), lines  # −4.66% 比 −1.59% 多 3.07pp


def test_interpret_rules():
    hot = {
        "margin_balance_pct": 4.2, "margin_shares_pct": 3.5,
        "short_shares_pct": 1.0,
    }
    assert any("升溫" in x for x in ms.interpret(hot))
    flat = {
        "margin_balance_pct": -0.5, "margin_shares_pct": -0.4,
        "short_shares_pct": 1.0,
    }
    assert any("變化不大" in x for x in ms.interpret(flat))
    cover = {
        "margin_balance_pct": 0.2, "margin_shares_pct": 0.1,
        "short_shares_pct": -6.0,
    }
    assert any("回補" in x for x in ms.interpret(cover))


def test_build_lines():
    s = ms._parse_margin_payload(_load_fixture())
    lines = ms.build_margin_lines(s)
    text = "\n".join(lines)
    assert "2026-11-19" in text
    assert "4,843.68" in text
    assert "8,947,619" in text
    assert "209,819" in text
    assert "如何解讀融資餘額" in text
    assert "不代表底部" in text
    fallback = ms.build_margin_lines(None)
    assert any("未能取得" in x for x in fallback)


def test_walkback():
    fixture = _load_fixture()
    calls = []

    def fake_fetch(date_str):
        calls.append(date_str)
        if date_str in ("20261120", "20261119"):
            return None
        payload = copy.deepcopy(fixture)
        payload["date"] = date_str  # 夾具本身是 11-19，改寫成被請求的日期
        return payload

    orig = ms._fetch_payload
    ms._fetch_payload = fake_fetch
    try:
        s = ms.fetch_margin_summary(ref_date=datetime.date(2026, 11, 21))
    finally:
        ms._fetch_payload = orig
    assert s is not None and s["date"] == "2026-11-18", s
    assert calls[:2] == ["20261120", "20261119"], calls
    ms._fetch_payload = lambda date_str: None
    try:
        assert ms.fetch_margin_summary(ref_date=datetime.date(2026, 11, 21)) is None
    finally:
        ms._fetch_payload = orig


TESTS = [
    test_parse_20261119,
    test_parse_rejects_tampered,
    test_interpret_20261119,
    test_interpret_rules,
    test_build_lines,
    test_walkback,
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
