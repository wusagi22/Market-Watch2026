import numpy as np
import pandas as pd

import price_action as pa


def bars(closes, wick=0.3, opens=None):
    c = np.asarray(closes, float)
    o = np.r_[c[0], c[:-1]] if opens is None else np.asarray(opens, float)
    idx = pd.bdate_range("2025-01-01", periods=len(c))
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) + wick, "low": np.minimum(o, c) - wick,
                         "close": c, "volume": 1000}, index=idx)


def random_walk(n=400, seed=7):
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.015, n)))
    o = np.r_[c[0], c[:-1]] * (1 + rng.normal(0, 0.003, n))
    hi = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.006, n)))
    lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.006, n)))
    return pd.DataFrame({"open": o, "high": hi, "low": lo, "close": c, "volume": 1}, index=pd.bdate_range("2024-01-01", periods=n))


def test_no_lookahead_signals_identical_on_prefix():
    """核心保證：截斷資料後，截斷點以前的訊號與型態必須完全相同（任何未來函數都會破壞這點）。"""
    for seed in (1, 7, 42):
        df = random_walk(seed=seed)
        full = pa.analyze(df)
        assert len(full["signals"]) > 5          # 確保測試有實際內容
        for cut in (120, 200, 333):
            part = pa.analyze(df.iloc[:cut])
            fs = full["signals"]
            fs = fs[fs["bar_index"] < cut].reset_index(drop=True)
            pd.testing.assert_frame_equal(fs, part["signals"].reset_index(drop=True))
            fp = [x for x in full["patterns"] if x["armed_at"] < cut]
            assert [(x["pattern"], x["side"], x["armed_at"]) for x in fp] == \
                   [(x["pattern"], x["side"], x["armed_at"]) for x in part["patterns"]]
            cols = ["ema", "atr", "regime", "trend", "bar", "H", "L"]
            pd.testing.assert_frame_equal(full["features"][cols].iloc[:cut], part["features"][cols])


def test_swings_confirm_k_bars_later():
    df = random_walk(seed=3)
    for s in pa.swing_points(pa.features(df), 2):
        assert s["conf"] == s["i"] + 2


UP = list(np.linspace(100, 130, 40))
# 回檔兩段：127.5 起回檔 → 129.2 越過前高 = H1 → 再跌 → 126.8 收高的多方訊號棒 → 128.5 越過其高點 = H2
PB = [129, 127.5, 129.2, 127, 126, 126.8]


def test_h2_in_uptrend_triggers_long():
    df = bars(UP + PB + [128.5])
    res = pa.analyze(df)
    f = res["features"]
    assert list(f["H"].iloc[-5:]) == [1, 0, 0, 0, 2]
    last = res["signals"].iloc[-1]
    assert last["setup"] == "H2" and last["side"] == "long" and last["bar_index"] == len(df) - 1
    assert last["entry"] == f["high"].iloc[-2] and last["stop"] == f["low"].iloc[-2]   # buy stop 在訊號棒高點、停損在其低點


def test_bear_signal_bar_is_not_a_buy_signal():
    df = bars(UP + PB[:-1] + [128.5])        # 訊號棒是收在低檔的空方棒
    s = pa.analyze(df)["signals"]
    assert s.empty or s.iloc[-1]["bar_index"] != len(df) - 1


def leg(a, b, n):
    return list(np.linspace(a, b, n + 1))[1:]


def test_double_bottom_needs_allow_counter_in_downtrend():
    df = bars(list(np.linspace(130, 100, 35)) + [102, 104.5, 106, 104, 102, 100.3, 101.2, 103, 104.5], wick=0.4)
    assert any(p["pattern"] == "DB" for p in pa.analyze(df)["patterns"])
    assert pa.analyze(df)["signals"].pipe(lambda s: s.empty or "DB" not in set(s["setup"]))   # 預設擋逆勢
    loose = pa.analyze(df, {"allow_counter": True})["signals"]
    assert "DB" in set(loose["setup"])


def test_major_trend_reversal_bottom():
    path = [130] + leg(130, 112, 12) + leg(112, 115, 3) + leg(115, 100, 10) + leg(100, 117, 8) + leg(117, 102.5, 7) \
        + [103.5, 105, 107]
    res = pa.analyze(bars(path, wick=0.4))
    mtr = [p for p in res["patterns"] if p["pattern"] == "MTR" and p["side"] == 1]
    assert mtr and mtr[-1]["trend_low"] < mtr[-1]["stop"]           # 回測是更高的低點
    assert "MTR" in set(res["signals"]["setup"])


def test_climax_signal_bar_rejected():
    base = bars(UP + PB + [128.5])
    big = base.copy()
    big.iloc[-2, big.columns.get_loc("high")] += 8      # 訊號棒變成超長高潮棒
    big.iloc[-2, big.columns.get_loc("low")] -= 8
    s = pa.analyze(big)["signals"]
    assert s.empty or s.iloc[-1]["bar_index"] != len(big) - 1


def test_counter_trend_filter():
    df = random_walk(seed=7)
    strict = pa.analyze(df)["signals"]
    loose = pa.analyze(df, {"allow_counter": True})["signals"]
    assert len(loose) >= len(strict)


def test_evaluate_same_bar_stop_is_loss():
    res = pa.analyze(random_walk(seed=1))
    sig = res["signals"].iloc[[0]].copy()
    t = int(sig["bar_index"].iat[0])
    f = res["features"].copy()
    side = 1 if sig["side"].iat[0] == "long" else -1
    if side == 1:
        f.iloc[t, f.columns.get_loc("low")] = sig["stop"].iat[0] - 1
    else:
        f.iloc[t, f.columns.get_loc("high")] = sig["stop"].iat[0] + 1
    ev = pa.evaluate({**res, "features": f, "signals": sig})
    assert ev["trades"] == 1 and ev["avg_r"] == -1.0


def test_no_edge_on_random_walk():
    """沒有漂移的隨機漫步不可能有優勢：若某個濾網在這裡顯著賺錢，代表它偷看了未來。"""
    rs = {False: [], True: []}
    for seed in range(5):
        rng = np.random.default_rng(seed)
        n = 2500
        c = 100 * np.exp(np.cumsum(rng.normal(0, 0.015, n)))
        o = np.r_[c[0], c[:-1]] * (1 + rng.normal(0, 0.003, n))
        df = pd.DataFrame({"open": o, "high": np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.006, n))),
                           "low": np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.006, n))), "close": c},
                          index=pd.bdate_range("2010-01-01", periods=n))
        res = pa.analyze(df)
        for cc in (False, True):
            ev = pa.evaluate(res, close_confirm=cc, return_trades=True)
            rs[cc].append(ev["trade_list"]["r"])
    for cc, parts in rs.items():
        r = pd.concat(parts)
        tstat = r.mean() / (r.std() / np.sqrt(len(r)))
        assert len(r) > 300 and tstat < 2, (cc, len(r), r.mean(), tstat)


def test_decision_ladder_has_no_lookahead():
    """決策流程在第 i 根的判讀，必須和只拿到第 i 根為止的資料時完全一樣。"""
    import pa_decision as pdl
    df = random_walk(n=260, seed=11)
    full = pa.analyze(df)
    for i in (80, 150, 220, 259):
        part = pa.analyze(df.iloc[:i + 1])
        assert pdl.ladder(full, i) == pdl.ladder(part, i)


def test_decision_ladder_shape():
    import pa_decision as pdl
    L = pdl.ladder(pa.analyze(random_walk(seed=5)))
    assert [s["q"] for s in L["steps"]] == ["市場狀態", "趨勢 or 區間？", "第幾次測試？", "有沒有突破？", "突破後有沒有回測？",
                                            "回測守住還是失敗？", "形成什麼架構？", "Entry / Stop / Target"]
    assert L["decision"]["action"] in {"LONG", "SHORT", "WAIT", "PREP_LONG", "PREP_SHORT"}
    assert (L["plan"] is None) == (L["decision"]["action"] == "WAIT")


def test_decision_ladder_is_json_serializable():
    import json

    import pa_decision as pdl
    for seed in (1, 5, 11, 42):
        res = pa.analyze(random_walk(seed=seed))
        for i in range(40, len(res["features"]), 7):
            json.dumps(pdl.ladder(res, i))
