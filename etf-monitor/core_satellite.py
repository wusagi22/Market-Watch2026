# ============================================================
# core_satellite.py — 核心-衛星 live 儀表板（對齊 v7.3 參數包）
# ============================================================

from __future__ import annotations

import datetime
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yfinance as yf

from strategy_params import (
    MA_WINDOW,
    SATELLITE_META,
    StrategyConfig,
    blue_score_at_row,
    build_indicator_frame,
    get_adaptive_params,
    is_red_light_exit,
)

LOOKBACK_CALENDAR_DAYS = 400
TOP_N_BLUE = 2
DEFAULT_CFG = StrategyConfig()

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
        "effect": "交易次數提升、資金效率↑",
        "difficulty": 3,
        "status": "live",
        "note": "每日掃描籃子，只交易藍燈分數最高標的",
    },
    {
        "priority": 4,
        "id": "v73_exits",
        "title": "v7.3 出場包",
        "effect": "紅燈賣出 + ATR 移動停損 + 時間停損",
        "difficulty": 3,
        "status": "live",
        "note": "與合規回測共用參數；風險定倉 1.5%",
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
        "rootCause": "v7.3 高/中/低波參數包 + 分位數參考",
    },
    {
        "problem": "缺乏趨勢參與",
        "evidence": "純均值回歸抓不到主升浪",
        "rootCause": "核心 60% 長持 + 寬 ATR 移動停損",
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
    cols = [c for c in ("Open", "High", "Low", "Close") if c in df.columns]
    out = df[cols].dropna()
    return out.astype("float64") if not out.empty else pd.DataFrame()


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
            "exitRule": "紅燈賣出 / ATR 移動停損 / 時間停損",
        }

    close = voo["Close"]
    ma = close.rolling(MA_WINDOW).mean()
    above = bool(float(close.iloc[-1]) > float(ma.iloc[-1]))
    vix_ok = vix_level is not None and vix_level < 20

    exit_rule = (
        "藍燈進場 → 紅燈賣出 或 ATR×倍數移動停損 或 時間停損；"
        "成交假設 T+1 open（與回測一致）"
    )
    if above and vix_ok:
        return {
            "state": "bull",
            "label": "多頭狀態",
            "aboveMa200": True,
            "vix": round(vix_level, 2) if vix_level is not None else None,
            "exitRule": f"多頭偏移動停損讓利奔跑；{exit_rule}",
        }
    return {
        "state": "bear",
        "label": "空頭／震盪",
        "aboveMa200": above,
        "vix": round(vix_level, 2) if vix_level is not None else None,
        "exitRule": f"震盪偏紅燈出場；{exit_rule}",
    }


def _metrics_for_symbol(ohlc: pd.DataFrame, cfg: StrategyConfig) -> dict[str, Any] | None:
    try:
        ind = build_indicator_frame(ohlc)
    except Exception:
        return None
    if len(ind) < MA_WINDOW + 5:
        return None

    row = ind.iloc[-1]
    avg_atr = row["avg_atr_pct"]
    atr = row["atr14"]
    if pd.isna(avg_atr) or pd.isna(atr):
        return None

    params = get_adaptive_params(float(avg_atr), cfg)
    score_raw = blue_score_at_row(row, params)
    rsi_now = float(row["rsi"])
    ma200 = float(row["ma200"])
    close = float(row["close"])
    dist_now = (close / ma200 - 1) * 100 if ma200 else 0.0
    atr_now = float(atr)
    atr_pct = float(row["atr_pct"]) if not pd.isna(row["atr_pct"]) else None
    vol_p = (
        float(row["vol_percentile"]) if not pd.isna(row["vol_percentile"]) else None
    )

    # 儀表板 0–2 分（與 UI 相容）+ v7.3 連續分數
    discrete = 0
    if rsi_now <= params["rsiPanic"]:
        discrete += 1
    if dist_now <= -params["distPct"] and close < ma200:
        discrete += 1

    if score_raw > 0 or discrete >= 2:
        entry_signal = "藍燈"
        tone = "blue"
    elif discrete == 1:
        entry_signal = "黃燈"
        tone = "yellow"
    else:
        entry_signal = "觀望"
        tone = "neutral"

    red_exit = is_red_light_exit(row, params)
    exit_signal = "紅燈賣出" if red_exit else "持有／未觸發"
    stop_dist = atr_now * float(params["atrMult"])
    trail_stop = close - stop_dist

    # 風險定倉建議（假設總資金 100k，對標回測預設）
    equity_ref = cfg.initial_capital
    risk_amount = equity_ref * (cfg.risk_per_trade_pct / 100)
    sat_cash = equity_ref * cfg.sat_weight
    shares_by_risk = risk_amount / stop_dist if stop_dist > 0 else 0.0
    shares_by_cash = (sat_cash / close) * 0.98 if close > 0 else 0.0
    suggested_shares = min(shares_by_risk, shares_by_cash)
    suggested_notional = suggested_shares * close
    suggested_weight = suggested_notional / equity_ref if equity_ref else 0.0

    return {
        "rsi": round(rsi_now, 1),
        "distFromMa200": round(dist_now, 2),
        "atr": round(atr_now, 4),
        "atrPct": round(atr_pct, 2) if atr_pct is not None else None,
        "avgAtrPct60": round(float(avg_atr), 2),
        "volPercentile": round(vol_p, 2) if vol_p is not None else None,
        "volBucket": params["volRegime"],
        "params": {
            "rsiPanic": params["rsiPanic"],
            "rsiGreed": params["rsiGreed"],
            "distPct": params["distPct"],
            "atrMult": params["atrMult"],
            "timeStop": params["timeStop"],
        },
        # legacy aliases for older UI
        "thresholdRsi": params["rsiPanic"],
        "thresholdDist": -params["distPct"],
        "score": discrete,
        "maxScore": 2,
        "blueScore": round(float(score_raw), 2),
        "signal": entry_signal,
        "tone": tone,
        "entrySignal": entry_signal,
        "exitSignal": exit_signal,
        "redLightExit": red_exit,
        "trailStop": round(trail_stop, 2),
        "stopDistance": round(stop_dist, 2),
        "timeStopDays": params["timeStop"],
        "riskSizing": {
            "riskPerTradePct": cfg.risk_per_trade_pct,
            "equityRef": equity_ref,
            "suggestedShares": round(suggested_shares, 2),
            "suggestedNotional": round(suggested_notional, 2),
            "suggestedWeight": round(suggested_weight, 4),
            "note": f"風險 {cfg.risk_per_trade_pct}% ÷ (ATR×{params['atrMult']})",
        },
        "price": round(close, 2),
    }


def build_core_satellite_report(cfg: StrategyConfig | None = None) -> dict[str, Any]:
    """計算核心-衛星配置、藍燈儀表板與 v7.3 出場／定倉建議。"""
    cfg = cfg or DEFAULT_CFG
    symbols = sorted(
        {
            cfg.core_ticker,
            "^VIX",
            cfg.cash_proxy,
            "TLT",
            *cfg.sat_tickers,
        }
    )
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

    voo = histories.get(cfg.core_ticker, pd.DataFrame())
    regime = _regime(voo, vix_level)
    idle = _idle_allocation(vix_level)

    board: list[dict[str, Any]] = []
    for sym in cfg.sat_tickers:
        meta = SATELLITE_META.get(sym, {"group": "其他", "name": sym})
        df = histories.get(sym, pd.DataFrame())
        metrics = _metrics_for_symbol(df, cfg) if not df.empty else None
        board.append(
            {
                "symbol": sym,
                "name": meta["name"],
                "group": meta["group"],
                "status": "ok" if metrics else "unavailable",
                "metrics": metrics,
            }
        )

    scored = [b for b in board if b.get("metrics")]
    scored.sort(
        key=lambda x: (
            -(x["metrics"]["blueScore"] or 0),
            -(x["metrics"]["score"] or 0),
            x["metrics"]["rsi"],
        )
    )
    has_blue = any(
        (b["metrics"]["blueScore"] or 0) > 0 or b["metrics"]["score"] >= 2
        for b in scored
    )

    if has_blue:
        picks = [
            b
            for b in scored
            if (b["metrics"]["blueScore"] or 0) > 0 or b["metrics"]["score"] >= 2
        ][:TOP_N_BLUE]
        if not picks:
            picks = scored[:1]
        n = len(picks)
        satellite_action: dict[str, Any] = {
            "mode": "deploy",
            "label": "衛星進場",
            "picks": [],
            "note": "藍燈觸發：依風險定倉建議配置衛星資金（T+1 open）",
        }
        for p in picks:
            rs = p["metrics"]["riskSizing"]
            w = round(min(rs["suggestedWeight"], cfg.sat_weight / max(n, 1)), 4)
            satellite_action["picks"].append(
                {
                    "symbol": p["symbol"],
                    "weight": w,
                    "score": p["metrics"]["score"],
                    "blueScore": p["metrics"]["blueScore"],
                    "signal": p["metrics"]["entrySignal"],
                    "suggestedShares": rs["suggestedShares"],
                    "trailStop": p["metrics"]["trailStop"],
                    "timeStopDays": p["metrics"]["timeStopDays"],
                    "exitSignal": p["metrics"]["exitSignal"],
                }
            )
    else:
        satellite_action = {
            "mode": "idle",
            "label": "衛星空倉收息",
            "picks": [
                {
                    "symbol": "SGOV",
                    "weight": round(cfg.sat_weight * idle["weights"]["SGOV"], 4),
                },
                {
                    "symbol": "TLT",
                    "weight": round(cfg.sat_weight * idle["weights"]["TLT"], 4),
                },
            ],
            "note": idle["note"],
        }

    allocation = {
        "core": {
            "symbol": cfg.core_ticker,
            "weight": cfg.core_weight,
            "note": "長期持有，不擇時",
        },
        "satelliteWeight": cfg.sat_weight,
        "satellite": satellite_action,
        "idleCash": idle,
    }

    param_card = {
        "version": "v7.3",
        "riskPerTradePct": cfg.risk_per_trade_pct,
        "highVolThreshold": cfg.high_vol_threshold,
        "lowVolThreshold": cfg.low_vol_threshold,
        "executionNote": "訊號用 T 收盤；回測成交用 T+1 open + 0.1% 成本",
        "exits": ["red_light", "trailing_atr_stop", "time_stop"],
    }

    summary = (
        f"核心 {int(cfg.core_weight * 100)}% {cfg.core_ticker} · "
        f"{satellite_action['label']} · "
        f"{regime['label']}"
    )

    return {
        "version": 2,
        "updatedAt": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "summary": summary,
        "philosophy": "核心長持 + 衛星擇時 + 空倉收息：v7.3 參數包（藍進／紅出／ATR 停損／時間停損）",
        "paramPack": param_card,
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
