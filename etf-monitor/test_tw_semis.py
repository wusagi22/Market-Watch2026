"""Offline test for tw_semis.py using fake data shaped like FinMind responses."""
import json
from datetime import date, timedelta

import tw_semis as t


import numpy as np
import pandas as pd


def fake_fetch(dataset, sid, start, token, end=None):
    days = [(date(2026, 8, 20) + timedelta(days=i)).isoformat() for i in range(30)]
    if dataset == "TaiwanStockPrice":
        idx = pd.bdate_range("2023-08-01", "2026-09-30")
        rng = np.random.default_rng(1)
        close = 500 * np.exp(np.cumsum(rng.normal(0.0012, 0.015, len(idx))))
        return [{"date": d.date().isoformat(), "stock_id": sid, "open": c * 0.995, "max": c * 1.01,
                 "min": c * 0.985, "close": c, "Trading_Volume": 30_000_000 + i * 1000}
                for i, (d, c) in enumerate(zip(idx, close))]
    if dataset == "TaiwanStockPER":
        idx = pd.bdate_range("2021-10-01", "2026-09-30")
        return [{"date": d.date().isoformat(), "stock_id": sid, "PER": 15 + 10 * i / len(idx),
                 "PBR": 5.0, "dividend_yield": 1.5} for i, d in enumerate(idx)]
    if dataset == "TaiwanDailyShortSaleBalances":
        return [{"date": d, "stock_id": sid, "MarginShortSalesCurrentDayBalance": 300,
                 "SBLShortSalesCurrentDayBalance": 20_000_000 + i * 500_000} for i, d in enumerate(days)]
    if dataset == "TaiwanStockFinancialStatements":
        out = []
        for q, e in zip(["2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"], [3.0, 3.5, 4.0, 4.5]):
            out += [{"date": q, "stock_id": sid, "type": "EPS", "value": e, "origin_name": "基本每股盈餘"},
                    {"date": q, "stock_id": sid, "type": "Revenue", "value": 1000.0, "origin_name": "營業收入合計"},
                    {"date": q, "stock_id": sid, "type": "GrossProfit", "value": 600.0, "origin_name": "營業毛利"},
                    {"date": q, "stock_id": sid, "type": "OperatingIncome", "value": 500.0, "origin_name": "營業利益"},
                    {"date": q, "stock_id": sid, "type": "IncomeAfterTaxes", "value": 400.0, "origin_name": "本期淨利"}]
        return out
    if dataset == "TaiwanStockBalanceSheet":
        return [{"date": "2026-06-30", "stock_id": sid, "type": "OrdinaryShare", "value": 259_300_000_000, "origin_name": "普通股股本"},
                {"date": "2026-06-30", "stock_id": sid, "type": "EquityAttributableToOwnersOfParent", "value": 2_593_000_000_000,
                 "origin_name": "歸屬於母公司業主之權益合計"}]
    if dataset == "TaiwanStockNews":
        return [{"date": f"{start} 09:00:00", "stock_id": sid, "title": f"台積電新聞 {start}",
                 "source": "測試", "link": "https://example.com"}]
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


def fake_yahoo(symbol, period="1y"):
    idx = pd.bdate_range("2025-10-01", "2026-09-30")
    if symbol == "TWD=X":
        return pd.Series(31.0, index=idx)
    return pd.Series(np.linspace(80, 170, len(idx)), index=idx)


def fake_intraday(sid):
    rows = []
    for d in pd.bdate_range("2026-09-24", "2026-09-30"):
        idx = pd.date_range(f"{d.date()} 09:00", periods=53, freq="5min")
        rows.append(pd.DataFrame({"open": 540.0, "high": 541.0, "low": 539.0, "close": 540.0, "volume": 300_000}, index=idx))
    return pd.concat(rows)


CNYES = {
    "cnyes_profile": lambda sid: {"industryType": "半導體業", "description": "製造與銷售積體電路"},
    "cnyes_quote": lambda sid: {"limit_up": 600.0, "limit_down": 490.0},
    "fugle_quote": lambda sid: {"date": "2026-09-30", "at_bid": 12000, "at_ask": 18000, "volume": 30826, "transactions": 1},
    "cnyes_news": lambda name: [{"date": "10-01 12:00", "title": f"{name}快訊", "summary": "", "link": "https://news.cnyes.com", "source": "鉅亨網"}],
}


def test_run():
    r = t.run(["2330"], None, today=date(2026, 9, 30), fetcher=fake_fetch, yahoo=fake_yahoo, intraday_fetch=fake_intraday, **CNYES)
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
    # 新增區塊都要有內容
    for k in ("kline", "indicators", "chips", "flows", "short", "valuation", "adr", "news", "analysis", "intraday",
              "profile", "quote", "compare", "cnyes_news"):
        assert s[k], k
    assert len(s["kline"]["daily"]) == 130 and s["kline"]["monthly"]
    assert 0 <= s["chips"]["profit_ratio_pct"] <= 100
    assert s["short"]["sbl_short"] == 20_000 + 29 * 500   # 股 → 張
    assert s["valuation"]["per_percentile_5y"] > 95       # PER 單調上升 → 最新在高檔
    assert len(s["news"]) == 3
    q = s["quote"]
    assert q["limit_up"] == 600.0 and q["eps_ttm"] == round(sum([3.0, 3.5, 4.0, 4.5]), 2)
    assert q["gross_margin_pct"] == 60.0 and q["shares_10k"] == 2_593_000.0 and q["bvps"] == 100.0
    assert q["inner_volume"] == 12000 and q["outer_ratio_pct"] == 60.0
    # 模擬資料：股價 -0.35%、外盤比 60%、法人買超 → 價跌但外盤強、法人換手（中性）
    assert q["orderflow"]["pattern"] == "down_strong_ask" and q["orderflow"]["tone"] == "neutral"
    assert any(x["area"] == "內外盤" and "價跌但外盤強" in x["text"] for x in s["analysis"]["sections"])
    inst = s["compare"]["institutional"]["rows"][0]
    assert inst["label"] == "外資" and inst["dod"] == inst["today"] - inst["yesterday"]
    assert {r["label"] for r in s["compare"]["margin"]["rows"]} == {"融資餘額", "融券餘額", "券資比(%)"}
    assert s["analysis"]["overall"] in ("偏多", "中性", "偏空")
    json.dumps(r, ensure_ascii=False)
    print(t.to_markdown(r))


def test_dataset_failure_is_isolated():
    def flaky(dataset, *a):
        if dataset == "TaiwanStockMarginPurchaseShortSale":
            raise RuntimeError("boom")
        return fake_fetch(dataset, *a)
    r = t.run(["2330"], None, today=date(2026, 9, 30), fetcher=flaky, yahoo=fake_yahoo, intraday_fetch=fake_intraday, **CNYES)
    assert r["stocks"]["2330"]["margin"] == {}
    assert r["stocks"]["2330"]["revenue"]
    assert len(r["errors"]) == 1, r["errors"]


if __name__ == "__main__":
    test_run()
    test_dataset_failure_is_isolated()
    print("\nALL TESTS PASSED")
