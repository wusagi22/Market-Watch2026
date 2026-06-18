# ============================================================
# rules.py — 風險判斷邏輯與可調整參數
# 在手機上只需修改這個檔案即可調整監測行為
# ============================================================

# ------------------------------------------------------------------
# 監測標的：加入或移除你想追蹤的 ETF 代號
# ------------------------------------------------------------------
# ------------------------------------------------------------------
# 監測標的：字典格式，"ETF代號": "自訂標的說明"
# ------------------------------------------------------------------
# ------------------------------------------------------------------
# 監測標的：巢狀字典格式，包含名稱、分類、戰略角色與情境預期
# ------------------------------------------------------------------
ETF_SYMBOLS = {
    # --- 基準標的 ---
    "VOO": {
        "name": "Vanguard S&P 500", "category": "核心基準", 
        "vol_profile": "低 (<15%)", "role": "資產底座，長期持有", 
        "bull_market": "穩健跟漲", "bear_market": "相對抗跌"
    },
    "SPY": {
        "name": "S&P 500 大盤", "category": "核心基準", 
        "vol_profile": "低 (<15%)", "role": "資產底座，高流動性", 
        "bull_market": "穩健跟漲", "bear_market": "相對抗跌"
    },
    "0050.TW": {
        "name": "元大台灣50", "category": "核心基準", 
        "vol_profile": "中 (15%-20%)", "role": "台股大盤與半導體權值", 
        "bull_market": "強勢跟漲", "bear_market": "隨外資提款回撤"
    },
    "0056.TW": {
        "name": "元大高股息", "category": "防禦收息", 
        "vol_profile": "低 (<15%)", "role": "創造穩定現金流", 
        "bull_market": "溫和緩漲", "bear_market": "展現強大抗跌韌性"
    },

    # --- 科技與板塊聚焦 ---
    "QQQ": {
        "name": "Invesco Nasdaq-100", "category": "進攻引擎", 
        "vol_profile": "中 (15%-25%)", "role": "科技巨頭資本利得增長", 
        "bull_market": "領跑大盤", "bear_market": "回撤大於大盤"
    },
    "SMH": {
        "name": "半導體產業聚焦", "category": "產業進攻", 
        "vol_profile": "中高 (20%-30%)", "role": "捕捉硬體與AI爆發力", 
        "bull_market": "極度強勢", "bear_market": "劇烈修正"
    },
    "VGH": {
        "name": "穩定收息與防禦", "category": "防禦板塊", 
        "vol_profile": "低 (<15%)", "role": "降低投組波動，股息保護", 
        "bull_market": "落後大盤", "bear_market": "避風港效應"
    },

    # --- 高敏感度/情緒標的 ---
    "SOXL": {
        "name": "半導體三倍做多", "category": "極端槓桿", 
        "vol_profile": "極高 (>60%)", "role": "短線投機與波段暴擊", 
        "bull_market": "瘋狂飆升", "bear_market": "毀滅性打擊"
    },
    "TQQQ": {
        "name": "納指三倍做多", "category": "極端槓桿", 
        "vol_profile": "高 (45%-60%)", "role": "強勢多頭趨勢放大器", 
        "bull_market": "大幅跑贏", "bear_market": "資產快速縮水"
    },
    "UVXY": {
        "name": "恐慌指數做多", "category": "避險對沖", 
        "vol_profile": "極高 (>60%)", "role": "黑天鵝系統性風險保護", 
        "bull_market": "價值持續耗損", "bear_market": "逆勢暴漲"
    },

    # --- 新加坡標的 ---
    "D05.SI": {
        "name": "星展銀行 DBS", "category": "區域金融", 
        "vol_profile": "低 (<15%)", "role": "亞太高息防禦與降息受惠", 
        "bull_market": "穩定收息", "bear_market": "資金避風港"
    },
    "CLR.SI": {
        "name": "CapitaLand Ascendas", "category": "實體資產", 
        "vol_profile": "低 (<15%)", "role": "工業與物流底層現金流", 
        "bull_market": "溫和收息", "bear_market": "抗通膨防禦"
    },
    "HST.SI": {
        "name": "CapitaLand Ascott", "category": "實體資產", 
        "vol_profile": "中低 (15%)", "role": "全球旅遊與商務復甦", 
        "bull_market": "穩定增長", "bear_market": "景氣連動修正"
    }
}

# ------------------------------------------------------------------
# 資料範圍：用來計算指標的歷史天數
# ------------------------------------------------------------------
DATA_PERIOD_DAYS = 180  # 抓取最近幾天的日線資料（涵蓋長期均線 90 日，故設 180）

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
# 新增：價量分析濾網 (Volume & Price Analysis)
# ============================================================
def calc_volume_score(df) -> dict:
    """
    價量配合分析濾網：
    判斷近期的上漲是否有成交量支持（價漲量增），或是下跌時是否爆量（價跌量增）。
    最高 +1 分，最低 -1 分。
    """
    # 確保資料量足夠計算 20 日均量
    if df.empty or len(df) < 20:
        return {"score": 0, "detail": "資料不足，無法分析價量"}

    df = df.copy()
    # 計算 20 日平均成交量
    df['Vol_MA20'] = df['Volume'].rolling(window=20).mean()

    # 觀察最近 3 天的價量變化
    recent_data = df.iloc[-4:] 
    
    bullish_signals = 0
    bearish_signals = 0
    
    for i in range(1, len(recent_data)):
        prev_close = recent_data['Close'].iloc[i-1]
        curr_close = recent_data['Close'].iloc[i]
        curr_vol = recent_data['Volume'].iloc[i]
        avg_vol = recent_data['Vol_MA20'].iloc[i]
        
        # 定義爆量：當日成交量超過 20 日均量的 1.2 倍
        is_high_volume = curr_vol > (avg_vol * 1.2)
        
        if curr_close > prev_close and is_high_volume:
            bullish_signals += 1  # 價漲量增 (主力介入/突破)
        elif curr_close < prev_close and is_high_volume:
            bearish_signals += 1  # 價跌量增 (恐慌拋售/出貨)

    # 綜合評分
    if bullish_signals > bearish_signals:
        return {"score": 1, "detail": "價漲量增，買盤動能強勁"}
    elif bearish_signals > bullish_signals:
        return {"score": -1, "detail": "價跌爆量，需警惕拋售賣壓"}
    else:
        return {"score": 0, "detail": "價量平穩，無明顯異常"}
