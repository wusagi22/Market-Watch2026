"""intraday_patterns.py — 日內型態分析（量價並重）

補充既有的 momentum15（動能分數），不是取代它：
momentum15 回答「現在動能偏多還是偏空」，本模組回答「今天走出了
什麼結構、這個結構在量能配合下才算數、若成形代表什麼、還缺什麼確認」。

設計原則（使用者明確要求：有量有價才有意義）：
- 每個型態都有一條量能條件；量能不配合時，型態最多標「雛形」，
  絕不標「成形」。
- 只用當根（含）以前的資料判斷，不看未來；突破、雙底等都以
  收盤價穿越為準，不是盤中碰一下就算。
- 不輸出買賣建議、不輸出進場價與停損價；長期持有者的分批規則
  （例如台積電 2,300 元第一批）不受本模組影響，型態只是參考。

輸入：15 分鐘 K 的 OHLCV DataFrame，欄位為 open/high/low/close/volume，
索引為 DatetimeIndex。若只有 5 分鐘 K，請先自行合成 15 分鐘 K
（tw_analytics._bars15 即為此用途）。
可選 day_close：若有收盤集合競價的收盤價，傳入後日線型態
（如長下影線）會以該價取代最後一根收價計算，並在結果中註明。

輸出：dict，包含 day_ohlc、patterns（每個型態的狀態、證據、
量能判斷、意義、確認條件、失效條件）與 summary。
"""

import math

import pandas as pd


def _avg_volume(volumes) -> float:
    vs = [float(v) for v in volumes if v is not None and not pd.isna(v) and float(v) > 0]
    return sum(vs) / len(vs) if vs else float("nan")


def _tolerance(price: float) -> float:
    # 台股常見 5 元一檔；通用做法取價格的 0.3% 與 5 元較大者為容許誤差
    return max(5.0, abs(price) * 0.003)


def _day_ohlc(bars: pd.DataFrame, day_close=None) -> dict:
    close = float(day_close) if day_close is not None else float(bars["close"].iloc[-1])
    return {
        "open": float(bars["open"].iloc[0]),
        "high": float(bars["high"].max()),
        "low": float(bars["low"].min()),
        "close": close,
        "volume": float(bars["volume"].sum()),
        "day_close_override": day_close is not None,
    }


def analyze_patterns(bars: pd.DataFrame, day_close=None) -> dict:
    """分析一段 15 分鐘 K，預設為同一交易日。"""
    if bars is None or len(bars) < 6:
        return {"error": "資料不足：至少需要 6 根 15 分鐘 K", "patterns": []}
    bars = bars.copy()
    bars.index = pd.to_datetime(bars.index)
    bars = bars.sort_index()
    for col in ("open", "high", "low", "close", "volume"):
        bars[col] = pd.to_numeric(bars[col], errors="coerce")
    bars = bars.dropna(subset=["close", "volume"])
    if len(bars) < 6:
        return {"error": "資料不足：有效 K 根數少於 6 根", "patterns": []}

    day = _day_ohlc(bars, day_close)
    avg_vol = _avg_volume(bars["volume"])
    patterns = []

    # ---- 1. 下降通道：高點連續下移 ----
    highs = bars["high"].tolist()
    lower_high_runs = 0
    run = 0
    for i in range(1, len(highs)):
        if highs[i] <= highs[i - 1]:
            run += 1
            lower_high_runs = max(lower_high_runs, run)
        else:
            run = 0
    # 以早段為例：連續 5 根以上高點不創新高即視為下降通道雛形；
    # 成形還需下跌段的平均量大於上漲段（若有上漲根）
    down_vols = [float(bars["volume"].iloc[i]) for i in range(1, len(bars)) if bars["close"].iloc[i] < bars["close"].iloc[i - 1]]
    up_vols = [float(bars["volume"].iloc[i]) for i in range(1, len(bars)) if bars["close"].iloc[i] > bars["close"].iloc[i - 1]]
    down_avg = _avg_volume(down_vols) if down_vols else float("nan")
    up_avg = _avg_volume(up_vols) if up_vols else float("nan")
    if lower_high_runs >= 5:
        # 量能要明顯配合才算成形：下跌根平均量至少為上漲根的 1.2 倍，
        # 僅略大於時只標雛形，避免把弱量通道硬說成有量。
        vol_ok = (not math.isnan(down_avg) and not math.isnan(up_avg) and down_avg > up_avg * 1.2)
        patterns.append({
            "name": "下降通道",
            "status": "成形" if vol_ok else "雛形（量能未配合）",
            "evidence": f"高點連續 {lower_high_runs} 根不創新高；下跌根平均量 {down_avg:,.0f}，上漲根平均量 {up_avg:,.0f}",
            "volume_verdict": "下跌根平均量達上漲根 1.2 倍以上，賣壓有量配合" if vol_ok else "下跌根平均量未達上漲根 1.2 倍，通道只能當雛形看",
            "meaning": "盤中賣壓持續主導，買盤只在更低價位才接；若成形，代表當日趨勢偏空，支撐位比阻力位更重要。",
            "confirmation": "之後出現放量跌破通道下緣，或高點仍持續下移。",
            "invalidation": "收盤站回通道上緣（早段最高點）且量能放大，則通道失效。",
        })
    else:
        patterns.append({
            "name": "下降通道", "status": "未成形",
            "evidence": f"高點連續不創新高最多 {lower_high_runs} 根，未達 5 根門檻",
            "volume_verdict": "不適用", "meaning": "當日沒有持續的盤中賣壓結構。",
            "confirmation": "—", "invalidation": "—",
        })

    # ---- 2. 支撐反覆測試 / 底部矩形 ----
    low = day["low"]
    tol = _tolerance(low)
    raw_touches = [i for i in range(len(bars)) if abs(float(bars["low"].iloc[i]) - low) <= tol]
    # 連續多根都在容許誤差內只算一次測試，避免同一段橫盤被重複計數
    touches = [raw_touches[0]] if raw_touches else []
    for i in raw_touches[1:]:
        if i != touches[-1] + 1:
            touches.append(i)
    if len(touches) >= 3:
        # 後段觸及量是否縮小（以第一次觸及量為基準）
        first_vol = float(bars["volume"].iloc[touches[0]])
        later_vols = [float(bars["volume"].iloc[i]) for i in touches[1:]]
        later_avg = _avg_volume(later_vols)
        vol_shrinking = later_avg < first_vol * 0.9
        patterns.append({
            "name": "支撐反覆測試（底部矩形）",
            "status": "成形" if vol_shrinking else "雛形（量能未配合）",
            "evidence": f"低點 {low:,.0f} 在容許誤差 {tol:,.0f} 內被測試 {len(touches)} 次；首次觸及量 {first_vol:,.0f}，後續觸及平均量 {later_avg:,.0f}",
            "volume_verdict": "後續觸及量縮，賣壓減弱" if vol_shrinking else "後續觸及量未縮，支撐只是暫時止跌",
            "meaning": "同一價位多次接住，代表該價位有買盤意願；若成形且量縮，代表賣壓在該價位逐漸耗盡，但這只是止跌訊號，不是反轉訊號。",
            "confirmation": "放量站回整理區間上緣（當日橫盤高點）。",
            "invalidation": "放量跌破支撐價位，則支撐失效，整理轉為下跌延續。",
        })
    else:
        patterns.append({
            "name": "支撐反覆測試（底部矩形）", "status": "未成形",
            "evidence": f"最低價附近（容許誤差 {tol:,.0f}）只被測試 {len(touches)} 次，未達 3 次",
            "volume_verdict": "不適用", "meaning": "沒有可辨識的底部支撐結構。",
            "confirmation": "—", "invalidation": "—",
        })

    # ---- 3. 雙底：兩個低點相近，中間有反彈，第二次量縮 ----
    # 以日內最低價為第一底，找之後在容許誤差內的第二底，且中間高點高於兩底至少 0.5%
    double_bottom = None
    if len(bars) >= 8:
        first_low_idx = int(bars["low"].idxmin() if False else bars["low"].values.argmin())
        # 注意：argmin 回傳位置，非索引標籤
        first_low = float(bars["low"].iloc[first_low_idx])
        for j in range(first_low_idx + 3, len(bars)):
            if abs(float(bars["low"].iloc[j]) - first_low) <= tol:
                mid_high = float(bars["high"].iloc[first_low_idx + 1 : j].max()) if j > first_low_idx + 1 else first_low
                if mid_high >= first_low * 1.005:
                    v1 = float(bars["volume"].iloc[first_low_idx])
                    v2 = float(bars["volume"].iloc[j])
                    double_bottom = {
                        "first_low": first_low, "second_low": float(bars["low"].iloc[j]),
                        "mid_high": mid_high, "v1": v1, "v2": v2,
                        "second_time": str(bars.index[j]),
                    }
                    break
    if double_bottom:
        vol_ok = double_bottom["v2"] < double_bottom["v1"] * 0.9
        patterns.append({
            "name": "雙底",
            "status": "成形" if vol_ok else "雛形（量能未配合）",
            "evidence": f"第一底 {double_bottom['first_low']:,.0f}，第二底 {double_bottom['second_low']:,.0f}（{double_bottom['second_time']}），中間高點 {double_bottom['mid_high']:,.0f}；第一底量 {double_bottom['v1']:,.0f}，第二底量 {double_bottom['v2']:,.0f}",
            "volume_verdict": "第二底量縮，賣壓減弱" if vol_ok else "第二底量未縮，不能說賣壓耗盡",
            "meaning": "同一低價兩次接住且第二次賣壓較弱，代表空方在該價位難以再推進；若成形，偏向止跌，但仍需突破頸線（中間高點）才算反轉雛形。",
            "confirmation": "收盤放量站上中間高點（頸線）。",
            "invalidation": "放量跌破兩底低點，則雙底失效。",
        })
    else:
        patterns.append({
            "name": "雙底", "status": "未成形",
            "evidence": "未找到相近的兩個低點且中間有至少 0.5% 的反彈",
            "volume_verdict": "不適用", "meaning": "沒有雙底結構；多次觸及同一低點應歸入支撐反覆測試，而非硬湊雙底。",
            "confirmation": "—", "invalidation": "—",
        })

    # ---- 4. 區間突破（掃描全段：以每根之前 6 根的區間為基準，
    # 收盤穿越區間邊界且該根量 >= 區間平均量 1.5 倍才算成形；
    # 突破後若收盤跌回區間內，則在證據中註明為假突破疑慮）
    breakout = None
    for i in range(6, len(bars)):
        window = bars.iloc[i - 6 : i]
        range_high = float(window["high"].max())
        range_low = float(window["low"].min())
        range_avg = _avg_volume(window["volume"])
        close_i = float(bars["close"].iloc[i])
        vol_i = float(bars["volume"].iloc[i])
        vol_ratio = vol_i / range_avg if range_avg and not math.isnan(range_avg) else float("nan")
        if close_i > range_high and vol_ratio >= 1.5:
            breakout = {"direction": "up", "time": str(bars.index[i]), "close": close_i,
                        "range_high": range_high, "range_low": range_low,
                        "vol": vol_i, "range_avg": range_avg, "vol_ratio": vol_ratio, "idx": i}
            break
        if close_i < range_low and vol_ratio >= 1.5:
            breakout = {"direction": "down", "time": str(bars.index[i]), "close": close_i,
                        "range_high": range_high, "range_low": range_low,
                        "vol": vol_i, "range_avg": range_avg, "vol_ratio": vol_ratio, "idx": i}
            break
    if breakout:
        last_close = float(bars["close"].iloc[-1])
        held = (last_close > breakout["range_high"]) if breakout["direction"] == "up" else (last_close < breakout["range_low"])
        patterns.append({
            "name": "區間向上突破" if breakout["direction"] == "up" else "區間向下突破",
            "status": "成形" if held else "雛形（突破後未守住）",
            "evidence": f"突破時間 {breakout['time']}，突破前 6 根區間 {breakout['range_low']:,.0f}–{breakout['range_high']:,.0f}，突破收 {breakout['close']:,.0f}；突破根量 {breakout['vol']:,.0f}，區間平均量 {breakout['range_avg']:,.0f}（{breakout['vol_ratio']:.1f} 倍）；最後收 {last_close:,.0f}，{'守住突破價位' if held else '已跌回區間內，假突破疑慮'}",
            "volume_verdict": f"突破量達區間平均量 {breakout['vol_ratio']:.1f} 倍，有量配合",
            "meaning": "橫盤後買盤（向上）或賣盤（向下）願意用更大成交量推破邊界，代表短線供需轉向；若成形，整理結束、方向轉換，但幅度與持續性仍需後續確認。",
            "confirmation": "下一根收盤守住突破價位之上（向上）或之下（向下），且量不立刻縮回區間平均以下。",
            "invalidation": "收盤跌回區間內（向上突破）或站回區間內（向下突破），則為假突破。",
        })
    else:
        patterns.append({
            "name": "區間突破", "status": "未成形",
            "evidence": "全段未出現收盤穿越前 6 根區間邊界且量達 1.5 倍的根",
            "volume_verdict": "不適用", "meaning": "仍在整理，沒有量價配合的方向突破。",
            "confirmation": "—", "invalidation": "—",
        })

    # ---- 5. 長下影線（日線彙總） ----
    body = abs(day["close"] - day["open"])
    lower_shadow = min(day["open"], day["close"]) - day["low"]
    upper_shadow = day["high"] - max(day["open"], day["close"])
    if body > 0 and lower_shadow >= 2 * body and day["close"] > (day["high"] + day["low"]) / 2:
        patterns.append({
            "name": "長下影線（止跌雛形）",
            "status": "成形（價態）",
            "evidence": f"開 {day['open']:,.0f}、高 {day['high']:,.0f}、低 {day['low']:,.0f}、收 {day['close']:,.0f}；實體 {body:,.0f}，下影線 {lower_shadow:,.0f}（{lower_shadow / body:.1f} 倍實體）",
            "volume_verdict": "本型態的量能需對照：若當日量大於前幾日平均，代表低檔確實有人大量承接；若量縮，則只是價格回升、承接力道未證實。本函式未傳入歷史量時，量能判斷以「需對照歷史量」標示，不自行認定。",
            "meaning": "盤中曾大幅下跌但收盤收回上半部，代表低檔有買盤承接；若成形，偏向止跌，但收盤若仍下跌，它只是止跌雛形，不是反轉確認。",
            "confirmation": "之後收盤站回前一日收盤之上，且量能不縮。",
            "invalidation": "收盤跌破當日低點，則長下影線的承接失效。",
        })
    else:
        patterns.append({
            "name": "長下影線（止跌雛形）", "status": "未成形",
            "evidence": f"實體 {body:,.0f}，下影線 {lower_shadow:,.0f}，上影線 {upper_shadow:,.0f}；未同時滿足下影線 >= 2 倍實體且收在區間上半部",
            "volume_verdict": "不適用", "meaning": "當日沒有長下影線的止跌結構。",
            "confirmation": "—", "invalidation": "—",
        })

    formed = [p["name"] for p in patterns if p["status"] == "成形" or p["status"] == "成形（價態）"]
    partial = [p["name"] for p in patterns if "雛形" in p["status"]]
    return {
        "day_ohlc": day,
        "avg_volume_per_bar": round(float(avg_vol), 1) if not math.isnan(avg_vol) else None,
        "patterns": patterns,
        "summary": {
            "formed": formed,
            "partial": partial,
            "note": "型態只描述當日結構與量能配合程度；不改變長期分批規則，也不構成買賣建議。",
        },
    }
