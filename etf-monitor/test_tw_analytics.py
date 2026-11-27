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


def intraday_day(date, path, base_vol=400_000):
    """path：每 5 分鐘一個價格，09:00 起；產生 53 根（到 13:20）。"""
    idx = pd.date_range(f"{date} 09:00", periods=53, freq="5min")
    p = np.interp(np.arange(53), np.linspace(0, 52, len(path)), path)
    df = pd.DataFrame({"open": p, "close": p, "high": p * 1.001, "low": p * 0.999, "volume": base_vol}, index=idx)
    df.iloc[:6, df.columns.get_loc("volume")] = base_vol * 3      # 開盤量大
    return df


def daily_for(days_closes, vol=30_000_000):
    idx = pd.to_datetime([d for d, _ in days_closes])
    c = pd.Series([x for _, x in days_closes], index=idx, dtype=float)
    return pd.DataFrame({"open": c, "high": c, "low": c, "close": c, "volume": vol}, index=idx)


def test_intraday_gap_up_fade_and_tail_rebound():
    # 前一日收 100；今天跳空開 103，開盤 30 分鐘就跌到 101，盤中殺到 97，尾盤拉回 100.5；日線收 101（集合競價 +0.5%）
    prev = intraday_day("2026-09-29", [99, 100, 100])
    today = intraday_day("2026-09-30", [103, 101, 99, 97, 97.5, 100.5])
    bars = pd.concat([prev, today])
    daily = daily_for([("2026-09-29", 100.0), ("2026-09-30", 101.0)])
    it = ta.intraday(bars, daily)
    o, t = it["open30"], it["tail30"]
    assert o["gap_pct"] == 3.0
    assert o["tone"] == "bear" and "開高走低" in o["label"]
    assert t["auction"]["price_chg_pct"] > 0           # 13:20 收 ~100.5 → 日線 101
    assert it["fib"]["mode"] == "rebound" and it["fib"]["ratio_pct"] >= 61.8
    assert t["tone"] == "bull"
    assert it["close"] == 101.0 and len(it["bars"]) == 53
    assert {a["anchor"] for a in it["avwap"]} == {"60 日低點", "60 日高點", "60 日起點"}
    # 不估算集合競價量（Yahoo 盤中量不完整）；量占比以盤中量為分母
    assert "volume_lots" not in t["auction"]
    assert 0 < o["volume_share_pct"] < 100 and 0 < t["volume_share_pct"] < 100


def test_intraday_strong_open_holds():
    prev = intraday_day("2026-09-29", [100, 100])
    today = intraday_day("2026-09-30", [100.1, 102, 103, 103.5])
    it = ta.intraday(pd.concat([prev, today]), daily_for([("2026-09-29", 100.0), ("2026-09-30", 103.5)]))
    assert it["open30"]["tone"] == "bull"
    assert any("高點附近" in r for r in it["tail30"]["reads"])
    an = ta.analysis({}, {}, {}, {}, {}, {}, {}, {}, it)
    assert any(s["area"] == "盤中" for s in an["sections"])


def _q(chg, ratio):
    return {"date": "2026-10-01", "change_pct": chg, "prev_close": 2480.0, "outer_ratio_pct": ratio,
            "outer_volume": 7226, "inner_volume": 9465}


def _intra(gap_open, last5, auction):
    return {"date": "2026-10-01", "bars": [{"o": gap_open, "c": gap_open}, {"o": last5, "c": last5}],
            "tail30": {"auction": {"price_chg_pct": auction}}}


def test_orderflow_price_up_weak_ask_with_buying():
    of = ta.orderflow_read(_q(1.21, 43.3), _intra(2490, 2505, 0.2), {"latest": {"foreign": 3091, "total": 4289}})
    assert of["pattern"] == "up_weak_ask" and of["tone"] == "bull"
    assert any("被動掛單承接" in p for p in of["points"])
    assert any("壓回低接" in p for p in of["points"])
    assert of["breakdown"]["gap_pct"] == round((2490 / 2480 - 1) * 100, 2)
    # 開盤 +0.40% + 收盤競價 +0.20% ≈ 盤中 +0.60% → 各半
    assert any("約一半" in p for p in of["points"])


def test_orderflow_price_up_weak_ask_with_selling():
    of = ta.orderflow_read(_q(1.0, 40), _intra(2500, 2495, 0.6), {"latest": {"foreign": -2000, "total": -2500}})
    assert of["tone"] == "bear" and any("掩護" in p for p in of["points"])
    assert any("集合競價" in p for p in of["points"])


def test_orderflow_mirror_and_aligned():
    of = ta.orderflow_read(_q(-1.0, 60), None, {"latest": {"foreign": -1, "total": -5}})
    assert of["pattern"] == "down_strong_ask" and of["tone"] == "bear"
    assert ta.orderflow_read(_q(1.0, 60), None, None)["pattern"] == "aligned"


def test_crosscheck_full():
    px = frame(np.linspace(2300, 2510, 60))
    q = {**_q(1.21, 43.3), "close": 2510.0, "avg_price": 2501.8, "book_bids": [{"size": 900}] * 5,
         "book_asks": [{"size": 300}] * 5, "price_volumes": [{"price": 2495.0, "volume": 5000, "at_bid": 3000, "at_ask": 1500},
                                                            {"price": 2505.0, "volume": 3000, "at_bid": 1000, "at_ask": 1800}],
         "transactions": 9000, "fugle_volume": 18496}
    of = ta.orderflow_read(q, _intra(2490, 2505, 0.2), {"latest": {"foreign": 3091, "trust": 596, "dealer": 602, "total": 4289}}, px)
    names = [c["name"] for c in of["checks"]]
    assert names[:3] == ["VWAP 均價", "五檔委買委賣", "分價量表"] and names[-1] == "大單明細／券商分點"
    sig = {c["name"]: c["signal"] for c in of["checks"]}
    assert sig["VWAP 均價"] == 1 and sig["分價量表"] == 1 and sig["盤後三大法人"] == 1 and sig["大單明細／券商分點"] is None
    assert sig["五檔委買委賣"] == -1     # 委買多 + 內盤大 → 誘多疑慮
    assert of["verdict_tone"] == "bull"
    # 密集區就在收盤價、內盤遠大於外盤 → 承接證據
    q2 = {**q, "price_volumes": [{"price": 2510.0, "volume": 5370, "at_bid": 4219, "at_ask": 1151},
                                 {"price": 2505.0, "volume": 2818, "at_bid": 873, "at_ask": 1945}]}
    c = next(c for c in ta.orderflow_read(q2, None, None, px)["checks"] if c["name"] == "分價量表")
    assert c["signal"] == 1 and "4,219" in c["why"]


def test_crosscheck_conflict_overrides():
    px = frame(np.linspace(2600, 2400, 60))
    q = {**_q(1.0, 40), "close": 2400.0, "avg_price": 2450.0}
    of = ta.orderflow_read(q, None, {"latest": {"foreign": -3000, "total": -4000}}, px)
    assert of["verdict_tone"] == "bear" and of["tone"] == "bear"


def _cmp(f, tr, de, fy, total_y, m_diff, m_pct, ratio):
    total = f + tr + de
    return {"institutional": {"rows": [
        {"key": "foreign", "today": f, "yesterday": fy}, {"key": "trust", "today": tr, "yesterday": 0},
        {"key": "dealer", "today": de, "yesterday": 0},
        {"key": "total", "today": total, "yesterday": total_y, "dod": total - total_y}]},
        "margin": {"rows": [{"label": "融資餘額", "value": 30696, "dod": {"diff": m_diff, "pct": m_pct}},
                            {"label": "融券餘額", "value": 18, "dod": {"diff": 3, "pct": 20}},
                            {"label": "券資比(%)", "value": ratio, "dod": {"diff": 0, "pct": 0}}]}}


def test_chip_pulse_oct1_example():
    p = ta.chip_pulse(_cmp(3091, 596, 602, 703, 1865, 562, 1.86, 0.06), volume_lots=20666)
    assert p["label"] == "內外資與散戶共襄盛舉（偏多但浮額增加）"
    assert p["state"] == "法人多頭買進，融資微幅追價"
    assert "外資買超擴大至 +3,091 張" in p["key"] and "帶動三大法人合計淨買超 +4,289 張（較昨日 +2,424 張）" in p["key"]
    assert "融資同步增持 562 張" in p["key"]
    assert "幾無券單軋空題材" in p["watch"] and "外資買超是否具連續性" in p["watch"]


def test_chip_pulse_four_states_and_zero_cases():
    assert ta.chip_pulse(_cmp(100, 0, 0, 50, 50, -10, -1, 0.5))["label"].startswith("籌碼高度集中")
    assert ta.chip_pulse(_cmp(-100, 0, 0, -50, -50, 10, 1, 0.5))["label"].startswith("高檔調節")
    assert ta.chip_pulse(_cmp(-100, 0, 0, -50, -50, -10, -1, 0.5))["label"].startswith("破底停損")
    # 法人買超但融資持平：不能被歸為破底停損
    assert ta.chip_pulse(_cmp(100, 0, 0, 50, 50, 0, 0, 0.5))["label"] == "法人買超、散戶觀望"
    # 小數字不構成格局（川湖 -6 張／339 張；奇鋐融資 -0.6%）
    small = ta.chip_pulse(_cmp(0, -29, 23, 0, 8, 20, 2.9, 0.29), volume_lots=339)
    assert small["label"] == "法人觀望、散戶加碼" and "視為觀望" in small["key"]
    flat = ta.chip_pulse(_cmp(5, 0, 0, -256, -256, -22, -0.6, 1.0), volume_lots=100)
    assert flat["label"] == "法人買超、散戶觀望" and "視為持平" in flat["key"]
    p = ta.chip_pulse(_cmp(-100, 0, 0, 20, 20, 10, 9, 30.0))
    assert "由買轉賣超" in p["key"] and "具備高軋空潛能" in p["watch"] and "大幅接盤" in p["state"]


def test_turnover_read_states():
    base = [100.0] * 249
    vol = [1_000_000] * 249
    # 放量上漲在高檔：今日量 2.5 倍、股價創一年新高
    df = frame(base + [104.0], vol=vol + [2_500_000])
    r = ta.turnover_read(df, 100_000_000)
    assert r["rate_pct"] == 2.5 and r["volume_state"] == "爆量" and r["label"] == "高檔放量換手"
    assert r["percentile_1y"] == 100 and "一年" in r["read"]
    # 量縮下跌
    r = ta.turnover_read(frame(base + [99.0], vol=vol + [400_000]), 100_000_000)
    assert r["label"] == "量縮整理"
    assert ta.turnover_read(frame(base), None) == {}


def test_futopt_codes_and_quadrants():
    info = [{"code": "CDF", "type": "TaiwanFuturesDaily", "name": "台積電期貨"},
            {"code": "QAF", "type": "TaiwanFuturesDaily", "name": "小型台積電期貨"},
            {"code": "CDO", "type": "TaiwanOptionDaily", "name": "台積電選擇權"},
            {"code": "NYF", "type": "TaiwanFuturesDaily", "name": "元大台灣50ETF期貨"},
            {"code": "NYO", "type": "TaiwanOptionDaily", "name": "元大台灣50ETF選擇權"},
            {"code": "FRF", "type": "TaiwanFuturesDaily", "name": "台達電期貨"}]
    assert ta.futopt_codes(info, "台積電") == ("CDF", "CDO")
    # 真實資料：台積電另有 ADO（舊代號），要選與期貨同前綴的 CDO
    assert ta.futopt_codes([{"code": "ADO", "type": "TaiwanOptionDaily", "name": "台積電選擇權"}] + info, "台積電") == ("CDF", "CDO")
    assert ta.futopt_codes(info, "元大台灣50") == ("NYF", "NYO")
    assert ta.futopt_codes(info, "台達電") == ("FRF", None)
    assert ta.futopt_codes(info, "奇鋐") == (None, None)
    assert ta._oi_quadrant(True, 3)[0] == "價漲＋未平倉增：新多進場"
    assert ta._oi_quadrant(True, -3)[0] == "價漲＋未平倉減：空單回補"
    assert ta._oi_quadrant(False, 3)[1] == "bear"
    assert ta._oi_quadrant(False, 0.5)[0] == "期貨未平倉持平" or "持平" in ta._oi_quadrant(False, 0.5)[0]


def test_thin_stock_futures_not_directional():
    rows = []
    for i, d in enumerate(["2026-09-29", "2026-09-30", "2026-10-01"]):
        rows.append({"date": d, "contract_date": "202610", "open_interest": 263 + 13 * (i == 2), "volume": 5,
                     "settlement_price": 100, "trading_session": "position"})
    spot = pd.Series([101.0, 100.0, 99.0], index=pd.to_datetime(["2026-09-29", "2026-09-30", "2026-10-01"]))
    r = ta.stock_futures(rows, spot)
    assert r["oi"] == 276 and r["label"] == "未平倉量小" and r["stance"] == "neutral"


def test_stock_options_illiquid():
    rows = [{"date": "2026-10-01", "contract_date": "202610", "strike_price": 100, "call_put": cp,
             "open_interest": 50, "trading_session": "position"} for cp in ("call", "put")]
    assert ta.stock_options(rows)["label"] == "流動性低"


def _struct_df(last_low, last_close, n=80):
    c = [100.0] * (n - 1) + [last_close]
    df = frame(c)
    df.iloc[:-1, df.columns.get_loc("low")] = 99.0
    df.iloc[-1, df.columns.get_loc("low")] = last_low
    df.iloc[-1, df.columns.get_loc("high")] = max(last_close, 100.0)
    return df


def _opts(spot, put_k, call_k, put_oi=(3000, 2000), d=("2026-09-30", "2026-10-01")):
    rows = []
    for day, oi in zip(d, put_oi):
        rows += [{"date": day, "contract_date": "202610", "strike_price": put_k, "call_put": "put", "open_interest": oi, "trading_session": "position"},
                 {"date": day, "contract_date": "202610W2", "strike_price": call_k, "call_put": "call", "open_interest": 2500, "trading_session": "position"}]
    return rows


def test_expiry_dates():
    from datetime import date
    assert ta._expiry_date("202610") == date(2026, 10, 21)
    assert ta._expiry_date("202610W1") == date(2026, 10, 7)
    assert ta._expiry_date("202610F1") == date(2026, 10, 2)


def test_structure_broken_support_high_turnover():
    st = ta.structure_map(_struct_df(95, 96), None, 2.6, _opts(96, 95, 110, put_oi=(2000, 3000)), None)
    assert st["test"]["state"] == "跌破支撐且換手暴增" and st["test"]["rule_ok"] is False
    m = {r["judge"]: r for r in st["matrix"]}
    assert "高風險" in m and "Put OI 持續增加" in m["高風險"]["cond"]


def test_structure_reclaim_and_confluence():
    # 盤中跌破 99 前低後收回、爆量 → 可能破底翻
    st = ta.structure_map(_struct_df(97, 100.5), None, 2.4, None, None)
    assert st["test"]["state"] == "爆量後收回支撐"
    assert any(r["judge"] == "可能破底翻" for r in st["matrix"])
    # 量縮守住、Put OI 在 99 與前低重合 → 偏正面；Call OI 很近 → 上方空間有限
    st = ta.structure_map(_struct_df(98.8, 100.5), None, 0.9, _opts(100.5, 99, 102), None)
    judges = [r["judge"] for r in st["matrix"]]
    assert "偏正面" in judges and "上方空間有限" in judges, judges
    assert any(c["role"] == "支撐" for c in st["confluence"])
    # Put OI 支撐帶遠離任何現貨結構 → 訊號分歧
    st = ta.structure_map(_struct_df(99.5, 100.5), None, 1.0, _opts(100.5, 93, 115), None)
    assert any(r["judge"] == "訊號分歧" for r in st["matrix"])
    # 期權流動性不足：不納入共振、上方壓力與分歧判斷
    thin = _opts(100.5, 93, 102, put_oi=(100, 100))
    for r in thin:
        r["open_interest"] = min(r["open_interest"], 100)
    st = ta.structure_map(_struct_df(99.5, 100.5), None, 1.0, thin, None)
    assert st["oi_map"]["illiquid"] and not any(r["judge"] in ("訊號分歧", "上方空間有限") for r in st["matrix"])


def test_oi_build_signal():
    fut = {"oi": 30000, "oi_chg_5d_pct": 6.2}
    assert ta.oi_build_signal(fut, 1.0, validated=True)["tone"] == "bull"
    assert ta.oi_build_signal(fut, 1.6) is None                      # 大增但放量：不給訊號
    small = {"oi": 30000, "oi_chg_5d_pct": 3.0}
    sig = ta.oi_build_signal(small, 1.5)
    assert sig["tone"] == "bear" and "只驗證過台積電" in sig["text"]
    assert ta.oi_build_signal({"oi": 500, "oi_chg_5d_pct": 9}, 1.0) is None   # 部位太少
    st = ta.structure_map(_struct_df(99.5, 100.5), None, 1.0, None, {"oi": 30000, "oi_chg_5d_pct": 6.2, "label": "期貨未平倉持平", "oi_chg_1d_pct": 0.5}, validated=True)
    assert any(r["judge"] == "偏多（回測驗證）" for r in st["matrix"])


def test_macd_rsi_trigger_prices_and_plan():
    rng = np.random.default_rng(3)
    c = 100 * np.exp(np.cumsum(rng.normal(0.002, 0.015, 300)))
    df = frame(c)
    close = df["close"]
    for n, t in [(6, 30), (6, 70), (12, 50)]:
        p = ta.rsi_target_price(close, n, t)
        nxt = pd.concat([close, pd.Series([p], index=[close.index[-1] + pd.Timedelta(days=1)])])
        assert abs(float(ta.rsi(nxt, n).iloc[-1]) - t) < 0.05
    m = ta.macd_cross_price(close)
    nxt = pd.concat([close, pd.Series([m["cross"]], index=[close.index[-1] + pd.Timedelta(days=1)])])
    dif = ta.ema(nxt, 12) - ta.ema(nxt, 26)
    assert abs(float(dif.iloc[-1] - ta.ema(dif, 9).iloc[-1])) < 0.01
    r = ta.macd_rsi_combo(df)
    assert r["regime"] in ("強勢多頭加速", "動能減速", "震盪", "空頭加速", "空頭減速") and r["plan"]["state"]
    up = ta.macd_rsi_combo(frame(np.linspace(100, 200, 200)))
    assert up["plan"]["state"] == "多頭等回調" and up["plan"]["buy_limit"] < up["close"]
    assert abs(up["plan"]["stop"] - up["plan"]["buy_limit"] * 0.93) < 0.02


def test_long_swing_states():
    up = frame(np.linspace(100, 300, 400), vol=np.r_[np.full(399, 1_000_000), 1_000_000])
    r = ta.long_swing(up)
    assert r["above_ma200"] and r["state"] in ("持有中", "可進場", "空手觀望")
    # yfinance 的索引精度可能是秒，台股是微秒：不能因為 dtype 不同而失敗
    adr = pd.Series(np.linspace(30, 90, 400), index=up.index.astype("datetime64[s]"))
    fx = pd.Series(31.0, index=up.index.astype("datetime64[s]"))
    assert ta.long_swing(up, adr, fx, 5)["state"]
    dn = frame(np.linspace(300, 100, 400))
    r = ta.long_swing(dn)
    assert not r["above_ma200"] and r["state"] in ("空手觀望", "持有中") and "只驗證過台積電" in r["text"]




def test_stock_options_chain():
    rows = []
    for k in range(2300, 2800, 50):
        for cp in ("call", "put"):
            rows.append({"date": "2026-10-01", "contract_date": "202610", "strike_price": k, "call_put": cp,
                         "open_interest": 60, "volume": 3 if k == 2550 else 0, "close": 40 if k == 2550 else 0,
                         "settlement_price": 35, "trading_session": "position"})
    rows.append({"date": "2026-10-01", "contract_date": "202611", "strike_price": 2550, "call_put": "call",
                 "open_interest": 10, "close": 90, "settlement_price": 90, "trading_session": "position"})
    ch = ta.stock_options(rows, spot=2540)["chain"]
    assert ch["contract"] == "202610" and ch["days_to_expiry"] == 20
    assert len(ch["rows"]) == 9 and [r["strike"] for r in ch["rows"] if r["atm"]] == [2550.0]
    atm = next(r for r in ch["rows"] if r["atm"])
    assert atm["call"]["close"] == 40 and atm["call"]["volume"] == 3
    assert ch["rows"][0]["put"]["close"] is None and ch["rows"][0]["put"]["settle"] == 35


def _m15_days(paths, start="2026-09-01"):
    ds = pd.bdate_range(start, periods=len(paths))
    bars = pd.concat([intraday_day(str(d.date()), p) for d, p in zip(ds, paths)])
    daily = daily_for([(str(d.date()), float(p[-1])) for d, p in zip(ds, paths)])
    return bars, daily


def test_momentum15_trend_day_bull():
    flat = [[100, 100.5, 99.5, 100]] * 4
    bars, daily = _m15_days(flat + [[100, 101, 102, 103, 104, 105]])
    m = ta.momentum15(bars, daily)
    assert m["date"] == "2026-09-07"
    assert m["time"] == "13:15" and m["close"] == 105.0       # 最後一根併入日線收盤
    assert m["tone"] == "bull" and m["score"] >= 3 and m["state"] == "強勢多頭"
    assert {c["key"] for c in m["components"]} == {"vwap", "ma20", "macd", "rsi", "orb"}
    assert any("突破開盤區間" in e["text"] for e in m["events"])
    assert len(m["bars"]) == 5 * 18 and m["days"][0]["end_state"] == "強勢多頭"
    assert all(k in m["bars"][-1] for k in ("ma5", "ma", "ma30"))
    assert m["days"][0]["bull_bars"] > m["days"][0]["bear_bars"]


def test_momentum15_trend_day_bear_and_short_input():
    flat = [[100, 100.5, 99.5, 100]] * 4
    bars, daily = _m15_days(flat + [[100, 99, 98, 97, 96, 95]])
    m = ta.momentum15(bars, daily)
    assert m["tone"] == "bear" and m["score"] <= -3
    assert any("跌破 VWAP" in e["text"] or "跌破開盤區間" in e["text"] for e in m["events"])
    assert ta.momentum15(bars.iloc[:60], daily) == {}
    assert ta.momentum15(pd.DataFrame(), daily) == {}


def test_momentum15_edges_open_close_read():
    flat = [[100, 100.5, 99.5, 100]] * 4
    bars, daily = _m15_days(flat + [[98, 100, 101, 102, 103]])   # 跳空開低後一路拉
    e = ta.momentum15(bars, daily)["edges"]
    assert e["open"]["gap_pct"] == -2.0 and e["open"]["label"] == "開低走高" and e["open"]["tone"] == "bull"
    assert any("站在開盤 K 高點" in r for r in e["open"]["reads"])
    assert e["close"]["tone"] in ("bull", "neutral") and e["close"]["day_pos"] >= 0.8
    assert e["history"][0]["date"] == e["date"] and e["history"][1]["next_gap"] == -2.0
    assert e["stats"]["next_gap_after_close"]["neutral"]["n"] >= 1


def _fsw_inputs(last_tsm_pct, last_dxy_pct, n=120):
    idx = pd.bdate_range("2026-04-01", periods=n)
    px = pd.DataFrame({"close": 1000.0, "open": 1000.0, "high": 1000.0, "low": 1000.0, "volume": 3e7}, index=idx)
    rng = np.random.default_rng(3)
    days = [{"date": str(d.date()), "foreign": int(v)} for d, v in zip(idx, rng.normal(0, 5000, n))]
    us = idx  # 美股日與台股日相同；最後一個美股收盤與最後一個台股日同日 → 盤前模式
    tsm = pd.Series(100.0, index=us); tsm.iloc[-1] = 100 * (1 + last_tsm_pct / 100)
    dxy = pd.Series(100.0, index=us); dxy.iloc[-1] = 100 * (1 + last_dxy_pct / 100)
    return px, days, tsm, dxy


def test_foreign_sell_warning_pre_open_high_and_buy():
    px, days, tsm, dxy = _fsw_inputs(-4.0, 0.6)
    w = ta.foreign_sell_warning(px, days, tsm, dxy)
    assert w["mode"] == "pre_open" and w["target_date"] > w["prev_date"]
    assert w["tier"] == "高" and w["tone"] == "bear" and w["pred_bn"] < 0
    assert w["tsm_pct"] == -4.0 and w["us_sessions"] == 1
    assert len(w["history"]) >= 5 and set(w["stats"]) == {"high", "mid", "low", "buy"}
    px, days, tsm, dxy = _fsw_inputs(3.0, -0.4)
    w2 = ta.foreign_sell_warning(px, days, tsm, dxy)
    assert w2["tier_key"] == "buy" and w2["tier"] == "低（偏多）" and w2["tone"] == "neutral"   # 賣壓低，不是買訊號


def test_foreign_sell_warning_settled_and_holiday_accumulates():
    px, days, tsm, dxy = _fsw_inputs(-2.0, 0.0)
    # 美股最後一天早於台股最後一天 → 已收盤對照模式
    w = ta.foreign_sell_warning(px, days, tsm.iloc[:-1], dxy.iloc[:-1])
    assert w["mode"] == "settled" and "actual_bn" in w and w["target_date"] == str(px.index[-1].date())
    # 台股休市 2 天（美股照開）：TSM 連跌兩天要累計
    px, days, tsm, dxy = _fsw_inputs(0.0, 0.0)
    tsm.iloc[-2], tsm.iloc[-1] = 98.0, 96.04
    w = ta.foreign_sell_warning(px.iloc[:-2], days[:-2], tsm, dxy)
    assert w["mode"] == "pre_open" and w["us_sessions"] == 3 and abs(w["tsm_pct"] + 3.96) < 0.01
    assert ta.foreign_sell_warning(px, days, None, dxy) == {}


def test_foreign_sell_warning_night_and_postmarket():
    px, days, tsm, dxy = _fsw_inputs(-1.0, 0.0)
    last = px.index[-1]
    target = last + pd.offsets.BDay(1)
    rows = []
    for d in list(px.index[-5:]):   # 日盤
        rows.append({"date": str(d.date()), "contract_date": "202611", "trading_session": "position", "close": 46000.0, "volume": 90000})
    rows.append({"date": str(target.date()), "contract_date": "202611", "trading_session": "after_market", "close": 45540.0, "volume": 30000})
    rows.append({"date": str(target.date()), "contract_date": "202612", "trading_session": "after_market", "close": 1.0, "volume": 10})
    night = ta.night_session(rows)
    assert abs(night.loc[target, "night_pct"] + 1.0) < 1e-9
    post = {"us_date": str(tsm.index[-1].date()), "reg_close": 99.0, "last": 96.0, "time_et": "17:15", "pct": -3.0}
    w = ta.foreign_sell_warning(px, days, tsm, dxy, night, post)
    assert w["model"] == "night" and w["night_pct"] == -1.0 and w["post_pct"] == -3.0
    assert set(w["contrib"]) == {"TSM", "美元指數", "昨日外資", "夜盤", "常數"}
    assert abs(w["contrib"]["TSM"] - 0.135 * (-4.0)) < 0.01        # 盤後併入 TSM
    base = ta.foreign_sell_warning(px, days, tsm, dxy)              # 沒有夜盤 → 備援模型
    assert base["model"] == "basic" and base["post_pct"] is None and w["pred_z"] < base["pred_z"]
    stale = dict(post, us_date="2000-01-01")                         # 盤後日期不符 → 不採用
    assert ta.foreign_sell_warning(px, days, tsm, dxy, night, stale)["post_pct"] is None


def test_overnight_gap_pre_open_and_settled():
    idx = pd.bdate_range("2026-01-01", periods=300)
    rng = np.random.default_rng(5)
    sox = pd.Series(100 * np.cumprod(1 + rng.normal(0, 0.02, len(idx))), index=idx)
    close = pd.Series(1000 * np.cumprod(1 + rng.normal(0, 0.01, len(idx))), index=idx)
    df = pd.DataFrame({"open": close.shift(1).fillna(1000) * (1 + rng.normal(0, 0.003, len(idx))), "close": close})
    sox_pre = sox.copy(); sox_pre.loc[idx[-1] + pd.offsets.BDay(1)] = sox.iloc[-1] * 0.96   # 美股多一天、跌 4%
    o = ta.overnight_gap(sox_pre, {"taiex": df, "2330": df})
    it = o["items"]["2330"]
    # 與回測定義一致：從「台股最後一天開盤前的美股收盤」累計到最新美股收盤（含與台股同日、台股收盤後才收的那天）
    exp = (sox_pre.iloc[-1] / sox_pre.iloc[-3] - 1) * 100
    assert it["mode"] == "pre_open" and abs(it["sox_pct"] - exp) < 0.01 and it["us_sessions"] == 2
    assert abs(it["pred_gap_pct"] - (ta.GAP_MODEL["2330"]["a"] + ta.GAP_MODEL["2330"]["b"] * exp)) < 0.01
    assert it["band_pct"][0] < it["pred_gap_pct"] < it["band_pct"][1] and len(it["history"]) >= 5
    o2 = ta.overnight_gap(sox.iloc[:-1], {"taiex": df})   # 最新美股收盤早於台股最後一天 → 已收盤模式（同日的美股收盤在台股收盤之後，仍算盤前）
    t = o2["items"]["taiex"]
    assert t["mode"] == "settled" and "actual" in t and set(t["actual"]) == {"gap_pct", "intra_pct", "ret_pct", "in_band"}
    assert ta.overnight_gap(None, {"taiex": df}) == {}


def test_momentum15_year_line():
    flat = [[100, 100.5, 99.5, 100]] * 4
    bars, daily5 = _m15_days(flat + [[100, 101, 102, 103, 104, 105]])
    assert ta.momentum15(bars, daily5)["year_line"] is None          # 不足 240 日
    idx = pd.bdate_range(end=daily5.index[-1], periods=300)
    closes = np.linspace(50, 104, 300); closes[-1] = 105.0
    daily = pd.DataFrame({"open": closes, "high": closes, "low": closes, "close": closes, "volume": 1e6}, index=idx)
    y = ta.momentum15(bars, daily)["year_line"]
    exp = closes[-240:].mean()
    assert abs(y["ma240"] - round(exp, 2)) < 0.01 and y["slope"] == "上揚"
    assert y["deduct"] == round(closes[-240], 2) and y["gap_pct"] > 0
    assert abs(y["next_ma_if_flat"] - (exp + (105 - closes[-240]) / 240)) < 0.01


def test_adr_night_gap():
    import numpy as np
    idx = pd.bdate_range("2026-01-05", periods=80)
    rng = np.random.default_rng(1)
    adr_r = rng.normal(0, 2, len(idx))
    tsm = pd.Series(100 * np.cumprod(1 + adr_r / 100), index=idx - pd.Timedelta(hours=10))  # 美股收盤在台股日前一晚
    tsm.index = tsm.index.normalize() - pd.offsets.BDay(0)
    night = pd.DataFrame({"night_pct": rng.normal(0, 1, len(idx))}, index=idx)
    close = pd.Series(1000.0, index=idx)
    opn = close * (1 + (0.03 + 0.2 * adr_r + 0.96 * night["night_pct"].values) / 100)
    px = pd.DataFrame({"open": opn, "close": close})
    # 已收盤模式：最新 ADR 收盤早於台股最後一天
    tsm_s = pd.Series(tsm.values, index=idx - pd.offsets.BDay(1))
    o = ta.adr_night_gap(px, tsm_s.iloc[:-1], night)
    assert o["mode"] == "settled" and o["model"] == "adr_night" and o["actual"] is not None
    assert o["band_pct"] is not None and len(o["history"]) >= 5
    # 盤前模式：多一筆 ADR 收盤；夜盤尚未公布 → 只用 ADR
    tsm_pre = pd.concat([tsm_s, pd.Series([tsm_s.iloc[-1] * 0.97], index=[idx[-1]])])
    p = ta.adr_night_gap(px, tsm_pre, night)
    assert p["mode"] == "pre_open" and p["model"] == "adr_only" and p["night_pct"] is None
    assert abs(p["adr_pct"] + 3.0) < 1e-6 and p["pred_gap_pct"] < 0
    # 夜盤已公布 → ADR＋夜盤
    night2 = pd.concat([night, pd.DataFrame({"night_pct": [-1.0]}, index=[p and pd.Timestamp(p["target_date"])])])
    q = ta.adr_night_gap(px, tsm_pre, night2)
    assert q["model"] == "adr_night" and q["night_pct"] == -1.0
    assert abs(q["pred_gap_pct"] - round(0.0305 + 0.2170 * -3.0 + 0.9639 * -1.0, 2)) < 0.011
    assert ta.adr_night_gap(px, None, night) == {}


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ALL TESTS PASSED")
