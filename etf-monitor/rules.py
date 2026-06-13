# ============================================================
# rules.py — 風險判斷邏輯與可調整參數
# 在手機上只需修改這個檔案即可調整監測行為
# ============================================================

# ------------------------------------------------------------------
# 監測標的：加入或移除你想追蹤的 ETF 代號
# ------------------------------------------------------------------
ETF_SYMBOLS = [
    "0050.TW",   # 元大台灣50
    "0056.TW",   # 元大高股息
    "SPY",       # S&P 500
    "QQQ",       # 納斯達克100
    "GLD",       # 黃金 ETF
    "VOO",       # Vanguard S&P 500
]

# ------------------------------------------------------------------
# 資料範圍：用來計算指標的歷史天數
# ------------------------------------------------------------------
DATA_PERIOD_DAYS = 90   # 抓取最近幾天的日線資料

# ------------------------------------------------------------------
# 波動率參數
# ------------------------------------------------------------------
VOLATILITY_WINDOW = 20          # 計算滾動波動率的視窗（交易日）
VOLATILITY_HIGH_THRESHOLD = 0.25  # 年化波動率 > 此值 → 高風險（25%）
VOLATILITY_MED_THRESHOLD  = 0.15  # 年化波動率 > 此值 → 中風險（15%）

# ------------------------------------------------------------------
# 趨勢判定參數（移動平均線）
# ------------------------------------------------------------------
MA_SHORT = 10   # 短期均線（交易日）
MA_LONG  = 30   # 長期均線（交易日）
# 當短均 > 長均 → 上升趨勢；短均 < 長均 → 下降趨勢

# ------------------------------------------------------------------
# 回撤參數
# ------------------------------------------------------------------
DRAWDOWN_WINDOW = 20           # 計算回撤的滾動高點視窗（交易日）
DRAWDOWN_HIGH_THRESHOLD = -0.10  # 回撤 < 此值 → 高風險（-10%）
DRAWDOWN_MED_THRESHOLD  = -0.05  # 回撤 < 此值 → 中風險（-5%）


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


def check_trend(prices: "pd.Series") -> str:
    """根據短/長均線判定趨勢"""
    if len(prices) < MA_LONG:
        return "資料不足"
    ma_short = prices.rolling(MA_SHORT).mean().iloc[-1]
    ma_long  = prices.rolling(MA_LONG).mean().iloc[-1]
    if ma_short > ma_long:
        return "上升趨勢 ↑"
    elif ma_short < ma_long:
        return "下降趨勢 ↓"
    else:
        return "盤整 →"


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
