# ============================================================
# strategy_params.py — v7.3 核心-衛星共用參數包（live + backtest）
# ============================================================

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

RSI_WINDOW = 14
ATR_WINDOW = 14
MA_WINDOW = 200
ATR_AVG_WINDOW = 60


@dataclass
class StrategyConfig:
    """v7.3 策略參數：核心-衛星 + 自適應紅綠燈。"""

    initial_capital: float = 100_000.0
    core_weight: float = 0.60
    sat_weight: float = 0.40
    risk_per_trade_pct: float = 1.5

    # 波動分類（60 日平均 ATR%）
    high_vol_threshold: float = 2.0
    low_vol_threshold: float = 1.2

    # 高波（進攻）
    high_rsi_panic: int = 35
    high_rsi_greed: int = 65
    high_dist_pct: float = 8.0
    high_atr_mult: float = 3.0
    high_time_stop: int = 25

    # 中波（大盤）
    mid_rsi_panic: int = 30
    mid_rsi_greed: int = 70
    mid_dist_pct: float = 5.0
    mid_atr_mult: float = 4.0
    mid_time_stop: int = 20

    # 低波（防禦）
    low_rsi_panic: int = 25
    low_rsi_greed: int = 75
    low_dist_pct: float = 3.0
    low_atr_mult: float = 5.0
    low_time_stop: int = 15

    core_ticker: str = "VOO"
    sat_tickers: list[str] = field(
        default_factory=lambda: [
            "XLK",
            "SMH",
            "VOO",
            "QQQ",
            "IWM",
            "XLU",
            "SCHD",
            "XLP",
            "TLT",
        ]
    )
    cash_proxy: str = "SGOV"

    # 回測摩擦（合規預設）
    commission_rate: float = 0.001  # 0.1% per side
    slippage_rate: float = 0.0005  # 0.05% per side approx tick friction

    start_date: str = "2021-08-09"
    end_date: str | None = None  # None = today


SATELLITE_META: dict[str, dict[str, str]] = {
    "XLK": {"group": "進攻", "name": "科技"},
    "SMH": {"group": "進攻", "name": "半導體"},
    "VOO": {"group": "大盤", "name": "S&P 500"},
    "QQQ": {"group": "大盤", "name": "Nasdaq 100"},
    "IWM": {"group": "大盤", "name": "羅素 2000"},
    "XLU": {"group": "防禦", "name": "公用事業"},
    "SCHD": {"group": "防禦", "name": "高股息"},
    "XLP": {"group": "防禦", "name": "必需消費"},
    "TLT": {"group": "防禦", "name": "長債"},
}


def get_adaptive_params(avg_atr_pct: float, cfg: StrategyConfig | None = None) -> dict[str, Any]:
    """依 60 日平均 ATR% 回傳 v7.3 參數包。"""
    cfg = cfg or StrategyConfig()
    if avg_atr_pct > cfg.high_vol_threshold:
        return {
            "volRegime": "high",
            "rsiPanic": cfg.high_rsi_panic,
            "rsiGreed": cfg.high_rsi_greed,
            "distPct": cfg.high_dist_pct,
            "atrMult": cfg.high_atr_mult,
            "timeStop": cfg.high_time_stop,
        }
    if avg_atr_pct < cfg.low_vol_threshold:
        return {
            "volRegime": "low",
            "rsiPanic": cfg.low_rsi_panic,
            "rsiGreed": cfg.low_rsi_greed,
            "distPct": cfg.low_dist_pct,
            "atrMult": cfg.low_atr_mult,
            "timeStop": cfg.low_time_stop,
        }
    return {
        "volRegime": "mid",
        "rsiPanic": cfg.mid_rsi_panic,
        "rsiGreed": cfg.mid_rsi_greed,
        "distPct": cfg.mid_dist_pct,
        "atrMult": cfg.mid_atr_mult,
        "timeStop": cfg.mid_time_stop,
    }


def calc_rsi(close: pd.Series, window: int = RSI_WINDOW) -> pd.Series:
    """Wilder RSI（EWM），live / backtest 共用。"""
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)
    avg_gain = gain.ewm(alpha=1 / window, min_periods=window, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / window, min_periods=window, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def calc_atr(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    window: int = ATR_WINDOW,
) -> pd.Series:
    prev_close = close.shift(1)
    tr = pd.concat(
        [(high - low), (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    return tr.rolling(window).mean()


def build_indicator_frame(ohlc: pd.DataFrame) -> pd.DataFrame:
    """從真實 OHLC 建立指標表。"""
    required = {"Open", "High", "Low", "Close"}
    missing = required - set(ohlc.columns)
    if missing:
        raise ValueError(f"OHLC 缺少欄位：{sorted(missing)}")

    df = pd.DataFrame(index=ohlc.index)
    df["open"] = ohlc["Open"].astype("float64")
    df["high"] = ohlc["High"].astype("float64")
    df["low"] = ohlc["Low"].astype("float64")
    df["close"] = ohlc["Close"].astype("float64")
    df["ma200"] = df["close"].rolling(MA_WINDOW).mean()
    df["rsi"] = calc_rsi(df["close"])
    df["atr14"] = calc_atr(df["high"], df["low"], df["close"])
    df["atr_pct"] = df["atr14"] / df["close"] * 100
    df["avg_atr_pct"] = df["atr_pct"].rolling(ATR_AVG_WINDOW).mean()
    df["vol_percentile"] = df["atr_pct"].rolling(252).apply(
        lambda x: float(pd.Series(x).rank(pct=True).iloc[-1]),
        raw=False,
    )
    return df


def blue_score_at_row(row: pd.Series, params: dict[str, Any]) -> float:
    """
    藍燈分數：>0 表示符合進場。
    條件：RSI ≤ panic 且 低於 MA200 且跌深 ≥ dist%。
    """
    close = float(row["close"])
    ma200 = row["ma200"]
    rsi = row["rsi"]
    if pd.isna(ma200) or pd.isna(rsi) or float(ma200) <= 0:
        return 0.0

    price_dist = (close - float(ma200)) / float(ma200) * 100
    if not (
        float(rsi) <= params["rsiPanic"]
        and price_dist <= -params["distPct"]
        and close < float(ma200)
    ):
        return 0.0

    return (params["rsiPanic"] - float(rsi)) + abs(price_dist) * 5


def is_red_light_exit(row: pd.Series, params: dict[str, Any]) -> bool:
    """紅燈賣出：RSI ≥ greed 且 收盤 > MA200。"""
    close = row["close"]
    ma200 = row["ma200"]
    rsi = row["rsi"]
    if pd.isna(ma200) or pd.isna(rsi):
        return False
    return float(rsi) >= params["rsiGreed"] and float(close) > float(ma200)


def apply_trade_friction(price: float, side: str, cfg: StrategyConfig) -> float:
    """買入加價、賣出減價，含佣金與滑價。"""
    friction = cfg.commission_rate + cfg.slippage_rate
    if side == "buy":
        return price * (1 + friction)
    if side == "sell":
        return price * (1 - friction)
    raise ValueError(f"unknown side: {side}")
