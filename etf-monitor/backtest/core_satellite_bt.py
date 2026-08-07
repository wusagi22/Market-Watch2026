# ============================================================
# backtest/core_satellite_bt.py — v7.3 合規回測（T+1 open + 成本）
# 支援：完整 10 年連續回測 + 逐年（1Y×10）獨立回測
# ============================================================

from __future__ import annotations

import datetime
import json
import sys
from copy import deepcopy
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd
import yfinance as yf

# Allow `python -m backtest.core_satellite_bt` from etf-monitor/
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from strategy_params import (  # noqa: E402
    MA_WINDOW,
    SATELLITE_META,
    StrategyConfig,
    apply_trade_friction,
    blue_score_at_row,
    build_indicator_frame,
    get_adaptive_params,
    is_red_light_exit,
)
from trend_regime import build_trend_regime  # noqa: E402

OUTPUT_DIR = _ROOT.parent / "docs" / "reports"
SUMMARY_PATH = OUTPUT_DIR / "core-satellite-backtest.json"
DECADE_YEARS = 10
# SGOV 上市較晚；10 年回測改用 BIL 當現金增強代理
DECADE_CASH_PROXY = "BIL"
# 歷史回測不做即時防禦 RS（避免用「未來／靜態 JSON」污染）
_EMPTY_DEFENSE: dict[str, Any] = {"regime": "", "relativeStrength": []}
DEFENSE_GROUPS = {"防禦"}


@dataclass
class Position:
    ticker: str
    entry_date: pd.Timestamp
    entry_price: float
    shares: float
    trail_stop: float
    atr_mult: float
    time_stop_days: int
    signal_date: pd.Timestamp


@dataclass
class PendingOrder:
    """訊號日 T 收盤後下單，於 T+1 open 成交。"""

    kind: str  # enter | exit
    ticker: str
    signal_date: pd.Timestamp
    reason: str = ""
    atr_mult: float = 0.0
    time_stop_days: int = 0
    atr_at_signal: float = 0.0


class CoreSatelliteBacktest:
    def __init__(self, config: StrategyConfig | None = None):
        self.cfg = config or StrategyConfig()
        self.ohlc: dict[str, pd.DataFrame] = {}
        self.indicators: dict[str, pd.DataFrame] = {}
        self.core_shares: float = 0.0
        self.sat_sgov_shares: float = 0.0
        self.sat_position: Optional[Position] = None
        self.pending: Optional[PendingOrder] = None
        self.equity_curve: list[float] = []
        self.dates: list[pd.Timestamp] = []
        self.trades: list[dict[str, Any]] = []
        # MTF 政權狀態（預設偏多，開盤後第一個週五會覆寫）
        self.regime_state: str = "bull"
        self.regime_stop_mult: float = 1.25
        self.regime_core_weight: float = 0.75
        self.regime_sat_weight: float = 0.25
        self.regime_allow_offense: bool = True
        self.regime_quality_only: bool = False

    def _reset_state(self) -> None:
        self.core_shares = 0.0
        self.sat_sgov_shares = 0.0
        self.sat_position = None
        self.pending = None
        self.equity_curve = []
        self.dates = []
        self.trades = []
        self.regime_state = "bull"
        self.regime_stop_mult = 1.25
        self.regime_core_weight = 0.75
        self.regime_sat_weight = 0.25
        self.regime_allow_offense = True
        self.regime_quality_only = False

    def download(self) -> None:
        tickers = list(
            dict.fromkeys(
                [
                    self.cfg.core_ticker,
                    self.cfg.cash_proxy,
                    "^VIX",
                    *self.cfg.sat_tickers,
                ]
            )
        )
        end = self.cfg.end_date or datetime.date.today().isoformat()
        print(f"📥 下載 OHLC：{tickers} ({self.cfg.start_date} → {end})")
        raw = yf.download(
            tickers,
            start=self.cfg.start_date,
            end=end,
            auto_adjust=True,
            group_by="ticker",
            threads=True,
            progress=False,
        )
        if raw.empty:
            raise RuntimeError("無法下載回測資料")

        self.ohlc = {}
        self.indicators = {}
        for ticker in tickers:
            try:
                if isinstance(raw.columns, pd.MultiIndex):
                    df = raw[ticker].copy()
                else:
                    df = raw.copy()
                df = df[["Open", "High", "Low", "Close"]].dropna()
                df = df.astype("float64")
                if ticker == "^VIX":
                    if len(df) < 30:
                        print(f"⚠️ {ticker} 資料不足，跳過")
                        continue
                    self.ohlc[ticker] = df
                    continue
                if len(df) < MA_WINDOW + 5:
                    print(f"⚠️ {ticker} 資料不足，跳過")
                    continue
                self.ohlc[ticker] = df
                self.indicators[ticker] = build_indicator_frame(df)
            except Exception as exc:
                print(f"⚠️ {ticker} 處理失敗：{exc}")

        required = {self.cfg.core_ticker, self.cfg.cash_proxy}
        missing = required - set(self.ohlc)
        if missing:
            raise RuntimeError(f"缺少必要標的：{sorted(missing)}")
        if "^VIX" not in self.ohlc:
            print("⚠️ 無 VIX，政權預警將缺少波動維度")

    def _common_index(self) -> pd.DatetimeIndex:
        # 核心 + 現金必須有；衛星允許缺資料日（掃描時跳過）
        base = self.ohlc[self.cfg.core_ticker].index.intersection(
            self.ohlc[self.cfg.cash_proxy].index
        )
        if len(base) == 0:
            raise RuntimeError("無共同交易日")
        return pd.DatetimeIndex(sorted(base))

    def _mark_equity(self, date: pd.Timestamp) -> float:
        core_px = float(self.ohlc[self.cfg.core_ticker].loc[date, "Close"])
        cash_px = float(self.ohlc[self.cfg.cash_proxy].loc[date, "Close"])
        core_value = self.core_shares * core_px
        sat_value = self.sat_sgov_shares * cash_px
        if self.sat_position is not None:
            pos = self.sat_position
            stock_px = float(self.ohlc[pos.ticker].loc[date, "Close"])
            sat_value += pos.shares * stock_px
        return core_value + sat_value

    def _apply_regime(self, date: pd.Timestamp) -> None:
        """週五更新政權；依 coreWeight 再平衡核心 vs 現金袖套（衛星持倉不動）。"""
        voo = self.ohlc[self.cfg.core_ticker].loc[:date]
        if len(voo) < MA_WINDOW:
            return

        vix_level: float | None = None
        vix_series: pd.Series | None = None
        vix_df = self.ohlc.get("^VIX")
        if vix_df is not None:
            vix_hist = vix_df.loc[:date]
            if not vix_hist.empty:
                vix_series = vix_hist["Close"].astype(float)
                try:
                    vix_level = float(vix_series.iloc[-1])
                except (TypeError, ValueError, IndexError):
                    vix_level = None

        try:
            regime = build_trend_regime(
                voo,
                vix_level=vix_level,
                vix_series=vix_series,
                defense_report=_EMPTY_DEFENSE,
            )
        except Exception as exc:
            print(f"⚠️ 政權計算失敗 {date.date()}：{exc}")
            return

        plan = regime.get("execution") or {}
        self.regime_state = str(regime.get("state") or "unknown")
        self.regime_stop_mult = float(plan.get("stopMult") or 1.0)
        self.regime_core_weight = float(plan.get("coreWeight", self.cfg.core_weight))
        self.regime_sat_weight = float(plan.get("satWeight", self.cfg.sat_weight))
        self.regime_allow_offense = bool(plan.get("allowOffense", True))
        self.regime_quality_only = bool(plan.get("qualityOnly", False))

        # 有衛星股票倉時不強平；只調核心 vs 現金
        if self.sat_position is not None or self.pending is not None:
            return

        equity = self._mark_equity(date)
        if equity <= 0:
            return
        core_px = float(self.ohlc[self.cfg.core_ticker].loc[date, "Close"])
        cash_px = float(self.ohlc[self.cfg.cash_proxy].loc[date, "Close"])
        if core_px <= 0 or cash_px <= 0:
            return

        target_core = equity * self.regime_core_weight
        current_core = self.core_shares * core_px
        delta = target_core - current_core
        # 忽略過小再平衡（減少摩擦噪音）
        if abs(delta) < equity * 0.02:
            return

        if delta > 0:
            # 買核心：現金換 VOO
            buy_notional = min(delta, self.sat_sgov_shares * cash_px * 0.98)
            if buy_notional <= 0:
                return
            fill = apply_trade_friction(core_px, "buy", self.cfg)
            shares = buy_notional / fill
            self.core_shares += shares
            self.sat_sgov_shares -= (shares * fill) / cash_px
        else:
            # 賣核心：VOO 換現金
            sell_notional = min(-delta, current_core * 0.98)
            if sell_notional <= 0:
                return
            fill = apply_trade_friction(core_px, "sell", self.cfg)
            shares = sell_notional / fill
            shares = min(shares, self.core_shares)
            self.core_shares -= shares
            self.sat_sgov_shares += (shares * fill) / cash_px

    def _execute_pending(self, date: pd.Timestamp, total_equity: float) -> None:
        if self.pending is None:
            return
        order = self.pending
        self.pending = None

        if order.kind == "enter":
            if self.sat_position is not None:
                return
            if order.ticker not in self.ohlc or date not in self.ohlc[order.ticker].index:
                return
            open_px = float(self.ohlc[order.ticker].loc[date, "Open"])
            fill_px = apply_trade_friction(open_px, "buy", self.cfg)
            atr = order.atr_at_signal
            if atr <= 0:
                return
            stop_dist = atr * order.atr_mult
            risk_amount = total_equity * (self.cfg.risk_per_trade_pct / 100)
            cash_px = float(self.ohlc[self.cfg.cash_proxy].loc[date, "Open"])
            cash = self.sat_sgov_shares * cash_px
            max_by_risk = risk_amount / stop_dist
            max_by_cash = (cash / fill_px) * 0.98 if fill_px > 0 else 0.0
            shares = min(max_by_risk, max_by_cash)
            if shares <= 0:
                return
            cost = shares * fill_px
            self.sat_sgov_shares -= cost / cash_px
            self.sat_position = Position(
                ticker=order.ticker,
                entry_date=date,
                entry_price=fill_px,
                shares=shares,
                trail_stop=fill_px - stop_dist,
                atr_mult=order.atr_mult,
                time_stop_days=order.time_stop_days,
                signal_date=order.signal_date,
            )
            return

        if order.kind == "exit" and self.sat_position is not None:
            pos = self.sat_position
            if date not in self.ohlc[pos.ticker].index:
                self.pending = order  # retry next day
                return
            open_px = float(self.ohlc[pos.ticker].loc[date, "Open"])
            fill_px = apply_trade_friction(open_px, "sell", self.cfg)
            proceeds = pos.shares * fill_px
            cash_px = float(self.ohlc[self.cfg.cash_proxy].loc[date, "Open"])
            self.sat_sgov_shares += proceeds / cash_px
            hold_days = (date - pos.entry_date).days
            pnl_pct = (fill_px / pos.entry_price - 1) * 100
            self.trades.append(
                {
                    "ticker": pos.ticker,
                    "signalDate": pos.signal_date.strftime("%Y-%m-%d"),
                    "entryDate": pos.entry_date.strftime("%Y-%m-%d"),
                    "exitDate": date.strftime("%Y-%m-%d"),
                    "entryPrice": round(pos.entry_price, 4),
                    "exitPrice": round(fill_px, 4),
                    "pnlPct": round(pnl_pct, 2),
                    "exitReason": order.reason,
                    "holdDays": hold_days,
                }
            )
            self.sat_position = None

    def _scan_entry_signal(self, date: pd.Timestamp) -> None:
        if self.sat_position is not None or self.pending is not None:
            return
        if self.regime_sat_weight <= 0.01:
            return

        best_score = 0.0
        best_ticker: str | None = None
        best_params: dict[str, Any] | None = None
        best_atr = 0.0

        for ticker in self.cfg.sat_tickers:
            group = (SATELLITE_META.get(ticker) or {}).get("group", "")
            if not self.regime_allow_offense and group not in DEFENSE_GROUPS:
                continue
            ind = self.indicators.get(ticker)
            if ind is None or date not in ind.index:
                continue
            row = ind.loc[date]
            avg_atr = row["avg_atr_pct"]
            atr = row["atr14"]
            if pd.isna(avg_atr) or pd.isna(atr) or float(atr) <= 0:
                continue
            params = get_adaptive_params(float(avg_atr), self.cfg)
            score = blue_score_at_row(row, params)
            if self.regime_quality_only and score <= 0:
                continue
            if score > best_score:
                best_score = score
                best_ticker = ticker
                best_params = params
                best_atr = float(atr)

        if best_ticker and best_params and best_score > 0:
            self.pending = PendingOrder(
                kind="enter",
                ticker=best_ticker,
                signal_date=date,
                atr_mult=float(best_params["atrMult"]) * self.regime_stop_mult,
                time_stop_days=int(best_params["timeStop"]),
                atr_at_signal=best_atr,
            )

    def _manage_position_signals(self, date: pd.Timestamp) -> None:
        if self.sat_position is None or self.pending is not None:
            return
        pos = self.sat_position
        if date not in self.indicators[pos.ticker].index:
            return
        ind = self.indicators[pos.ticker].loc[date]
        close = float(ind["close"])
        atr = ind["atr14"]
        hold_days = (date - pos.entry_date).days

        if not pd.isna(atr) and float(atr) > 0:
            new_stop = close - float(atr) * pos.atr_mult
            pos.trail_stop = max(pos.trail_stop, new_stop)

        reason: str | None = None
        avg_atr = ind["avg_atr_pct"]
        if not pd.isna(avg_atr):
            params = get_adaptive_params(float(avg_atr), self.cfg)
            if is_red_light_exit(ind, params):
                reason = "red_light"

        if reason is None and close <= pos.trail_stop:
            reason = "trailing_stop"
        if reason is None and hold_days >= pos.time_stop_days:
            reason = "time_stop"

        if reason:
            self.pending = PendingOrder(
                kind="exit",
                ticker=pos.ticker,
                signal_date=date,
                reason=reason,
            )

    def run(
        self,
        trade_start: datetime.date | None = None,
        trade_end: datetime.date | None = None,
        label: str | None = None,
    ) -> dict[str, Any]:
        """
        執行回測。
        trade_start/trade_end：實際下單區間（指標可用更早資料做 MA200 warmup）。
        """
        if not self.ohlc:
            self.download()

        self._reset_state()
        dates = self._common_index()

        # warmup：trade_start 前至少保留 MA_WINDOW 根 K
        if trade_start is not None:
            ts = pd.Timestamp(trade_start)
            prior = dates[dates < ts]
            if len(prior) >= MA_WINDOW:
                warmup_start = prior[-(MA_WINDOW)]
            elif len(prior) > 0:
                warmup_start = prior[0]
            else:
                warmup_start = dates[0]
            dates = dates[dates >= warmup_start]

        if trade_end is not None:
            te = pd.Timestamp(trade_end)
            dates = dates[dates <= te]

        if len(dates) < MA_WINDOW + 2:
            raise RuntimeError(f"回測有效交易日不足：{label or 'window'}")

        # 實際交易日起點
        if trade_start is not None:
            trade_dates = dates[dates >= pd.Timestamp(trade_start)]
        else:
            trade_dates = dates[MA_WINDOW:]

        if len(trade_dates) < 2:
            raise RuntimeError(f"交易區間過短：{label or 'window'}")

        start_date = trade_dates[0]
        # 開倉前先套用當日政權權重
        self._apply_regime(start_date)
        core_w = self.regime_core_weight
        sat_w = max(0.0, 1.0 - core_w)

        core_open = float(self.ohlc[self.cfg.core_ticker].loc[start_date, "Open"])
        cash_open = float(self.ohlc[self.cfg.cash_proxy].loc[start_date, "Open"])
        core_fill = apply_trade_friction(core_open, "buy", self.cfg)
        cash_fill = apply_trade_friction(cash_open, "buy", self.cfg)

        self.core_shares = (self.cfg.initial_capital * core_w) / core_fill
        self.sat_sgov_shares = (self.cfg.initial_capital * sat_w) / cash_fill

        tag = label or f"{trade_dates[0].date()}→{trade_dates[-1].date()}"
        print(
            f"🚀 回測 {tag}：{trade_dates[0].date()} → {trade_dates[-1].date()}"
            f"（開倉政權 {self.regime_state} · core {core_w:.0%}）"
        )

        for date in trade_dates:
            equity = self._mark_equity(date)
            self._execute_pending(date, equity)
            equity = self._mark_equity(date)
            self.equity_curve.append(equity)
            self.dates.append(date)
            # 週五（或首日）更新多時間框架政權並再平衡
            if date == trade_dates[0] or date.weekday() == 4:
                self._apply_regime(date)
            self._manage_position_signals(date)
            self._scan_entry_signal(date)

        # 年末強制平倉，讓逐年獨立績效乾淨
        if self.sat_position is not None and len(self.dates) > 0:
            last = self.dates[-1]
            pos = self.sat_position
            if last in self.ohlc[pos.ticker].index:
                close_px = float(self.ohlc[pos.ticker].loc[last, "Close"])
                fill_px = apply_trade_friction(close_px, "sell", self.cfg)
                cash_px = float(self.ohlc[self.cfg.cash_proxy].loc[last, "Close"])
                self.sat_sgov_shares += (pos.shares * fill_px) / cash_px
                self.trades.append(
                    {
                        "ticker": pos.ticker,
                        "signalDate": pos.signal_date.strftime("%Y-%m-%d"),
                        "entryDate": pos.entry_date.strftime("%Y-%m-%d"),
                        "exitDate": last.strftime("%Y-%m-%d"),
                        "entryPrice": round(pos.entry_price, 4),
                        "exitPrice": round(fill_px, 4),
                        "pnlPct": round((fill_px / pos.entry_price - 1) * 100, 2),
                        "exitReason": "period_end",
                        "holdDays": (last - pos.entry_date).days,
                    }
                )
                self.sat_position = None
                self.equity_curve[-1] = self._mark_equity(last)

        print(f"✅ {tag} 完成，共 {len(self.trades)} 筆交易")
        return self._report(label=label)

    def _report(self, label: str | None = None) -> dict[str, Any]:
        equity = pd.Series(self.equity_curve, index=self.dates)
        returns = equity.pct_change().dropna()
        total_return = (equity.iloc[-1] / self.cfg.initial_capital - 1) * 100
        n_days = max((equity.index[-1] - equity.index[0]).days, 1)
        cagr = ((equity.iloc[-1] / self.cfg.initial_capital) ** (365.25 / n_days) - 1) * 100
        drawdown = equity / equity.cummax() - 1
        max_dd = float(drawdown.min() * 100)
        excess = returns - (0.04 / 252)
        sharpe = (
            float(np.sqrt(252) * excess.mean() / excess.std())
            if len(excess) and excess.std() != 0
            else 0.0
        )

        trades_df = pd.DataFrame(self.trades)
        if not trades_df.empty:
            win_pnls = trades_df.loc[trades_df["pnlPct"] > 0, "pnlPct"]
            loss_pnls = trades_df.loc[trades_df["pnlPct"] <= 0, "pnlPct"]
            win_rate = float((trades_df["pnlPct"] > 0).mean() * 100)
            avg_win = float(win_pnls.mean()) if len(win_pnls) else 0.0
            avg_loss = float(loss_pnls.mean()) if len(loss_pnls) else 0.0
            avg_hold = float(trades_df["holdDays"].mean())
            if np.isnan(avg_hold):
                avg_hold = 0.0
        else:
            win_rate = avg_win = avg_loss = avg_hold = 0.0

        voo = self.ohlc[self.cfg.core_ticker]["Close"].reindex(equity.index).ffill()
        voo_ret = (float(voo.iloc[-1]) / float(voo.iloc[0]) - 1) * 100

        return {
            "label": label,
            "startDate": equity.index[0].strftime("%Y-%m-%d"),
            "endDate": equity.index[-1].strftime("%Y-%m-%d"),
            "totalReturnPct": round(total_return, 2),
            "cagrPct": round(cagr, 2),
            "maxDrawdownPct": round(max_dd, 2),
            "sharpeRatio": round(sharpe, 2),
            "totalTrades": len(self.trades),
            "winRatePct": round(win_rate, 1),
            "avgWinPct": round(avg_win, 2),
            "avgLossPct": round(avg_loss, 2),
            "avgHoldDays": round(avg_hold, 1),
            "finalEquity": round(float(equity.iloc[-1]), 2),
            "vooBuyHoldReturnPct": round(voo_ret, 2),
            "trades": self.trades[-20:],
        }


def _decade_window(end: datetime.date | None = None) -> tuple[datetime.date, datetime.date]:
    end_d = end or datetime.date.today()
    start_d = datetime.date(end_d.year - DECADE_YEARS, end_d.month, end_d.day)
    return start_d, end_d


def run_decade_backtests(config: StrategyConfig | None = None) -> dict[str, Any]:
    """
    回傳：
    - full10y：連續 10 年一整段
    - yearly：同一 10 年內，每年獨立重啟資金的 1 年回測
    """
    end_d = datetime.date.today()
    if config and config.end_date:
        end_d = datetime.date.fromisoformat(config.end_date)
    start_d, end_d = _decade_window(end_d)

    # 多抓 1 年供 MA200 warmup
    warmup_start = datetime.date(start_d.year - 1, start_d.month, start_d.day)
    base = config or StrategyConfig()
    cfg = replace(
        deepcopy(base),
        start_date=warmup_start.isoformat(),
        end_date=end_d.isoformat(),
        cash_proxy=DECADE_CASH_PROXY,
    )

    engine = CoreSatelliteBacktest(cfg)
    engine.download()

    print("\n======== ① 完整 10 年連續回測 ========")
    full = engine.run(trade_start=start_d, trade_end=end_d, label="full_10y")

    print("\n======== ② 逐年獨立回測（1Y × 10）========")
    yearly: list[dict[str, Any]] = []
    for year in range(start_d.year, end_d.year + 1):
        y_start = datetime.date(year, 1, 1)
        y_end = datetime.date(year, 12, 31)
        if y_end < start_d or y_start > end_d:
            continue
        y_start = max(y_start, start_d)
        y_end = min(y_end, end_d)
        try:
            report = engine.run(
                trade_start=y_start,
                trade_end=y_end,
                label=str(year),
            )
            report["year"] = year
            yearly.append(report)
        except Exception as exc:
            print(f"⚠️ {year} 跳過：{exc}")

    return {
        "version": 3,
        "updatedAt": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "mode": "decade_full_plus_yearly",
        "config": {
            "coreWeight": cfg.core_weight,
            "satWeight": cfg.sat_weight,
            "riskPerTradePct": cfg.risk_per_trade_pct,
            "commissionRate": cfg.commission_rate,
            "slippageRate": cfg.slippage_rate,
            "execution": "signal_close_T_fill_open_T1",
            "regime": "mtf_weekly_friday_rebalance",
            "regimeNote": (
                "週線→日線 Bull/Transition/Bear；週五再平衡核心%；"
                "停損×stopMult；永不空手；歷史回測不含即時防禦 RS"
            ),
            "cashProxy": cfg.cash_proxy,
            "cashProxyNote": "10 年回測使用 BIL（SGOV 上市較晚）",
            "decadeStart": start_d.isoformat(),
            "decadeEnd": end_d.isoformat(),
            "years": DECADE_YEARS,
        },
        "full10y": full,
        "yearly": yearly,
    }


def write_backtest_summary(report: dict[str, Any] | None = None) -> Path:
    payload = report if report is not None else run_decade_backtests()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    SUMMARY_PATH.write_text(
        f"{json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)}\n",
        encoding="utf-8",
    )
    print(f"📄 {SUMMARY_PATH.relative_to(_ROOT.parent)} 已更新")
    return SUMMARY_PATH


def _print_block(title: str, r: dict[str, Any]) -> None:
    print(f"\n[{title}] {r.get('startDate')} → {r.get('endDate')}")
    print(f"  總報酬:   {r['totalReturnPct']:+.2f}%")
    print(f"  CAGR:     {r['cagrPct']:+.2f}%")
    print(f"  最大回撤: {r['maxDrawdownPct']:.2f}%")
    print(f"  夏普:     {r['sharpeRatio']:.2f}")
    print(f"  交易筆數: {r['totalTrades']} · 勝率 {r['winRatePct']:.1f}%")
    print(f"  VOO B&H:  {r['vooBuyHoldReturnPct']:+.2f}%")


def main() -> None:
    print("=" * 60)
    print("  核心-衛星 v7.3+MTF：10 年連續 + 逐年 1Y 回測")
    print("=" * 60)
    report = run_decade_backtests()
    write_backtest_summary(report)
    _print_block("完整 10 年", report["full10y"])
    print("\n---- 逐年獨立 ----")
    for y in report["yearly"]:
        _print_block(str(y.get("year")), y)


if __name__ == "__main__":
    main()
