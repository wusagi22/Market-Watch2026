# ============================================================
# core_satellite.py — 核心-衛星 + 藍燈儀表板 + 空倉收息
# ============================================================

from __future__ import annotations

import datetime
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yfinance as yf

LOOKBACK_CALENDAR_DAYS = 400  # need ~252 trading days for MA200 / vol percentile
RSI_WINDOW = 14
ATR_WINDOW = 14
MA_WINDOW = 200

# 衛星籃子：進攻 / 大盤 / 防禦
SATELLITE_BASKET: list[dict[str, str]] = [
    {"symbol": "XLK", "group": "進攻", "name": "科技"},
    {"symbol": "SMH", "group": "進攻", "name": "半導體"},
    {"symbol": "VOO", "group": "大盤", "name": "S&P 500"},
    {"symbol": "QQQ", "group": "大盤", "name": "Nasdaq 100"},
    {"symbol": "IWM", "group": "大盤", "name": "羅素 2000"},
    {"symbol": "XLU", "group": "防禦", "name": "公用事業"},
    {"symbol": "SCHD", "group": "防禦", "name": "高股息"},
    {"symbol": "XLP", "group": "防禦", "name": "必需消費"},
    {"symbol": "TLT", "group": "防禦", "name": "長債"},
]

CORE_SYMBOL = "VOO"
CORE_WEIGHT = 0.60
SATELLITE_WEIGHT = 0.40
TOP_N_BLUE = 2

IMPROVEMENTS: list[dict[str, Any]] = [
    {
        "priority": 1,
        "id": "idle_sgov",
        "title": "空倉轉 SGOV",
        "effect": "VOO 策略約 +15~20%（5年複利）",
        "difficulty": 1,
        "status": "live",
        "note": "無藍燈時持有短債收息；VIX 升高時部分轉 TLT",
    },
    {
        "priority": 2,
        "id": "core_satellite",
        "title": "核心-衛星 60/40",
        "effect": "報酬接近 B&H，回撤約減半",
        "difficulty": 2,
        "status": "live",
        "note": "核心 VOO 長持；衛星只在極端恐慌加碼",
    },
    {
        "priority": 3,
        "id": "multi_rotation",
        "title": "多標的藍燈輪動",
        "effect": "交易次數 2→約 10 次，資金效率↑",
        "difficulty": 3,
        "status": "live",
        "note": "每日掃描籃子，只交易藍燈分數最高的前 2 名",
    },
    {
        "priority": 4,
        "id": "regime_switch",
        "title": "趨勢狀態切換",
        "effect": "牛市參與度大幅提升",
        "difficulty": 4,
        "status": "live",
        "note": "多頭：寬移動停損讓獲利奔跑；空頭：維持藍進紅出",
    },
    {
        "priority": 5,
        "id": "garch_sizing",
        "title": "GARCH 動態倉位",
        "effect": "風險調整後報酬提升",
        "difficulty": 5,
        "status": "planned",
        "note": "需 arch 模組；以波動聚集預測動態加減碼",
    },
]

DIAGNOSIS: list[dict[str, str]] = [
    {
        "problem": "信號過少",
        "evidence": "單標的藍燈在牛市極少觸發",
        "rootCause": "RSI+跌深門檻過嚴",
    },
    {
        "problem": "機會成本致命",
        "evidence": "空手時間過長，現金無收益",
        "rootCause": "全進全出導致資金閒置",
    },
    {
        "problem": "中波標的尷尬",
        "evidence": "固定 ATR 閾值不夠極致",
        "rootCause": "應用相對波動率分位數",
    },
    {
        "problem": "缺乏趨勢參與",
        "evidence": "純均值回歸抓不到主升浪",
        "rootCause": "需 regime 切換出場邏輯",
    },
]

PAGES_REPORT_PATH = (
    Path(__file__).parent.parent / "docs" / "reports" / "core-satellite.json"
)


def _fetch_ohlcv(symbol: str, days: int) -> pd.DataFrame:
    end = datetime.date.today()
    start = end - datetime.timedelta(days=days)
    try:
        df = yf.Ticker(symbol).history(start=str(start), end=str(end), auto_adjust=True)
    except Exception as exc:
        print(f"⚠️ 無法抓取 {symbol}：{exc}")
        return pd.DataFrame()

    if df.empty:
        return pd.DataFrame()
    cols = [c for c in ("High", "Low", "Close") if c in df.columns]
    return df[cols].dropna()


def _rsi(close: pd.Series, window: int = RSI_WINDOW) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)
    avg_gain = gain.ewm(alpha=1 / window, min_periods=window, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / window, min_periods=window, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def _atr_pct(df: pd.DataFrame, window: int = ATR_WINDOW) -> pd.Series:
    high = df["High"]
    low = df["Low"]
    close = df["Close"]
    prev_close = close.shift(1)
    tr = pd.concat(
        [(high - low), (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    atr = tr.rolling(window).mean()
    return (atr / close) * 100


def _blue_score(df: pd.DataFrame) -> dict[str, Any] | None:
    if len(df) < MA_WINDOW + 5:
        return None

    close = df["Close"]
    rsi = _rsi(close)
    ma = close.rolling(MA_WINDOW).mean()
    dist_pct = (close / ma - 1) * 100
    atr_pct = _atr_pct(df)
    vol_pctile = atr_pct.rolling(252).apply(
        lambda x: float(pd.Series(x).rank(pct=True).iloc[-1]),
        raw=False,
    )

    rsi_now = float(rsi.iloc[-1])
    dist_now = float(dist_pct.iloc[-1])
    atr_now = float(atr_pct.iloc[-1]) if not np.isnan(atr_pct.iloc[-1]) else None
    vol_p = float(vol_pctile.iloc[-1]) if not np.isnan(vol_pctile.iloc[-1]) else None

    # 相對波動率分位數：高波放寬、低波收緊
    if vol_p is not None and vol_p > 0.7:
        vol_bucket = "high"
        thr_rsi, thr_dist = 35.0, -8.0
    elif vol_p is not None and vol_p < 0.3:
        vol_bucket = "low"
        thr_rsi, thr_dist = 25.0, -3.0
    else:
        vol_bucket = "mid"
        thr_rsi, thr_dist = 30.0, -5.0

    score = 0
    if rsi_now < thr_rsi:
        score += 1
    if dist_now < thr_dist:
        score += 1

    if score >= 2:
        signal = "藍燈"
        tone = "blue"
    elif score == 1:
        signal = "黃燈"
        tone = "yellow"
    else:
        signal = "紅燈"
        tone = "red"

    return {
        "rsi": round(rsi_now, 1),
        "distFromMa200": round(dist_now, 2),
        "atrPct": round(atr_now, 2) if atr_now is not None else None,
        "volPercentile": round(vol_p, 2) if vol_p is not None else None,
        "volBucket": vol_bucket,
        "thresholdRsi": thr_rsi,
        "thresholdDist": thr_dist,
        "score": score,
        "maxScore": 2,
        "signal": signal,
        "tone": tone,
        "price": round(float(close.iloc[-1]), 2),
    }


def _idle_allocation(vix: float | None) -> dict[str, Any]:
    if vix is None:
        return {
            "vix": None,
            "mode": "unknown",
            "weights": {"SGOV": 1.0, "TLT": 0.0},
            "note": "VIX 資料不足，預設短債收息",
        }
    if vix > 25:
        return {
            "vix": round(vix, 2),
            "mode": "crisis",
            "weights": {"SGOV": 0.3, "TLT": 0.7},
            "note": "股災警戒：長債避險為主",
        }
    if vix > 18:
        return {
            "vix": round(vix, 2),
            "mode": "caution",
            "weights": {"SGOV": 0.7, "TLT": 0.3},
            "note": "波動升高：短債為主、部分長債",
        }
    return {
        "vix": round(vix, 2),
        "mode": "calm",
        "weights": {"SGOV": 1.0, "TLT": 0.0},
        "note": "平常市況：空倉全部轉入 SGOV 收息",
    }


def _regime(voo: pd.DataFrame, vix_level: float | None) -> dict[str, Any]:
    if voo.empty or len(voo) < MA_WINDOW:
        return {
            "state": "unknown",
            "label": "資料不足",
            "aboveMa200": None,
            "vix": vix_level,
            "exitRule": "維持原紅綠燈邏輯",
        }

    close = voo["Close"]
    ma = close.rolling(MA_WINDOW).mean()
    above = bool(float(close.iloc[-1]) > float(ma.iloc[-1]))
    vix_ok = vix_level is not None and vix_level < 20

    if above and vix_ok:
        return {
            "state": "bull",
            "label": "多頭狀態",
            "aboveMa200": True,
            "vix": round(vix_level, 2) if vix_level is not None else None,
            "exitRule": "藍燈進場後改用寬移動停損，讓獲利奔跑",
        }
    return {
        "state": "bear",
        "label": "空頭／震盪",
        "aboveMa200": above,
        "vix": round(vix_level, 2) if vix_level is not None else None,
        "exitRule": "維持原紅綠燈：藍進紅出",
    }


def build_core_satellite_report() -> dict[str, Any]:
    """計算核心-衛星配置、藍燈儀表板與空倉建議。"""
    symbols = sorted({CORE_SYMBOL, "^VIX", "SGOV", "TLT", *[b["symbol"] for b in SATELLITE_BASKET]})
    histories: dict[str, pd.DataFrame] = {
        sym: _fetch_ohlcv(sym, LOOKBACK_CALENDAR_DAYS) for sym in symbols
    }

    vix_df = histories.get("^VIX", pd.DataFrame())
    vix_level: float | None = None
    if not vix_df.empty and "Close" in vix_df.columns:
        try:
            vix_level = float(vix_df["Close"].iloc[-1])
        except (TypeError, ValueError, IndexError):
            vix_level = None

    voo = histories.get(CORE_SYMBOL, pd.DataFrame())
    regime = _regime(voo, vix_level)
    idle = _idle_allocation(vix_level)

    board: list[dict[str, Any]] = []
    for item in SATELLITE_BASKET:
        sym = item["symbol"]
        df = histories.get(sym, pd.DataFrame())
        metrics = _blue_score(df) if not df.empty else None
        board.append(
            {
                "symbol": sym,
                "name": item["name"],
                "group": item["group"],
                "status": "ok" if metrics else "unavailable",
                "metrics": metrics,
            }
        )

    scored = [b for b in board if b.get("metrics")]
    scored.sort(key=lambda x: (-x["metrics"]["score"], x["metrics"]["rsi"]))
    top = scored[:TOP_N_BLUE]
    has_blue = any(b["metrics"]["score"] >= 2 for b in scored)

    satellite_action: dict[str, Any]
    if has_blue:
        picks = [b for b in top if b["metrics"]["score"] >= 2]
        if not picks:
            picks = top[:1]
        n = len(picks)
        per = round(SATELLITE_WEIGHT / n, 4) if n else 0
        satellite_action = {
            "mode": "deploy",
            "label": "衛星進場",
            "picks": [
                {
                    "symbol": p["symbol"],
                    "weight": per,
                    "score": p["metrics"]["score"],
                    "signal": p["metrics"]["signal"],
                }
                for p in picks
            ],
            "note": "藍燈觸發：衛星資金配置給分數最高標的",
        }
    else:
        satellite_action = {
            "mode": "idle",
            "label": "衛星空倉收息",
            "picks": [
                {"symbol": "SGOV", "weight": round(SATELLITE_WEIGHT * idle["weights"]["SGOV"], 4)},
                {"symbol": "TLT", "weight": round(SATELLITE_WEIGHT * idle["weights"]["TLT"], 4)},
            ],
            "note": idle["note"],
        }

    allocation = {
        "core": {"symbol": CORE_SYMBOL, "weight": CORE_WEIGHT, "note": "長期持有，不擇時"},
        "satelliteWeight": SATELLITE_WEIGHT,
        "satellite": satellite_action,
        "idleCash": idle,
    }

    summary = (
        f"核心 {int(CORE_WEIGHT * 100)}% {CORE_SYMBOL} · "
        f"{satellite_action['label']} · "
        f"{regime['label']}"
    )

    return {
        "version": 1,
        "updatedAt": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "summary": summary,
        "philosophy": "核心長持 + 衛星擇時 + 空倉收息：維持低頻低回撤，降低機會成本",
        "diagnosis": DIAGNOSIS,
        "improvements": IMPROVEMENTS,
        "regime": regime,
        "allocation": allocation,
        "blueLightBoard": board,
    }


def write_core_satellite_json(report: dict[str, Any] | None = None) -> Path:
    """寫入 docs/reports/core-satellite.json。"""
    payload = report or build_core_satellite_report()
    PAGES_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    PAGES_REPORT_PATH.write_text(
        f"{json.dumps(payload, ensure_ascii=False, indent=2)}\n",
        encoding="utf-8",
    )
    print(f"📄 {PAGES_REPORT_PATH.relative_to(Path(__file__).parent.parent)} 已更新")
    return PAGES_REPORT_PATH
