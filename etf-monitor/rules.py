# ============================================================
# rules.py — 風險判斷邏輯與可調整參數
# 監測名單請透過 UI 管理，資料來源：etf-monitor/data/watchlist.json
# ============================================================

# ------------------------------------------------------------------
# 資料範圍：用來計算指標的歷史天數
# ------------------------------------------------------------------
DATA_PERIOD_DAYS = 180  # 抓取最近幾天的日線資料（需涵蓋長期均線 90 日，故設 180）

# ------------------------------------------------------------------
# 波動率參數
# ------------------------------------------------------------------
VOLATILITY_WINDOW = 20            # 計算滾動波動率的視窗（交易日）
VOLATILITY_HIGH_THRESHOLD = 0.25  # 年化波動率 > 此值 → 高風險（25%）
VOLATILITY_MED_THRESHOLD  = 0.15  # 年化波動率 > 此值 → 中風險（15%）

# ------------------------------------------------------------------
# 趨勢判定參數（移動平均線）
# ------------------------------------------------------------------
MA_SHORT     = 10   # 短期均線（交易日）— 短線趨勢用
MA_LONG      = 30   # 中期均線（交易日）— 短線趨勢用 & 長線趨勢基準
MA_LONG_TERM = 90   # 長期均線（交易日）— 長線趨勢用
# 短線趨勢：MA_SHORT(10日) vs MA_LONG(30日)
# 長線趨勢：MA_LONG(30日) vs MA_LONG_TERM(90日)

# ------------------------------------------------------------------
# 回撤參數
# ------------------------------------------------------------------
DRAWDOWN_WINDOW = 20            # 計算回撤的滾動高點視窗（交易日）
DRAWDOWN_HIGH_THRESHOLD = -0.10  # 回撤 < 此值 → 高風險（-10%）
DRAWDOWN_MED_THRESHOLD  = -0.05  # 回撤 < 此值 → 中風險（-5%）

# ------------------------------------------------------------------
# 長期層參數（第 1 步：只並行顯示，不取代現有 20 日指標與 5 分分數）
# ------------------------------------------------------------------
LT_VOLATILITY_WINDOW = 60   # 長期波動率視窗（交易日）
LT_DRAWDOWN_WINDOW   = 180  # 長期回撤與區間位置視窗（交易日，需涵蓋 180 日資料）

# ------------------------------------------------------------------
# 五層框架評分參數
# ------------------------------------------------------------------
# 層 1.3 — 大盤趨勢：MA20
MA20_WINDOW       = 20   # MA20 視窗（交易日）
MA20_SLOPE_WINDOW = 5    # 用最近幾日的 MA20 值判斷斜率方向

# 層 4.1 — 均線多頭排列：使用 MA10 / MA30 / MA90
# （沿用上方的 MA_SHORT / MA_LONG / MA_LONG_TERM）

# 層 4.2 — MACD：標準參數
MACD_FAST   = 12  # 快線 EMA 天數
MACD_SLOW   = 26  # 慢線 EMA 天數
MACD_SIGNAL = 9   # 訊號線 EMA 天數

# 評分 → 買入建議對照表
# 總分 5 分（1.3=1分, 4.1=2分, 4.2=2分）
SCORE_BUY_THRESHOLD  = 4   # >= 4 → 積極買入
SCORE_HOLD_THRESHOLD = 2   # >= 2 → 觀望等待
                            # <  2 → 謹慎迴避


# ============================================================
# 以下為風險判斷函式（邏輯清楚，方便閱讀與修改）
# ============================================================

import numpy as np


def calc_annualized_volatility(prices: "pd.Series") -> float:
    """計算年化波動率（以過去 VOLATILITY_WINDOW 日的日報酬標準差估算）"""
    returns = prices.pct_change().dropna()
    if len(returns) < VOLATILITY_WINDOW:
        return float("nan")
    rolling_std = returns.rolling(VOLATILITY_WINDOW).std().iloc[-1]
    return rolling_std * np.sqrt(252)   # 252 個交易日換算年化


def calc_drawdown(prices: "pd.Series") -> float:
    """計算相對近 DRAWDOWN_WINDOW 日高點的最大回撤"""
    if len(prices) < DRAWDOWN_WINDOW:
        return float("nan")
    recent = prices.iloc[-DRAWDOWN_WINDOW:]
    peak = recent.max()
    current = prices.iloc[-1]
    return (current - peak) / peak


def _trend_label(fast: float, slow: float) -> str:
    """比較兩條均線，回傳趨勢標籤"""
    if fast > slow:
        return "上升趨勢 ↑"
    elif fast < slow:
        return "下降趨勢 ↓"
    else:
        return "盤整 →"


def check_trend(prices: "pd.Series") -> dict:
    """
    同時判定短線與長線趨勢，回傳 dict。
      short: 10日 vs 30日（短線動能）
      long:  30日 vs 90日（長線方向）
    """
    ma_short     = prices.rolling(MA_SHORT).mean().iloc[-1]
    ma_mid       = prices.rolling(MA_LONG).mean().iloc[-1]
    ma_long_term = prices.rolling(MA_LONG_TERM).mean().iloc[-1]

    short_ok = len(prices) >= MA_LONG
    long_ok  = len(prices) >= MA_LONG_TERM

    return {
        "short": _trend_label(ma_short, ma_mid)      if short_ok else "資料不足",
        "long":  _trend_label(ma_mid, ma_long_term)  if long_ok  else "資料不足",
    }


def assess_risk(volatility: float, drawdown: float) -> str:
    """綜合波動率與回撤，給出風險等級"""
    if any(x != x for x in [volatility, drawdown]):   # NaN 檢查
        return "⚠️  資料不足，無法評估"

    high_vol  = volatility > VOLATILITY_HIGH_THRESHOLD
    med_vol   = volatility > VOLATILITY_MED_THRESHOLD
    high_dd   = drawdown < DRAWDOWN_HIGH_THRESHOLD
    med_dd    = drawdown < DRAWDOWN_MED_THRESHOLD

    if high_vol or high_dd:
        return "🔴 高風險"
    elif med_vol or med_dd:
        return "🟡 中風險"
    else:
        return "🟢 低風險"


# ============================================================
# 五層框架評分函式
# ============================================================

def check_1_3_ma20_trend(prices: "pd.Series") -> dict:
    """
    層 1.3 — 大盤趨勢（1分）
    條件：收盤 > MA20，且 MA20 斜率向上（近 MA20_SLOPE_WINDOW 日均值上升）
    全過：+1分；僅收盤 > MA20 但斜率持平/向下：+0分
    """
    if len(prices) < MA20_WINDOW + MA20_SLOPE_WINDOW:
        return {"score": 0, "detail": "資料不足", "pass": False}

    ma20 = prices.rolling(MA20_WINDOW).mean()
    current_price = prices.iloc[-1]
    ma20_now  = ma20.iloc[-1]
    ma20_prev = ma20.iloc[-MA20_SLOPE_WINDOW]

    above_ma20    = current_price > ma20_now
    ma20_rising   = ma20_now > ma20_prev

    if above_ma20 and ma20_rising:
        detail = f"收盤({current_price:.2f}) > MA20({ma20_now:.2f}) ✓ 且MA20向上 ✓"
        return {"score": 1, "detail": detail, "pass": True}
    elif above_ma20:
        detail = f"收盤 > MA20 ✓ 但MA20斜率持平/向下"
        return {"score": 0, "detail": detail, "pass": False}
    else:
        detail = f"收盤({current_price:.2f}) < MA20({ma20_now:.2f}) ✗"
        return {"score": 0, "detail": detail, "pass": False}


def check_4_1_ma_alignment(prices: "pd.Series") -> dict:
    """
    層 4.1 — 均線多頭排列（最高2分）
    MA10 > MA30 > MA90 全部多頭排列 → +2分
    僅 MA10 > MA30（短中多頭）        → +1分
    否則                              → +0分
    """
    if len(prices) < MA_LONG_TERM:
        return {"score": 0, "detail": "資料不足", "pass": False}

    ma10 = prices.rolling(MA_SHORT).mean().iloc[-1]
    ma30 = prices.rolling(MA_LONG).mean().iloc[-1]
    ma90 = prices.rolling(MA_LONG_TERM).mean().iloc[-1]

    full_align  = ma10 > ma30 > ma90
    short_align = ma10 > ma30

    if full_align:
        detail = f"MA10({ma10:.2f}) > MA30({ma30:.2f}) > MA90({ma90:.2f}) ✓ 完整多頭"
        return {"score": 2, "detail": detail, "pass": True}
    elif short_align:
        detail = f"MA10 > MA30 ✓  但 MA30({ma30:.2f}) < MA90({ma90:.2f})，長線仍弱"
        return {"score": 1, "detail": detail, "pass": False}
    else:
        detail = f"MA10({ma10:.2f}) < MA30({ma30:.2f})，均線空頭排列 ✗"
        return {"score": 0, "detail": detail, "pass": False}


def check_4_2_macd(prices: "pd.Series") -> dict:
    """
    層 4.2 — MACD 金叉（最高2分）
    MACD線 > 訊號線（多頭/金叉）     → +2分
    MACD線 < 訊號線（死叉/空頭）     → +0分
    """
    if len(prices) < MACD_SLOW + MACD_SIGNAL:
        return {"score": 0, "detail": "資料不足", "pass": False}

    ema_fast   = prices.ewm(span=MACD_FAST,   adjust=False).mean()
    ema_slow   = prices.ewm(span=MACD_SLOW,   adjust=False).mean()
    macd_line  = ema_fast - ema_slow
    signal     = macd_line.ewm(span=MACD_SIGNAL, adjust=False).mean()

    macd_val   = macd_line.iloc[-1]
    signal_val = signal.iloc[-1]
    histogram  = macd_val - signal_val

    if macd_val > signal_val:
        detail = f"MACD({macd_val:.3f}) > Signal({signal_val:.3f}) ✓ 金叉多頭"
        return {"score": 2, "detail": detail, "pass": True}
    else:
        detail = f"MACD({macd_val:.3f}) < Signal({signal_val:.3f}) ✗ 死叉空頭"
        return {"score": 0, "detail": detail, "pass": False}


def calc_buy_score(prices: "pd.Series") -> dict:
    """
    五層框架綜合買入評分（對 ETF 可量化的三項）
    ┌──────────────┬──────┬────────────────────────┐
    │ 層           │ 配分 │ 說明                   │
    ├──────────────┼──────┼────────────────────────┤
    │ 1.3 大盤趨勢 │  1   │ 收盤>MA20 且MA20向上   │
    │ 4.1 均線排列 │  2   │ MA10>MA30>MA90 多頭    │
    │ 4.2 MACD     │  2   │ MACD線 > 訊號線 金叉   │
    └──────────────┴──────┴────────────────────────┘
    總分 5 分 → 4-5:積極買入 / 2-3:觀望 / 0-1:迴避
    """
    r_1_3 = check_1_3_ma20_trend(prices)
    r_4_1 = check_4_1_ma_alignment(prices)
    r_4_2 = check_4_2_macd(prices)

    total = r_1_3["score"] + r_4_1["score"] + r_4_2["score"]

    if total >= SCORE_BUY_THRESHOLD:
        verdict = "🟢 積極買入"
    elif total >= SCORE_HOLD_THRESHOLD:
        verdict = "🟡 觀望等待"
    else:
        verdict = "🔴 謹慎迴避"

    return {
        "total":   total,
        "max":     5,
        "verdict": verdict,
        "layer_1_3": r_1_3,
        "layer_4_1": r_4_1,
        "layer_4_2": r_4_2,
    }


# ============================================================
# 價量分析濾網 (Volume & Price Analysis)
# ============================================================
def calc_volume_score(df) -> dict:
    """
    價量配合分析濾網（價量關係）：型態、位置、均量交叉、背離。
    最高 +2 分，最低 -2 分。
    """
    from price_volume_analysis import analyze_price_volume

    result = analyze_price_volume(df)
    if result.get("status") != "ok":
        return {"score": 0, "detail": result.get("detail", "資料不足，無法分析價量")}

    raw_score = int(result.get("score", 0))
    clamped = max(-2, min(2, raw_score))
    return {
        "score": clamped,
        "detail": result.get("detail", "價量平穩"),
        "priceVolume": result,
    }


# ============================================================
# 長期層函式（第 1 步：並行顯示用，不影響現有風險與買入分數）
# ============================================================
def calc_long_term_volatility(prices: "pd.Series", window: int = LT_VOLATILITY_WINDOW) -> float:
    """60 日年化波動率：與現有 20 日算法相同，只改視窗，避免短線噪音。"""
    returns = prices.pct_change().dropna()
    if len(returns) < window:
        return float("nan")
    rolling_std = returns.rolling(window).std().iloc[-1]
    return rolling_std * np.sqrt(252)


def calc_long_term_drawdown(prices: "pd.Series", window: int = LT_DRAWDOWN_WINDOW) -> float:
    """180 日回撤：現價相對近 180 日高點的跌幅，負值表示已回落。"""
    if len(prices) < window:
        return float("nan")
    recent = prices.iloc[-window:]
    peak = recent.max()
    return (prices.iloc[-1] - peak) / peak


def calc_range_position(prices: "pd.Series", window: int = LT_DRAWDOWN_WINDOW) -> float:
    """180 日區間位置：0.0 = 區間底部，1.0 = 區間頂部，越低越接近相對低點。"""
    if len(prices) < window:
        return float("nan")
    recent = prices.iloc[-window:]
    low, high = recent.min(), recent.max()
    if high == low:
        return float("nan")
    return (prices.iloc[-1] - low) / (high - low)


# ============================================================
# 第 2 步：槓桿 / 波動產品分流
# ============================================================
LEVERAGED_SYMBOLS = {"SOXL", "TQQQ", "UVXY"}

def is_leveraged(symbol: str) -> bool:
    return str(symbol).upper() in LEVERAGED_SYMBOLS
