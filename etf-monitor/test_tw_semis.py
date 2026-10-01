"""Offline test for tw_semis.py using fake data shaped like FinMind responses."""
import json
from datetime import date, timedelta

import tw_semis as t


def fake_fetch(dataset, sid, start, token):
    days = [(date(2026, 8, 20) + timedelta(days=i)).isoformat() for i in range(30)]
    if dataset == "TaiwanStockPrice":
        return [{"date": d, "stock_id": sid, "close": 1000 + i * 5, "Trading_Volume": 30_000_000 + i * 100_000} for i, d in enumerate(days)]
    if dataset == "TaiwanStockInstitutionalInvestorsBuySell":
        rows = []
        for i, d in enumerate(days):
            f = 5_000_000 if i >= 26 else -2_000_000  # 最後 4 天外資買超
            rows += [
                {"date": d, "stock_id": sid, "name": "Foreign_Investor", "buy": 10_000_000 + f, "sell": 10_000_000},
                {"date": d, "stock_id": sid, "name": "Foreign_Dealer_Self", "buy": 0, "sell": 0},
                {"date": d, "stock_id": sid, "name": "Investment_Trust", "buy": 500_000, "sell": 200_000},
                {"date": d, "stock_id": sid, "name": "Dealer_self", "buy": 100_000, "sell": 300_000},
                {"date": d, "stock_id": sid, "name": "Dealer_Hedging", "buy": 50_000, "sell": 0},
            ]
        return rows
    if dataset == "TaiwanStockMarginPurchaseShortSale":
        return [{"date": d, "stock_id": sid, "MarginPurchaseTodayBalance": 20_000 + i * 150,
                 "MarginPurchaseLimit": 6_000_000, "ShortSaleTodayBalance": 300} for i, d in enumerate(days)]
    if dataset == "TaiwanStockMonthRevenue":
        rows = []
        base = 200e9
        for y in (2024, 2025, 2026):
            for m in range(1, 13):
                if y == 2026 and m > 8:
                    break
                rev = base * (1.3 ** (y - 2024)) * (1 + m * 0.01)
                if (y, m) == (2026, 8):
                    rev *= 0.85  # 讓 8 月動能放緩，觸發訊號
                nm = (y, m + 1) if m < 12 else (y + 1, 1)
                rows.append({"date": f"{nm[0]}-{nm[1]:02d}-01", "stock_id": sid, "revenue": rev,
                             "revenue_year": y, "revenue_month": m})
        return rows
    raise ValueError(dataset)


def test_run():
    r = t.run(["2330"], None, today=date(2026, 9, 30), fetcher=fake_fetch)
    s = r["stocks"]["2330"]
    assert r["errors"] == []
    # 法人：外資最後一天 +5000 張，投信 +300，自營 -200 + 50 = -150
    assert s["institutional"]["latest"] == {"foreign": 5000, "trust": 300, "dealer": -150, "total": 5150}
    assert s["institutional"]["foreign_streak"] == 4
    assert s["institutional"]["foreign_5d"] == 4 * 5000 - 2000
    # 融資
    assert s["margin"]["margin_chg_1d"] == 150
    assert s["margin"]["margin_chg_5d"] == 750
    # 營收：YoY 應 = 1.3*0.85-1 = 10.5%
    assert s["revenue"]["month"] == "2026-08"
    assert abs(s["revenue"]["yoy_pct"] - 10.5) < 0.01
    assert "外資連 4 日買超" in s["signals"]
    assert any("動能放緩" in x for x in s["signals"])
    json.dumps(r, ensure_ascii=False)
    print(t.to_markdown(r))


def test_dataset_failure_is_isolated():
    def flaky(dataset, *a):
        if dataset == "TaiwanStockMarginPurchaseShortSale":
            raise RuntimeError("boom")
        return fake_fetch(dataset, *a)
    r = t.run(["2330"], None, today=date(2026, 9, 30), fetcher=flaky)
    assert r["stocks"]["2330"]["margin"] == {}
    assert r["stocks"]["2330"]["revenue"]
    assert len(r["errors"]) == 1


if __name__ == "__main__":
    test_run()
    test_dataset_failure_is_isolated()
    print("\nALL TESTS PASSED")
