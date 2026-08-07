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
from trend_regime import build_trend_regime

LOOKBACK_CALENDAR_DAYS = 500  # 週線 MA40 需要更長樣本
TOP_N_BLUE = 2
DEFAULT_CFG = StrategyConfig()
DEFENSE_GROUPS = {"防禦"}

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
        "id": "mtf_regime",
        "title": "多時間框架政權 + 轉折預警",
        "effect": "不錯過反彈日；回撤可控",
        "difficulty": 3,
        "status": "live",
        "note": "週線→日線 Bull/Transition/Bear；永不空手（100/50/25%）",
    },
    {
        "priority": 3,
        "id": "core_satellite",
        "title": "核心-衛星動態權重",
        "effect": "依政權調整核心／衛星／防禦袖套",
        "difficulty": 2,
        "status": "live",
        "note": "Bull 滿倉進攻；Transition 半倉；Bear 25% 權益 + 防禦",
    },
    {
        "priority": 4,
        "id": "v73_exits",
        "title": "v7.3 出場包 × 政權停損倍數",
        "effect": "多頭寬停損、轉折／空頭收緊",
        "difficulty": 3,
        "status": "live",
        "note": "紅燈 + ATR×stopMult + 時間停損",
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
        "problem": "二元進出錯過反彈",
        "evidence": "最好 10 交易日幾乎都在崩盤後；0/100 捕捉率≈0",
        "rootCause": "改為部分降曝險（Transition 50% / Bear 25%）",
    },
    {
        "problem": "機會成本致命",
        "evidence": "空手時間過長，現金無收益",
        "rootCause": "永不平底倉 + 空倉袖套轉 SGOV/TLT",
    },
    {
        "problem": "中波標的尷尬",
        "evidence": "固定 ATR 閾值不夠極致",
        "rootCause": "v7.3 高/中/低波參數包 + 政權 stopMult",
    },
    {
        "problem": "缺乏趨勢參與",
        "evidence": "純均值回歸抓不到主升浪",
        "rootCause": "Bull 政權滿倉 + 回檔買／寬停損",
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
    """相容舊呼叫：轉發至多時間框架政權模組。"""
    vix_series = None
    return build_trend_regime(voo, vix_level=vix_level, vix_series=vix_series)


def _metrics_for_symbol(
    ohlc: pd.DataFrame,
    cfg: StrategyConfig,
    stop_mult: float = 1.0,
    sat_weight: float | None = None,
) -> dict[str, Any] | None:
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
    eff_atr_mult = float(params["atrMult"]) * float(stop_mult)
    stop_dist = atr_now * eff_atr_mult
    trail_stop = close - stop_dist

    equity_ref = cfg.initial_capital
    risk_amount = equity_ref * (cfg.risk_per_trade_pct / 100)
    sleeve = sat_weight if sat_weight is not None else cfg.sat_weight
    sat_cash = equity_ref * sleeve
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
            "effAtrMult": round(eff_atr_mult, 2),
            "stopMult": stop_mult,
            "timeStop": params["timeStop"],
        },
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
            "note": (
                f"風險 {cfg.risk_per_trade_pct}% ÷ (ATR×{params['atrMult']}×"
                f"政權{stop_mult})"
            ),
        },
        "price": round(close, 2),
    }


def build_core_satellite_report(cfg: StrategyConfig | None = None) -> dict[str, Any]:
    """計算核心-衛星配置、藍燈儀表板與多時間框架動態執行。"""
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
    vix_series: pd.Series | None = None
    if not vix_df.empty and "Close" in vix_df.columns:
        try:
            vix_series = vix_df["Close"].astype(float)
            vix_level = float(vix_series.iloc[-1])
        except (TypeError, ValueError, IndexError):
            vix_level = None
            vix_series = None

    voo = histories.get(cfg.core_ticker, pd.DataFrame())
    regime = build_trend_regime(voo, vix_level=vix_level, vix_series=vix_series)
    execution = regime.get("execution") or {}
    stop_mult = float(execution.get("stopMult") or 1.0)
    core_w = float(execution.get("coreWeight", cfg.core_weight))
    sat_w = float(execution.get("satWeight", cfg.sat_weight))
    defense_w = float(execution.get("defenseWeight") or 0.0)
    quality_only = bool(execution.get("qualityOnly"))
    allow_offense = bool(execution.get("allowOffense", True))

    idle = _idle_allocation(vix_level)

    board: list[dict[str, Any]] = []
    for sym in cfg.sat_tickers:
        meta = SATELLITE_META.get(sym, {"group": "其他", "name": sym})
        df = histories.get(sym, pd.DataFrame())
        metrics = (
            _metrics_for_symbol(df, cfg, stop_mult=stop_mult, sat_weight=sat_w)
            if not df.empty
            else None
        )
        board.append(
            {
                "symbol": sym,
                "name": meta["name"],
                "group": meta["group"],
                "status": "ok" if metrics else "unavailable",
                "metrics": metrics,
            }
        )

    def _is_deployable(item: dict[str, Any]) -> bool:
        m = item.get("metrics") or {}
        is_blue = (m.get("blueScore") or 0) > 0 or (m.get("score") or 0) >= 2
        if not is_blue:
            return False
        group = item.get("group") or ""
        if not allow_offense and group not in DEFENSE_GROUPS:
            return False
        if quality_only and (m.get("blueScore") or 0) <= 0 and (m.get("score") or 0) < 2:
            return False
        return True

    scored = [b for b in board if b.get("metrics")]
    scored.sort(
        key=lambda x: (
            -(x["metrics"]["blueScore"] or 0),
            -(x["metrics"]["score"] or 0),
            x["metrics"]["rsi"],
        )
    )
    deployable = [b for b in scored if _is_deployable(b)]

    # 防禦袖套（Transition / Bear）
    defense_sleeve: dict[str, Any] | None = None
    if defense_w > 0:
        defense_sleeve = {
            "weight": round(defense_w, 4),
            "weights": {
                "XLU": round(defense_w * 0.35, 4),
                "TLT": round(defense_w * 0.35, 4),
                "SGOV": round(defense_w * 0.30, 4),
            },
            "note": "轉折／空頭防禦袖套：公用事業 + 長債 + 短債（不空手）",
        }

    if sat_w > 0 and deployable:
        picks = deployable[:TOP_N_BLUE]
        n = len(picks)
        satellite_action: dict[str, Any] = {
            "mode": "deploy",
            "label": "衛星進場",
            "picks": [],
            "note": (
                f"{execution.get('entryNote', '')} · 藍燈依政權過濾"
                f"（stopMult={stop_mult}）"
            ),
        }
        for p in picks:
            rs = p["metrics"]["riskSizing"]
            w = round(min(rs["suggestedWeight"], sat_w / max(n, 1)), 4)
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
    elif sat_w > 0:
        satellite_action = {
            "mode": "idle",
            "label": "衛星空倉收息",
            "picks": [
                {
                    "symbol": "SGOV",
                    "weight": round(sat_w * idle["weights"]["SGOV"], 4),
                },
                {
                    "symbol": "TLT",
                    "weight": round(sat_w * idle["weights"]["TLT"], 4),
                },
            ],
            "note": idle["note"],
        }
    else:
        satellite_action = {
            "mode": "idle",
            "label": "衛星關閉（空頭政權）",
            "picks": [],
            "note": "Bear：衛星權重歸零，資金轉防禦袖套",
        }

    allocation = {
        "core": {
            "symbol": cfg.core_ticker,
            "weight": round(core_w, 4),
            "note": execution.get("entryNote")
            or "依多時間框架政權動態調整",
        },
        "satelliteWeight": round(sat_w, 4),
        "satellite": satellite_action,
        "defenseSleeve": defense_sleeve,
        "idleCash": idle,
        "equityPct": execution.get("equityPct"),
        "execution": {
            "stopMult": stop_mult,
            "entryMode": execution.get("entryMode"),
            "neverFlat": True,
            "floorNote": execution.get("floorNote"),
        },
    }

    param_card = {
        "version": "v7.3+mtf",
        "riskPerTradePct": cfg.risk_per_trade_pct,
        "highVolThreshold": cfg.high_vol_threshold,
        "lowVolThreshold": cfg.low_vol_threshold,
        "executionNote": (
            "週線→日線政權→轉折預警→動態倉位；"
            "訊號 T 收盤／回測 T+1 open + 0.1% 成本；永不空手"
        ),
        "exits": ["red_light", "trailing_atr_stop×stopMult", "time_stop"],
        "exposureSchedule": {
            "bull": "100%",
            "transition": "50%",
            "bear": "25%",
        },
    }

    summary = (
        f"權益曝險 {int(float(execution.get('equityPct') or 0) * 100)}% · "
        f"核心 {int(core_w * 100)}% {cfg.core_ticker} · "
        f"{satellite_action['label']} · "
        f"{regime.get('label')}"
    )

    return {
        "version": 3,
        "updatedAt": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "summary": summary,
        "philosophy": (
            "多時間框架趨勢政權 + 轉折預警："
            "Bull 滿倉進攻／Transition 半倉收緊／Bear 25%+防禦 — 不空手避險"
        ),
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
