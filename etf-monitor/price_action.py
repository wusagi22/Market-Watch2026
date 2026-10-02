# ============================================================
# price_action.py — Al Brooks 價格行為：型態辨識 + 右側確認進場濾網
#
# 參考 AxisJu/price-action-skills 的概念重新實作（未複製其程式碼），並修正其限制：
#   1. 無未來函數：所有判斷只用到「當根 K 棒為止」的資料；擺盪點在右側 k 根收完後才算成立。
#   2. 回檔計數（H1/H2、L1/L2）用帶遲滯的趨勢方向，不會因回檔跌破 EMA 就清零。
#   3. 補上雙重頂/底、楔形（含趨勢前提）、突破回測、Major Trend Reversal。
#   4. 型態只負責「位置／架構」，進場一律要通過訊號棒品質 + 觸價（buy stop）+ 風險上限的右側確認。
#
# 用法：
#   from price_action import analyze, evaluate
#   res = analyze(df)            # df: open/high/low/close(/volume)，日期為 index
#   res["signals"]               # 每筆進場：日期、方向、架構、進場、停損、目標、品質
#   evaluate(res)                # 以 R 倍數統計勝率／期望值（保守：同根同時觸及停損與目標算停損）
#   python price_action.py --stock 2330      # 用 data/tw-semis.json 的日 K 跑一次
# ============================================================

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

PARAMS = {
    "ema": 20,             # Brooks 慣用 20 EMA
    "atr": 14,
    "swing_k": 2,          # 擺盪點：左右各 k 根；右側 k 根收完才成立
    "arm_bars": 10,        # 型態成立後，等待進場訊號的最長根數
    "tol_atr": 0.5,        # 雙重頂/底兩個點的價差容忍（ATR 倍數）
    "wedge_span": 40,      # 楔形三推的最長跨度
    "bo_lookback": 20,     # 突破：收盤站上前 N 根最高
    "max_risk_atr": 2.5,   # 進場到停損超過幾個 ATR 就放棄
    "climax_rel": 2.5,     # 訊號棒長度 > 近 20 根均幅的倍數 → 視為高潮棒，不追
    "rr": 2.0,             # 評估用目標：2R
    "time_stop": 20,       # 評估用時間停損（根）
    "allow_counter": False,  # 趨勢中的逆勢型態（DB/DT/Wedge/BO-PB 逆勢）預設不做；MTR 本身就是逆勢架構，不受限
}

# 同一根同時有多個架構時，記錄全部，主架構依此優先順序
PRIORITY = ["MTR", "DB", "DT", "Wedge", "BO-PB", "H2", "L2", "H1", "L1"]


# ------------------------------------------------------------------ 特徵
def features(df: pd.DataFrame, p: dict = PARAMS) -> pd.DataFrame:
    d = df[["open", "high", "low", "close"]].astype(float).copy()
    o, h, l, c = d["open"], d["high"], d["low"], d["close"]
    rng = h - l
    safe = rng.where(rng > 0)
    d["body_pct"] = ((c - o).abs() / safe).fillna(0.0)
    d["close_pos"] = ((c - l) / safe).fillna(0.5)            # 收盤在 K 棒區間的位置：1＝收最高
    tr = pd.concat([rng, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    d["atr"] = tr.ewm(alpha=1 / p["atr"], adjust=False).mean()
    d["ema"] = c.ewm(span=p["ema"], adjust=False).mean()
    d["ema50"] = c.ewm(span=50, adjust=False).mean()
    hi20, lo20 = h.rolling(20, min_periods=5).max(), l.rolling(20, min_periods=5).min()
    d["pos20"] = ((c - lo20) / (hi20 - lo20).where(hi20 > lo20)).fillna(0.5)   # 近 20 根區間內的位置：0＝底、1＝頂
    d["rel_rng"] = rng / rng.rolling(20, min_periods=5).mean().shift()   # 相對近期均幅（不含當根）
    d["ema_slope"] = (d["ema"] - d["ema"].shift(5)) / (5 * d["atr"])     # 每根 EMA 移動幾個 ATR
    d["above"] = (c > d["ema"]).astype(float).rolling(20, min_periods=10).mean()

    bull, bear = c > o, c < o
    d["bar"] = np.select(
        [bull & (d["body_pct"] >= 0.5) & (d["close_pos"] >= 0.75),
         bear & (d["body_pct"] >= 0.5) & (d["close_pos"] <= 0.25),
         d["body_pct"] < 0.3,
         bull & (d["body_pct"] >= 0.4),
         bear & (d["body_pct"] >= 0.4)],
        ["bull_strong", "bear_strong", "doji", "bull", "bear"], "range")

    move3 = (c - c.shift(3)) / d["atr"]
    spike_up = ((d["bar"] == "bull_strong").rolling(3).sum() >= 2) & (move3 >= 2)
    spike_dn = ((d["bar"] == "bear_strong").rolling(3).sum() >= 2) & (move3 <= -2)
    ch_up = (d["above"] >= 0.7) & (d["ema_slope"] > 0.05)
    ch_dn = (d["above"] <= 0.3) & (d["ema_slope"] < -0.05)
    d["regime"] = np.select([spike_up, spike_dn, ch_up, ch_dn],
                            ["bull_spike", "bear_spike", "bull_channel", "bear_channel"], "range")
    raw = pd.Series(np.select([spike_up | ch_up, spike_dn | ch_dn], [1, -1], 0), index=d.index)
    # 遲滯：方向訊號消失後沿用最多 10 根（回檔期間不會立刻變成「無趨勢」）
    d["trend"] = raw.replace(0, np.nan).ffill(limit=10).fillna(0).astype(int)
    return d


# ------------------------------------------------------------------ 擺盪點
def swing_points(d: pd.DataFrame, k: int) -> list[dict]:
    """左側嚴格大於（避免平頂重複）、右側大於等於。conf＝成立（可被使用）的那根。"""
    h, l = d["high"].to_numpy(), d["low"].to_numpy()
    out = []
    for i in range(k, len(d) - k):
        if h[i] > h[i - k:i].max() and h[i] >= h[i + 1:i + k + 1].max():
            out.append({"kind": "H", "i": i, "conf": i + k, "price": float(h[i])})
        if l[i] < l[i - k:i].min() and l[i] <= l[i + 1:i + k + 1].min():
            out.append({"kind": "L", "i": i, "conf": i + k, "price": float(l[i])})
    return out


# ------------------------------------------------------------------ 主流程
def analyze(df: pd.DataFrame, params: dict | None = None) -> dict:
    p = {**PARAMS, **(params or {})}
    d = features(df, p)
    n = len(d)
    if n < 30:
        return {"features": d, "signals": pd.DataFrame(), "patterns": [], "armed": [], "armed_by_bar": [[] for _ in range(n)],
                "swings": [], "params": p}
    o, h, l, c = (d[x].to_numpy() for x in ("open", "high", "low", "close"))
    atr, trend, regime = d["atr"].to_numpy(), d["trend"].to_numpy(), d["regime"].to_numpy()
    idx = d.index
    sw = swing_points(d, p["swing_k"])
    by_conf: dict[int, list[dict]] = {}
    for s in sw:
        by_conf.setdefault(s["conf"], []).append(s)

    highs: list[dict] = []
    lows: list[dict] = []
    armed: list[dict] = []          # 等待右側確認的型態
    patterns: list[dict] = []       # 所有偵測到的型態（含未觸發）
    signals: list[dict] = []
    H = np.zeros(n, int)
    armed_by_bar: list[list[dict]] = [[] for _ in range(n)]   # 每根收完時仍在等待確認的型態（決策流程用）
    L = np.zeros(n, int)
    hc = lc = 0
    in_pb_up = in_pb_dn = False
    t_high, t_low = -math.inf, math.inf
    last_bull_spike = last_bear_spike = -999

    def arm(kind, side, t, stop, target=None, **info):
        s = {"pattern": kind, "side": side, "armed_at": t, "expires": t + p["arm_bars"],
             "stop": float(stop), "target": None if target is None else float(target), **info}
        armed.append(s)
        patterns.append({**s, "date": str(idx[t].date()) if hasattr(idx[t], "date") else str(idx[t])})

    for t in range(n):
        if regime[t] == "bull_spike":
            last_bull_spike = t
        if regime[t] == "bear_spike":
            last_bear_spike = t

        # --- 1. 這根收完後才成立的擺盪點 → 型態偵測（只用已成立的點）
        for s in by_conf.get(t, []):
            (highs if s["kind"] == "H" else lows).append(s)
            a = atr[t]
            if s["kind"] == "L" and len(lows) >= 2:
                l1, l2 = lows[-2], lows[-1]
                mid = [x for x in highs if l1["i"] < x["i"] < l2["i"]]
                neck = max((x["price"] for x in mid), default=None)
                # 雙重底：兩低點相近、中間反彈至少 1 ATR、相隔 ≥ 5 根
                if (neck is not None and l2["i"] - l1["i"] >= 5 and abs(l2["price"] - l1["price"]) <= p["tol_atr"] * a
                        and neck - max(l1["price"], l2["price"]) >= a):
                    low = min(l1["price"], l2["price"])
                    nk = max(mid, key=lambda x: x["price"])
                    arm("DB", 1, t, low, neck + (neck - low), neckline=neck,
                        geo={"pts": [[l1["i"], l1["price"]], [l2["i"], l2["price"]]],
                             "lines": [[l1["i"], low, l2["i"], low], [nk["i"], neck, t, neck]]})
                # MTR 底：先有空頭趨勢 → 反彈突破前一個下降高點並站上 EMA（趨勢線被破）→ 回測不破太多（更高低點或小幅更低）
                prior = [x for x in highs if x["i"] < l1["i"]]
                if neck is not None and prior and (trend[max(0, l1["i"] - 5):l1["i"] + 1] == -1).any():
                    lh = prior[-1]["price"]
                    broke = any(c[j] > lh and c[j] > d["ema"].iat[j] for j in range(l1["i"] + 1, l2["i"]))
                    if broke and l1["price"] - 0.5 * a <= l2["price"] < neck:
                        arm("MTR", 1, t, l2["price"], neck, trend_low=l1["price"], broken_high=lh,
                            geo={"pts": [[l1["i"], l1["price"]], [l2["i"], l2["price"]]],
                                 "lines": [[prior[-1]["i"], lh, l2["i"], lh]]})
            if s["kind"] == "L" and len(lows) >= 3:
                p1, p2, p3 = lows[-3:]
                mo = [x for x in highs if p1["i"] < x["i"] < p3["i"]]
                mids = [x["price"] for x in mo]
                # 楔形底：三推創低、跨度有限、中間高點也在下降、且是在空頭脈絡中
                if (p1["price"] > p2["price"] > p3["price"] and p3["i"] - p1["i"] <= p["wedge_span"]
                        and len(mids) >= 2 and mids[0] > mids[-1] and (trend[p1["i"]:p3["i"] + 1] == -1).any()):
                    top = max(mids)
                    arm("Wedge", 1, t, p3["price"], top, decel=bool(p2["price"] - p3["price"] < p1["price"] - p2["price"]),
                        geo={"pts": [[x["i"], x["price"]] for x in (p1, p2, p3)],
                             "lines": [[p1["i"], p1["price"], p3["i"], p3["price"]], [mo[0]["i"], mo[0]["price"], mo[-1]["i"], mo[-1]["price"]]]})
            if s["kind"] == "H" and len(highs) >= 2:
                h1, h2 = highs[-2], highs[-1]
                mid = [x for x in lows if h1["i"] < x["i"] < h2["i"]]
                neck = min((x["price"] for x in mid), default=None)
                if (neck is not None and h2["i"] - h1["i"] >= 5 and abs(h2["price"] - h1["price"]) <= p["tol_atr"] * a
                        and min(h1["price"], h2["price"]) - neck >= a):
                    hi = max(h1["price"], h2["price"])
                    nk = min(mid, key=lambda x: x["price"])
                    arm("DT", -1, t, hi, neck - (hi - neck), neckline=neck,
                        geo={"pts": [[h1["i"], h1["price"]], [h2["i"], h2["price"]]],
                             "lines": [[h1["i"], hi, h2["i"], hi], [nk["i"], neck, t, neck]]})
                prior = [x for x in lows if x["i"] < h1["i"]]
                if neck is not None and prior and (trend[max(0, h1["i"] - 5):h1["i"] + 1] == 1).any():
                    hl = prior[-1]["price"]
                    broke = any(c[j] < hl and c[j] < d["ema"].iat[j] for j in range(h1["i"] + 1, h2["i"]))
                    if broke and neck < h2["price"] <= h1["price"] + 0.5 * a:
                        arm("MTR", -1, t, h2["price"], neck, trend_high=h1["price"], broken_low=hl,
                            geo={"pts": [[h1["i"], h1["price"]], [h2["i"], h2["price"]]], "lines": [[prior[-1]["i"], hl, h2["i"], hl]]})
            if s["kind"] == "H" and len(highs) >= 3:
                p1, p2, p3 = highs[-3:]
                mo = [x for x in lows if p1["i"] < x["i"] < p3["i"]]
                mids = [x["price"] for x in mo]
                if (p1["price"] < p2["price"] < p3["price"] and p3["i"] - p1["i"] <= p["wedge_span"]
                        and len(mids) >= 2 and mids[0] < mids[-1] and (trend[p1["i"]:p3["i"] + 1] == 1).any()):
                    arm("Wedge", -1, t, p3["price"], min(mids), decel=bool(p3["price"] - p2["price"] < p2["price"] - p1["price"]),
                        geo={"pts": [[x["i"], x["price"]] for x in (p1, p2, p3)],
                             "lines": [[p1["i"], p1["price"], p3["i"], p3["price"]], [mo[0]["i"], mo[0]["price"], mo[-1]["i"], mo[-1]["price"]]]})

        # --- 2. 突破：強勢趨勢棒收盤站上前 N 根最高 → 下一根起等回測
        lb = p["bo_lookback"]
        if t >= lb:
            prev_hi, prev_lo = h[t - lb:t].max(), l[t - lb:t].min()
            bo_live = {x["side"] for x in armed if x["pattern"] == "BO-PB"}   # 急漲中連續突破只算第一次
            if c[t] > prev_hi and d["bar"].iat[t] == "bull_strong" and 1 not in bo_live:
                ih = t - lb + int(np.argmax(h[t - lb:t]))
                arm("BO-PB", 1, t, l[t], level=float(prev_hi), pb_low=float(l[t]),
                    geo={"pts": [[t, float(h[t])]], "lines": [[ih, float(prev_hi), t, float(prev_hi)]]})
            if c[t] < prev_lo and d["bar"].iat[t] == "bear_strong" and -1 not in bo_live:
                il = t - lb + int(np.argmin(l[t - lb:t]))
                arm("BO-PB", -1, t, h[t], level=float(prev_lo), pb_high=float(h[t]),
                    geo={"pts": [[t, float(l[t])]], "lines": [[il, float(prev_lo), t, float(prev_lo)]]})

        # --- 3. 回檔計數 H/L（Brooks：回檔中某根高點越過前一根高點 = H1，第二次 = H2）
        if t > 0:
            if trend[t] == 1:
                if h[t] > t_high:
                    t_high, hc, in_pb_up = h[t], 0, False
                elif h[t] < h[t - 1]:
                    in_pb_up = True
                elif in_pb_up and h[t] > h[t - 1]:
                    hc += 1
                    H[t], in_pb_up = hc, False
            else:
                t_high, hc, in_pb_up = -math.inf, 0, False
            if trend[t] == -1:
                if l[t] < t_low:
                    t_low, lc, in_pb_dn = l[t], 0, False
                elif l[t] > l[t - 1]:
                    in_pb_dn = True
                elif in_pb_dn and l[t] < l[t - 1]:
                    lc += 1
                    L[t], in_pb_dn = lc, False
            else:
                t_low, lc, in_pb_dn = math.inf, 0, False

        # --- 4. 型態失效 / 過期；突破回測追蹤回檔低點
        keep = []
        for s in armed:
            if t > s["expires"]:
                continue
            if s["pattern"] == "BO-PB" and t > s["armed_at"]:
                if s["side"] == 1:
                    s["pb_low"] = min(s["pb_low"], l[t])
                    s["stop"] = s["pb_low"]
                    if l[t] < s["level"] - 0.5 * atr[t]:      # 跌回突破點下方太深 → 突破失敗
                        continue
                else:
                    s["pb_high"] = max(s["pb_high"], h[t])
                    s["stop"] = s["pb_high"]
                    if h[t] > s["level"] + 0.5 * atr[t]:
                        continue
            elif (s["side"] == 1 and l[t] < s["stop"] - 0.25 * atr[t]) or (s["side"] == -1 and h[t] > s["stop"] + 0.25 * atr[t]):
                continue                                     # 跌破型態低點 → 型態失效
            keep.append(s)
        armed = keep

        armed_by_bar[t] = [dict(s) for s in armed]
        # --- 5. 右側確認進場：訊號棒 = t-1，觸價棒 = t
        if t < 1:
            continue
        sb = t - 1
        for side in (1, -1):
            trig = h[t] > h[sb] if side == 1 else l[t] < l[sb]
            if not trig:
                continue
            cands = [s for s in armed if s["side"] == side and s["armed_at"] <= sb]
            # BO-PB 要有回檔：觸價前至少一根高點低於前一根（多）
            cands = [s for s in cands if s["pattern"] != "BO-PB" or any(
                (h[j] < h[j - 1]) if side == 1 else (l[j] > l[j - 1]) for j in range(s["armed_at"] + 1, t))]
            cnt = H[t] if side == 1 else L[t]
            tag = "H" if side == 1 else "L"
            spike_recent = (t - (last_bull_spike if side == 1 else last_bear_spike)) <= 10
            with_trend = []
            if cnt == 2 or (cnt == 1 and spike_recent):
                with_trend = [{"pattern": f"{tag}{cnt}", "side": side, "stop": l[sb] if side == 1 else h[sb], "target": None}]
            if not cands and not with_trend:
                continue

            # 訊號棒品質（Brooks：買進訊號棒收在高檔、不是過大的高潮棒）
            cp, rel = d["close_pos"].iat[sb], d["rel_rng"].iat[sb]
            cp_dir = cp if side == 1 else 1 - cp
            body_ok = (c[sb] > o[sb]) if side == 1 else (c[sb] < o[sb])
            if cp_dir < 0.4 or (not np.isnan(rel) and rel > p["climax_rel"]):
                continue
            # 脈絡否決：不在反向急漲/急跌段裡逆勢接刀
            if regime[sb] == ("bear_spike" if side == 1 else "bull_spike"):
                continue
            quality = int(cp_dir >= 0.6) + int(body_ok) + int(np.isnan(rel) or rel <= 1.5)
            # Brooks：趨勢中第一次反轉多半失敗（雙頂常變成多方旗形）→ 逆勢只留 MTR
            if not p["allow_counter"] and trend[sb] == -side:
                cands = [s for s in cands if s["pattern"] == "MTR"]
                if not cands and not with_trend:
                    continue

            allc = cands + with_trend
            allc.sort(key=lambda s: PRIORITY.index(s["pattern"]) if s["pattern"] in PRIORITY else 99)
            main = allc[0]
            entry = max(o[t], h[sb]) if side == 1 else min(o[t], l[sb])   # 跳空越過觸價點 → 以開盤價成交
            stop = main["stop"]
            risk = (entry - stop) * side
            if risk < 0.1 * atr[t] or risk > p["max_risk_atr"] * atr[t]:   # 停損太近（幾乎零幅度訊號棒）或太遠都不做
                continue
            strict = bool(c[t] > h[sb]) if side == 1 else bool(c[t] < l[sb])   # 觸價棒收盤也站穩 = 追價確認
            signals.append({
                "date": idx[t], "side": "long" if side == 1 else "short", "setup": main["pattern"],
                "all_setups": "+".join(dict.fromkeys(s["pattern"] for s in allc)),
                "entry": round(float(entry), 4), "stop": round(float(stop), 4),
                "target_2r": round(float(entry + side * p["rr"] * risk), 4),
                "pattern_target": main.get("target"), "risk_atr": round(float(risk / atr[t]), 2),
                "signal_quality": quality, "close_confirm": strict,
                "regime": regime[sb], "bar_index": t,
            })
            for s in cands:                     # 一個型態只進場一次
                if s in armed:
                    armed.remove(s)

    d["H"], d["L"] = H, L
    sig = pd.DataFrame(signals)
    return {"features": d, "signals": sig, "patterns": patterns, "armed": armed, "armed_by_bar": armed_by_bar,
            "swings": sw, "params": p}


# ------------------------------------------------------------------ 評估（R 倍數）
def evaluate(res: dict, min_quality: int = 0, close_confirm: bool = False, cost_pct: float = 0.0,
             return_trades: bool = False) -> dict:
    """保守撮合：觸價當根若也碰到停損算停損；之後每根先檢查停損再檢查目標；開盤跳空穿越停損以開盤價出場。
    cost_pct：來回總成本（手續費＋稅＋滑價，佔成交金額 %），換算成 R 後扣除。"""
    d, sig, p = res["features"], res["signals"], res["params"]
    if sig.empty:
        return {"trades": 0}
    o, h, l, c = (d[x].to_numpy() for x in ("open", "high", "low", "close"))
    rows = []
    for s in sig.itertuples():
        if s.signal_quality < min_quality or (close_confirm and not s.close_confirm):
            continue
        side = 1 if s.side == "long" else -1
        t, e, st, tg = s.bar_index, s.entry, s.stop, s.target_2r
        if close_confirm:
            # 收盤確認要等觸價棒收完才知道 → 只能以收盤價進場（用觸價價格會是未來函數）
            e = c[t]
            if (e - st) * side <= 0:
                continue
            tg = e + side * p["rr"] * (e - st) * side
        risk = (e - st) * side
        if risk <= 0:
            continue
        exit_j = t
        if not close_confirm and ((l[t] <= st) if side == 1 else (h[t] >= st)):
            r = -1.0
        else:
            r = None
            for j in range(t + 1, min(len(d), t + 1 + p["time_stop"])):
                exit_j = j
                if (o[j] <= st) if side == 1 else (o[j] >= st):
                    r = (o[j] - e) * side / risk
                    break
                if (l[j] <= st) if side == 1 else (h[j] >= st):
                    r = -1.0
                    break
                if (h[j] >= tg) if side == 1 else (l[j] <= tg):
                    r = p["rr"]
                    break
            if r is None:
                last = min(len(d) - 1, t + p["time_stop"])
                if last == t or last - t < p["time_stop"] and last == len(d) - 1:
                    continue                    # 資料結束前還沒走完 → 不計（避免用未完成的部位）
                r = (c[last] - e) * side / risk
                exit_j = last
        r -= cost_pct / 100 * e / risk
        rows.append({"date": d.index[t], "setup": s.setup, "side": s.side, "r": r,
                     "risk_atr": s.risk_atr, "bars_held": exit_j - t,
                     "close_confirm": bool(s.close_confirm), "quality": int(s.signal_quality)})
    if not rows:
        return {"trades": 0}
    t = pd.DataFrame(rows)
    by = t.groupby("setup")["r"].agg(trades="count", win_rate=lambda x: round((x > 0).mean(), 3),
                                     avg_r=lambda x: round(x.mean(), 3))
    out = {"trades": len(t), "win_rate": round(float((t["r"] > 0).mean()), 3),
           "avg_r": round(float(t["r"].mean()), 3), "by_setup": by.reset_index().to_dict("records")}
    if return_trades:
        out["trade_list"] = t
    return out


def snapshot(res: dict, recent: int = 5) -> dict:
    """給報表／前端用的精簡輸出：目前脈絡、等待中的型態、最近的進場訊號。"""
    d = res["features"]
    last = d.iloc[-1]
    n = len(d)
    sig = res["signals"]
    recent_sig = [] if sig.empty else sig[sig["bar_index"] >= n - recent].drop(columns=["bar_index"]).assign(
        date=lambda x: x["date"].astype(str)).to_dict("records")
    pending = [{**{k: v for k, v in s.items() if k not in ("armed_at", "expires")},
                "since": str(d.index[s["armed_at"]])[:10], "bars_left": int(s["expires"] - (n - 1))} for s in res["armed"]]
    return {"date": str(d.index[-1])[:10], "regime": last["regime"], "trend": int(last["trend"]),
            "bar": last["bar"], "ema": round(float(last["ema"]), 2), "atr": round(float(last["atr"]), 2),
            "H": int(last["H"]), "L": int(last["L"]), "pending_patterns": pending, "recent_signals": recent_sig}


# ------------------------------------------------------------------ CLI
def _load_tw(stock: str, path: Path, freq: str = "daily") -> pd.DataFrame:
    rows = json.loads(path.read_text(encoding="utf-8"))["stocks"][stock]["kline"][freq]
    df = pd.DataFrame(rows).rename(columns={"t": "date", "o": "open", "h": "high", "l": "low", "c": "close", "v": "volume"})
    return df.set_index(pd.to_datetime(df["date"])).drop(columns="date")


def main() -> None:
    ap = argparse.ArgumentParser(description="Al Brooks 價格行為：型態 + 右側確認進場")
    ap.add_argument("--stock", default="2330")
    ap.add_argument("--freq", default="daily", choices=["daily", "weekly", "monthly"])
    ap.add_argument("--data", default=str(Path(__file__).parent / "data" / "tw-semis.json"))
    a = ap.parse_args()
    res = analyze(_load_tw(a.stock, Path(a.data), a.freq))
    out = {"stock": a.stock, **snapshot(res), "evaluation": evaluate(res)}
    print(json.dumps(out, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
