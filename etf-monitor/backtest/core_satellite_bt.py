# ============================================================
# backtest/core_satellite_bt.py — v7.3 合規回測（T+1 open + 成本）
# ============================================================

from __future__ import annotations

import datetime
import json
import sys
from dataclasses import dataclass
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
    StrategyConfig,
    apply_trade_friction,
    blue_score_at_row,
    build_indicator_frame,
    get_adaptive_params,
    is_red_light_exit,
)

OUTPUT_DIR = _ROOT.parent / "docs" / "reports"
SUMMARY_PATH = OUTPUT_DIR / "core-satellite-backtest.json"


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
    # enter fields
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

    def download(self) -> None:
        tickers = list(
            dict.fromkeys(
                [self.cfg.core_ticker, self.cfg.cash_proxy, *self.cfg.sat_tickers]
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

        for ticker in tickers:
            try:
                if isinstance(raw.columns, pd.MultiIndex):
                    df = raw[ticker].copy()
                else:
                    df = raw.copy()
                df = df[["Open", "High", "Low", "Close"]].dropna()
                df = df.astype("float64")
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

    def _common_index(self) -> pd.DatetimeIndex:
        idx: pd.DatetimeIndex | None = None
        for df in self.ohlc.values():
            idx = df.index if idx is None else idx.intersection(df.index)
        if idx is None or len(idx) == 0:
            raise RuntimeError("無共同交易日")
        return pd.DatetimeIndex(sorted(idx))

    def _mark_equity(self, date: pd.Timestamp) -> float:
        core_px = float(self.ohlc[self.cfg.core_ticker].loc[date, "Close"])
        sgov_px = float(self.ohlc[self.cfg.cash_proxy].loc[date, "Close"])
        core_value = self.core_shares * core_px
        sat_value = self.sat_sgov_shares * sgov_px
        if self.sat_position is not None:
            pos = self.sat_position
            stock_px = float(self.ohlc[pos.ticker].loc[date, "Close"])
            sat_value += pos.shares * stock_px
        return core_value + sat_value

    def _execute_pending(self, date: pd.Timestamp, total_equity: float) -> None:
        if self.pending is None:
            return
        order = self.pending
        self.pending = None

        if order.kind == "enter":
            if self.sat_position is not None:
                return
            if order.ticker not in self.ohlc:
                return
            open_px = float(self.ohlc[order.ticker].loc[date, "Open"])
            fill_px = apply_trade_friction(open_px, "buy", self.cfg)
            atr = order.atr_at_signal
            if atr <= 0:
                return
            stop_dist = atr * order.atr_mult
            risk_amount = total_equity * (self.cfg.risk_per_trade_pct / 100)
            sgov_px = float(self.ohlc[self.cfg.cash_proxy].loc[date, "Open"])
            cash = self.sat_sgov_shares * sgov_px
            max_by_risk = risk_amount / stop_dist
            max_by_cash = (cash / fill_px) * 0.98 if fill_px > 0 else 0.0
            shares = min(max_by_risk, max_by_cash)
            if shares <= 0:
                return
            cost = shares * fill_px
            self.sat_sgov_shares -= cost / sgov_px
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
            open_px = float(self.ohlc[pos.ticker].loc[date, "Open"])
            fill_px = apply_trade_friction(open_px, "sell", self.cfg)
            proceeds = pos.shares * fill_px
            sgov_px = float(self.ohlc[self.cfg.cash_proxy].loc[date, "Open"])
            self.sat_sgov_shares += proceeds / sgov_px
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
        best_score = 0.0
        best_ticker: str | None = None
        best_params: dict[str, Any] | None = None
        best_atr = 0.0

        for ticker in self.cfg.sat_tickers:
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
                atr_mult=float(best_params["atrMult"]),
                time_stop_days=int(best_params["timeStop"]),
                atr_at_signal=best_atr,
            )

    def _manage_position_signals(self, date: pd.Timestamp) -> None:
        if self.sat_position is None or self.pending is not None:
            return
        pos = self.sat_position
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

    def run(self) -> dict[str, Any]:
        if not self.ohlc:
            self.download()

        dates = self._common_index()
        start_date = dates[0]

        core_open = float(self.ohlc[self.cfg.core_ticker].loc[start_date, "Open"])
        sgov_open = float(self.ohlc[self.cfg.cash_proxy].loc[start_date, "Open"])
        core_fill = apply_trade_friction(core_open, "buy", self.cfg)
        sgov_fill = apply_trade_friction(sgov_open, "buy", self.cfg)

        self.core_shares = (self.cfg.initial_capital * self.cfg.core_weight) / core_fill
        self.sat_sgov_shares = (self.cfg.initial_capital * self.cfg.sat_weight) / sgov_fill

        valid_dates = dates[MA_WINDOW:]
        if len(valid_dates) < 2:
            raise RuntimeError("回測有效交易日不足")

        print(f"🚀 回測區間：{valid_dates[0].date()} → {valid_dates[-1].date()}")
        for date in valid_dates:
            equity = self._mark_equity(date)
            self._execute_pending(date, equity)
            equity = self._mark_equity(date)
            self.equity_curve.append(equity)
            self.dates.append(date)
            self._manage_position_signals(date)
            self._scan_entry_signal(date)

        print(f"✅ 回測完成，共 {len(self.trades)} 筆交易")
        return self._report()

    def _report(self) -> dict[str, Any]:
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
            win_rate = float((trades_df["pnlPct"] > 0).mean() * 100)
            avg_win = float(trades_df.loc[trades_df["pnlPct"] > 0, "pnlPct"].mean() or 0)
            avg_loss = float(trades_df.loc[trades_df["pnlPct"] <= 0, "pnlPct"].mean() or 0)
            avg_hold = float(trades_df["holdDays"].mean())
        else:
            win_rate = avg_win = avg_loss = avg_hold = 0.0

        voo = self.ohlc[self.cfg.core_ticker]["Close"].reindex(equity.index).ffill()
        voo_ret = (float(voo.iloc[-1]) / float(voo.iloc[0]) - 1) * 100

        return {
            "version": 1,
            "updatedAt": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "config": {
                "coreWeight": self.cfg.core_weight,
                "satWeight": self.cfg.sat_weight,
                "riskPerTradePct": self.cfg.risk_per_trade_pct,
                "commissionRate": self.cfg.commission_rate,
                "slippageRate": self.cfg.slippage_rate,
                "execution": "signal_close_T_fill_open_T1",
                "startDate": self.cfg.start_date,
                "endDate": self.cfg.end_date or datetime.date.today().isoformat(),
            },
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


def write_backtest_summary(report: dict[str, Any] | None = None) -> Path:
    payload = report
    if payload is None:
        engine = CoreSatelliteBacktest()
        payload = engine.run()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    SUMMARY_PATH.write_text(
        f"{json.dumps(payload, ensure_ascii=False, indent=2)}\n",
        encoding="utf-8",
    )
    print(f"📄 {SUMMARY_PATH.relative_to(_ROOT.parent)} 已更新")
    return SUMMARY_PATH


def main() -> None:
    print("=" * 60)
    print("  核心-衛星 v7.3 合規回測（T+1 open + 0.1% 成本）")
    print("=" * 60)
    engine = CoreSatelliteBacktest()
    report = engine.run()
    write_backtest_summary(report)
    print("\n績效摘要")
    print(f"總報酬:   {report['totalReturnPct']:+.2f}%")
    print(f"CAGR:     {report['cagrPct']:+.2f}%")
    print(f"最大回撤: {report['maxDrawdownPct']:.2f}%")
    print(f"夏普:     {report['sharpeRatio']:.2f}")
    print(f"交易筆數: {report['totalTrades']}")
    print(f"勝率:     {report['winRatePct']:.1f}%")
    print(f"VOO B&H:  {report['vooBuyHoldReturnPct']:+.2f}%")


if __name__ == "__main__":
    main()
