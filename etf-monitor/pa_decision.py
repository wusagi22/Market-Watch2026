# ============================================================
# pa_decision.py — 價格行為「決策流程」：把型態放回脈絡裡，逐步回答
#
#   市場狀態 → 趨勢 or 區間 → 第幾次測試 → 有沒有突破 → 突破後有沒有回測
#   → 回測守住還是失敗 → 形成什麼架構 → Entry / Stop / Target
#
# 型態只是「價格正在做什麼」的名稱；決策來自 位置＋趨勢＋第幾次測試＋突破後的反應。
# 只用 analyze() 的結果與當根為止的資料（無未來函數），所以任何一根 K 棒都能重算當時的判讀。
# ============================================================

from __future__ import annotations

import numpy as np

REGIME_TXT = {"bull_spike": "多方急漲（Spike）", "bull_channel": "多方通道（Channel）", "bear_spike": "空方急跌（Spike）",
              "bear_channel": "空方通道（Channel）", "range": "區間（Trading Range）"}
PATTERN_TXT = {"DB": "雙重底", "DT": "雙重頂", "Wedge": "楔形", "BO-PB": "突破回測", "MTR": "主要趨勢反轉",
               "H1": "H1", "H2": "H2", "L1": "L1", "L2": "L2"}

# 「看到的價格行為 → 優先想到」對照表（前端顯示，命中的列會被標示）
PLAYBOOK = [
    ("h1", "回檔第一次重新突破", "H1 / L1"),
    ("h2", "第一次失敗後再次突破", "H2 / L2"),
    ("db", "兩次測同一個低點", "DB"),
    ("dt", "兩次測同一個高點", "DT"),
    ("wedge", "已經推動三次", "Wedge"),
    ("bopb", "突破後第一次回來", "BO-PB"),
    ("mtr_wait", "趨勢線被破壞", "等待 MTR"),
    ("mtr", "破線後重新測試但站不回去", "MTR 確認"),
    ("fake", "突破後立刻穿回去", "警惕假突破"),
    ("counter", "強趨勢中逆勢 DB / DT", "不要只看型態，要看大方向"),
]

BO_WINDOW = 15      # 多少根內的突破算「最近的突破」
FAKE_BARS = 3       # 突破後幾根內收回 = 假突破
RANGE_BARS = 40     # 區間測試次數的回看長度


def _breakouts(f, upto: int) -> list[dict]:
    """收盤超過前 20 根高（低）點 0.2 ATR 才算突破；追蹤之後有沒有回測、是否失敗。"""
    h, l, c, atr = (f[x].to_numpy() for x in ("high", "low", "close", "atr"))
    out: list[dict] = []
    for t in range(20, upto + 1):
        hi, lo = h[t - 20:t].max(), l[t - 20:t].min()
        for b in out[-2:]:
            if b["end"] is None:
                side, lv = b["side"], b["level"]
                if (l[t] <= lv + 0.5 * atr[t]) if side == 1 else (h[t] >= lv - 0.5 * atr[t]):
                    b["retest"] = b["retest"] or t > b["at"]
                if (c[t] < lv - 0.25 * atr[t]) if side == 1 else (c[t] > lv + 0.25 * atr[t]):
                    b["end"], b["failed_at"] = t, t
        if c[t] > hi + 0.2 * atr[t] and not (out and out[-1]["side"] == 1 and out[-1]["end"] is None):
            out.append({"side": 1, "at": t, "level": float(hi), "retest": False, "end": None, "failed_at": None})
        if c[t] < lo - 0.2 * atr[t] and not (out and out[-1]["side"] == -1 and out[-1]["end"] is None):
            out.append({"side": -1, "at": t, "level": float(lo), "retest": False, "end": None, "failed_at": None})
    return out


def _pullback_count(f, i: int, side: int) -> tuple[bool, int]:
    """趨勢中的回檔計數：從最近一次創新高（低）之後，H（L）出現到第幾次。"""
    col, ext = ("H", "high") if side == 1 else ("L", "low")
    x = f[ext].to_numpy()
    lo = max(0, i - 30)
    seg = x[lo:i + 1]
    j = lo + (int(np.argmax(seg)) if side == 1 else int(np.argmin(seg)))
    if j == i:
        return False, 0
    cnt = f[col].to_numpy()[j + 1:i + 1]
    return True, int(cnt.max()) if len(cnt) else 0


def ladder(res: dict, i: int | None = None) -> dict:
    f = res["features"]
    p = res["params"]
    n = len(f)
    i = n - 1 if i is None else i
    r = f.iloc[i]
    h, l, c, atr = float(r["high"]), float(r["low"]), float(r["close"]), float(r["atr"])
    trend, pos = int(r["trend"]), float(r["pos20"])
    steps, rows = [], []

    # 1. 市場狀態
    ema_txt = "EMA20 > EMA50" if r["ema"] > r["ema50"] else "EMA20 < EMA50"
    if trend:
        zone = "頂部" if pos >= 0.8 else "底部" if pos <= 0.2 else "中段"
    else:
        zone = "上緣區" if pos >= 0.65 else "下緣區" if pos <= 0.35 else "中段"
    steps.append({"k": "state", "q": "市場狀態", "a": f"{REGIME_TXT[r['regime']]}｜{ema_txt}｜近 20 根位置 {pos:.2f}（{zone}）",
                  "s": "ok" if r["regime"] != "range" else "info"})

    # 2. 趨勢 or 區間
    tr_txt = {1: "多頭趨勢：只找做多架構", -1: "空頭趨勢：只找做空架構", 0: "區間：高賣低買，中段不做"}[trend]
    steps.append({"k": "trend", "q": "趨勢 or 區間？", "a": tr_txt, "s": "ok" if trend else "info"})

    # 3. 第幾次測試
    if trend:
        in_pb, cnt = _pullback_count(f, i, trend)
        tag = "H" if trend == 1 else "L"
        if not in_pb:
            a, s_ = f"{'創新高' if trend == 1 else '創新低'}中，還不是回檔", "info"
        elif cnt == 0:
            a, s_ = f"回檔中，尚未出現 {tag}1（等第一次{'突破前一根高點' if trend == 1 else '跌破前一根低點'}）", "warn"
        elif cnt >= 3:
            a, s_ = f"回檔中已嘗試 {cnt} 次仍沒恢復趨勢：回檔變成區間，H/L 計數失效", "bad"
        else:
            a, s_ = f"回檔中第 {cnt} 次嘗試（{tag}{cnt}）", "ok" if cnt == 2 else "warn"
            rows.append("h2" if cnt == 2 else "h1")
        test_n = cnt if in_pb else 0
    else:
        lo_i = max(0, i - RANGE_BARS)
        rh, rl = float(f["high"].iloc[lo_i:i + 1].max()), float(f["low"].iloc[lo_i:i + 1].min())
        sw = [s for s in res["swings"] if lo_i <= s["i"] and s["conf"] <= i]
        th = sum(1 for s in sw if s["kind"] == "H" and rh - s["price"] <= 0.5 * atr)
        tl = sum(1 for s in sw if s["kind"] == "L" and s["price"] - rl <= 0.5 * atr)
        near_low = pos < 0.5
        test_n = tl if near_low else th
        a = f"區間 {rl:,.0f}–{rh:,.0f}：上緣被測 {th} 次、下緣被測 {tl} 次；目前靠近{'下緣' if near_low else '上緣'}"
        s_ = "ok" if test_n >= 2 else "info"
    steps.append({"k": "tests", "q": "第幾次測試？", "a": a, "s": s_})

    # 4–6. 突破 → 回測 → 守住／失敗
    bos = [b for b in _breakouts(f, i) if i - b["at"] <= BO_WINDOW]
    bo = bos[-1] if bos else None
    if not bo:
        steps.append({"k": "bo", "q": "有沒有突破？", "a": f"近 {BO_WINDOW} 根沒有收盤突破 20 根高低點", "s": "info"})
        steps.append({"k": "pb", "q": "突破後有沒有回測？", "a": "—", "s": "na"})
        steps.append({"k": "hold", "q": "回測守住還是失敗？", "a": "—", "s": "na"})
        bo_state = None
    else:
        d = "向上" if bo["side"] == 1 else "向下"
        steps.append({"k": "bo", "q": "有沒有突破？", "a": f"{i - bo['at']} 根前收盤{d}突破 {bo['level']:,.2f}", "s": "ok"})
        steps.append({"k": "pb", "q": "突破後有沒有回測？",
                      "a": "有，已回到突破點附近" if bo["retest"] else "還沒有回測（追價風險高，等第一次回來）",
                      "s": "ok" if bo["retest"] else "warn"})
        if bo["end"] is not None:
            fake = bo["failed_at"] - bo["at"] <= FAKE_BARS
            bo_state = "fake" if fake else "failed"
            steps.append({"k": "hold", "q": "回測守住還是失敗？",
                          "a": f"失敗：收盤穿回 {bo['level']:,.2f}" + ("（突破後立刻穿回＝假突破）" if fake else ""), "s": "bad"})
            if fake:
                rows.append("fake")
        elif bo["retest"]:
            bo_state = "held"
            steps.append({"k": "hold", "q": "回測守住還是失敗？", "a": f"守住：回測沒有收盤穿回 {bo['level']:,.2f}", "s": "ok"})
            rows.append("bopb")
        else:
            bo_state = "pending"
            steps.append({"k": "hold", "q": "回測守住還是失敗？", "a": "尚未回測，無法判斷", "s": "warn"})

    # 7. 架構
    sig = res["signals"]
    fired = sig[sig["bar_index"] == i] if not sig.empty else sig
    armed = res["armed_by_bar"][i] if i < len(res["armed_by_bar"]) else []
    names = []
    for s in armed:
        counter = trend and s["side"] == -trend and s["pattern"] != "MTR"
        names.append(f"{PATTERN_TXT.get(s['pattern'], s['pattern'])}{'（多）' if s['side'] > 0 else '（空）'}"
                     + ("：逆勢，不做" if counter else ""))
        rows.append({"DB": "db", "DT": "dt", "Wedge": "wedge", "BO-PB": "bopb", "MTR": "mtr"}.get(s["pattern"], ""))
        if trend and s["side"] == -trend and s["pattern"] in ("DB", "DT", "Wedge"):
            rows.append("counter")
    # 趨勢線被破壞（多頭中跌破 EMA20 與最近的擺盪低點），還沒形成 MTR → 等待
    recent_tr = f["trend"].to_numpy()[max(0, i - 20):i + 1]
    last_l = next((s for s in reversed(res["swings"]) if s["kind"] == "L" and s["conf"] <= i), None)
    last_h = next((s for s in reversed(res["swings"]) if s["kind"] == "H" and s["conf"] <= i), None)
    mtr_wait = ((1 in recent_tr and c < r["ema"] and last_l and c < last_l["price"]) or
                (-1 in recent_tr and c > r["ema"] and last_h and c > last_h["price"]))
    if mtr_wait and not any(s["pattern"] == "MTR" for s in armed):
        names.append("趨勢線被破壞，等待 MTR 回測")
        rows.append("mtr_wait")
    if len(fired):
        names.insert(0, "今天觸發：" + "、".join(fired["all_setups"].tolist()))
    steps.append({"k": "setup", "q": "形成什麼架構？", "a": "；".join(names) if names else "沒有成形的架構",
                  "s": "ok" if len(fired) or any(s["side"] == trend or not trend or s["pattern"] == "MTR" for s in armed)
                  else "warn" if names else "info"})

    # 8. 決策 + Entry / Stop / Target
    def plan(side, entry, stop):
        risk = (entry - stop) * side
        entry, stop, risk = float(entry), float(stop), float(risk)
        return {"entry": round(entry, 2), "stop": round(stop, 2), "target": round(entry + side * p["rr"] * risk, 2),
                "risk_atr": round(risk / atr, 2), "rr": f"1 : {p['rr']:g}"}

    decision, the_plan, side = {"action": "WAIT", "label": "觀望", "why": ""}, None, 0
    if len(fired):
        s0 = fired.iloc[0]
        side = 1 if s0["side"] == "long" else -1
        decision = {"action": "LONG" if side == 1 else "SHORT", "label": "做多（已觸發）" if side == 1 else "做空（已觸發）",
                    "why": f"{s0['all_setups']} 在今天觸價進場"}
        the_plan = plan(side, float(s0["entry"]), float(s0["stop"]))
    else:
        side = trend or (1 if pos <= 0.35 else -1 if pos >= 0.65 else 0)
        cands = [s for s in armed if s["side"] == side and (not trend or s["side"] == trend or s["pattern"] == "MTR")]
        in_pb, cnt = _pullback_count(f, i, trend) if trend else (False, 0)
        edge_test = not trend and side != 0 and test_n >= 2          # 區間上下緣的第二次以上測試
        if bo_state == "fake" and bo and bo["side"] == side:
            decision["why"] = "最近的突破立刻被穿回（假突破），先不要跟同方向"
        elif side == 0:
            decision["why"] = "區間中段，位置不好；等價格靠近上下緣再看"
        elif trend and in_pb and cnt >= 3 and not cands:
            decision["why"] = f"回檔已嘗試 {cnt} 次，趨勢可能轉弱成區間；等新的架構"
        elif not cands and not (trend and in_pb and cnt == 1) and not edge_test:
            decision["why"] = ("方向有了，但還沒有成形的架構；等回檔出現 H2/L2 或回測" if trend else
                               f"靠近區間{'下緣' if side == 1 else '上緣'}，但只測了 {test_n} 次；等第二次測試")
        else:
            cp = float(r["close_pos"]) if side == 1 else 1 - float(r["close_pos"])
            stop = min([s["stop"] for s in cands] + [l]) if side == 1 else max([s["stop"] for s in cands] + [h])
            entry = h if side == 1 else l
            pl = plan(side, entry, stop)
            if cp < 0.5:
                decision["why"] = "有架構，但今天這根不是合格的訊號棒（收盤不在有利的一端）；等下一根"
            elif not (0.1 <= pl["risk_atr"] <= p["max_risk_atr"]):
                decision["why"] = f"停損距離 {pl['risk_atr']} ATR 不合理，先不做"
            else:
                what = ("、".join(PATTERN_TXT.get(s["pattern"], s["pattern"]) for s in cands)
                        or (f"{'H' if side == 1 else 'L'}{cnt + 1}" if trend else f"區間{'下緣' if side == 1 else '上緣'}第 {test_n} 次測試"))
                decision = {"action": "PREP_LONG" if side == 1 else "PREP_SHORT",
                            "label": "準備做多（掛突破單）" if side == 1 else "準備做空（掛跌破單）",
                            "why": f"{what}：明天{'越過' if side == 1 else '跌破'} {entry:,.2f} 才進場，沒觸價就取消"}
                the_plan = pl

    # 關鍵條件
    checks = []
    if side:
        good_pos = (pos <= 0.85 if side == 1 else pos >= 0.15) if trend else (pos <= 0.35 if side == 1 else pos >= 0.65)
        checks = [
            {"n": (f"趨勢：{'多頭' if trend == 1 else '空頭'}，{'順勢' if trend == side else '逆勢'}" if trend
                   else f"區間：在{'下緣做多' if side == 1 else '上緣做空'}"), "ok": trend == side or trend == 0},
            {"n": f"位置：{zone}（{pos:.2f}）", "ok": good_pos},
            {"n": f"第二次以上的測試（目前第 {test_n} 次）", "ok": test_n >= 2 or any(s["pattern"] in ("DB", "DT", "Wedge") and s["side"] == side for s in armed)},
            {"n": "突破後回測守住", "ok": None if not bo or bo["side"] != side else bo_state == "held"},
            {"n": "訊號棒收在有利的一端", "ok": (float(r["close_pos"]) if side == 1 else 1 - float(r["close_pos"])) >= 0.5},
            {"n": "停損 ≤ 2.5 ATR", "ok": None if not the_plan else the_plan["risk_atr"] <= p["max_risk_atr"]},
        ]
    for x in checks:                     # numpy.bool_ → bool，才能寫成 JSON
        x["ok"] = None if x["ok"] is None else bool(x["ok"])
    met = [x for x in checks if x["ok"] is not None]
    fails = [x["n"].split("：")[0].split("（")[0] for x in met if not x["ok"]]
    if decision["action"].startswith("PREP") and len(fails) >= 2:     # 條件不足就不掛單：寧可錯過，不要勉強
        decision = {"action": "WAIT", "label": "觀望", "why": "有架構但條件不足：" + "、".join(fails)}
        the_plan = None
    score = f"{sum(1 for x in met if x['ok'])}/{len(met)}" if met else "—"
    steps.append({"k": "plan", "q": "Entry / Stop / Target",
                  "a": (f"進場 {the_plan['entry']:,.2f}｜停損 {the_plan['stop']:,.2f}｜目標 {the_plan['target']:,.2f}（{the_plan['rr']}）"
                        if the_plan else "沒有計畫單"), "s": "ok" if the_plan else "na"})
    return {"date": str(f.index[i])[:10], "steps": steps, "decision": decision, "plan": the_plan, "checks": checks,
            "score": score, "rows": sorted({x for x in rows if x})}
