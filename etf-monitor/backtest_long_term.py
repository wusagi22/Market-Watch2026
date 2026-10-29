"""backtest_long_term.py — 第 5 步：長期層門檻回測（報告用，不改現有門檻）

方法（事前定義，不事後挑門檻）：
- 標的：核心非槓桿 ETF：VOO、SPY、QQQ、SMH、VIG、SCHD。
  槓桿產品（SOXL、TQQQ、UVXY）依第 2 步已排除在長期買入池外，不納入。
- 期間：2020-01-01 起至執行日；訊號每月最後一個交易日取一次，避免日線訊號重疊。
- 訊號計算只用訊號日（含）以前的價格，絕不使用未來資料。
  買入分數與長期層函式直接沿用 rules.py，與日報同一套邏輯。
- 訊號分組（事前定義）：
  all：全部訊號（基準）；low：180 日區間位置 <= 0.20；
  high：180 日區間位置 >= 0.80；score4：五層分數 >= 4；
  score4_low：分數 >= 4 且區間位置 <= 0.50；avoid：分數 <= 1。
- 前瞻報酬：訊號日後 30 / 90 / 180 個交易日的價格報酬（僅價格，不含股息，
  因為日報用的是 Close 而非 Adj Close，回測與日報保持一致口徑）。
- 指標：樣本數、平均報酬、中位數報酬、正報酬比例、持有期內最差回落中位數。
- 限制：不含交易成本、稅、滑價；樣本數有限時不應外推為預測；
  本回測不修改任何門檻，門檻要改需另由 Serena 決定。

用法（在 repo 根目錄）：
  python etf-monitor/backtest_long_term.py
輸出：etf-monitor/data/backtest-long-term.json（表格數字由此而來）
"""

import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rules import (  # noqa: E402
    calc_buy_score,
    calc_long_term_drawdown,
    calc_long_term_volatility,
    calc_range_position,
)

SYMBOLS = ["VOO", "SPY", "QQQ", "SMH", "VIG", "SCHD"]
START = "2020-01-01"
HORIZONS = (30, 90, 180)
MIN_BARS = 200  # 需涵蓋 180 日長期層 + 90 日均線 + MACD 暖機

GROUPS = {
    "all": lambda s: True,
    "low_range_le20": lambda s: s["range_position"] <= 0.20,
    "high_range_ge80": lambda s: s["range_position"] >= 0.80,
    "score_ge4": lambda s: s["score"] >= 4,
    "score_ge4_and_range_le50": lambda s: s["score"] >= 4 and s["range_position"] <= 0.50,
    "avoid_score_le1": lambda s: s["score"] <= 1,
}


def _close_series(symbol: str, df: pd.DataFrame) -> pd.Series:
    if isinstance(df.columns, pd.MultiIndex):
        s = df["Close"][symbol]
    else:
        s = df["Close"]
    s = s.dropna()
    s.index = pd.to_datetime(s.index).tz_localize(None)
    return s


def _summarise(rows: list[dict]) -> dict:
    if not rows:
        return {"n": 0}
    out = {"n": len(rows)}
    for h in HORIZONS:
        rets = pd.Series([r[f"ret_{h}d"] for r in rows], dtype=float)
        dds = pd.Series([r[f"worst_dd_{h}d"] for r in rows], dtype=float)
        out[f"ret_{h}d_mean"] = round(float(rets.mean()), 4)
        out[f"ret_{h}d_median"] = round(float(rets.median()), 4)
        out[f"ret_{h}d_positive_pct"] = round(float((rets > 0).mean() * 100), 1)
        out[f"worst_dd_{h}d_median"] = round(float(dds.median()), 4)
    return out


def run() -> dict:
    import yfinance as yf

    df = yf.download(SYMBOLS, start=START, progress=False, auto_adjust=False)
    if df.empty:
        raise RuntimeError("yfinance 下載為空，無法回測（請檢查網路或 yfinance 狀態）")

    per_symbol: dict[str, list[dict]] = {}
    for sym in SYMBOLS:
        try:
            prices = _close_series(sym, df)
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ {sym} 資料讀取失敗：{exc}", file=sys.stderr)
            continue
        # 每月最後一個交易日（以位置取，避免 resample 索引對不上的問題）
        signal_positions = [
            i
            for i in range(len(prices))
            if i == len(prices) - 1 or prices.index[i].month != prices.index[i + 1].month
        ]
        rows: list[dict] = []
        for i in signal_positions:
            dt = prices.index[i]
            if i < MIN_BARS:
                continue
            trailing = prices.iloc[: i + 1]
            try:
                score = calc_buy_score(trailing)["total"]
                lt_vol = calc_long_term_volatility(trailing)
                lt_dd = calc_long_term_drawdown(trailing)
                rng = calc_range_position(trailing)
            except Exception:  # noqa: BLE001
                continue
            if pd.isna(rng) or pd.isna(score):
                continue
            entry = float(prices.iloc[i])
            row = {
                "symbol": sym,
                "date": str(dt.date()),
                "score": int(score),
                "lt_vol_60d": None if pd.isna(lt_vol) else round(float(lt_vol), 4),
                "lt_drawdown_180d": None if pd.isna(lt_dd) else round(float(lt_dd), 4),
                "range_position": round(float(rng), 4),
            }
            ok = True
            for h in HORIZONS:
                if i + h >= len(prices):
                    ok = False
                    break
                fwd = prices.iloc[i + 1 : i + h + 1]
                row[f"ret_{h}d"] = round(float(prices.iloc[i + h] / entry - 1), 4)
                row[f"worst_dd_{h}d"] = round(float(fwd.min() / entry - 1), 4)
            if not ok:
                continue
            rows.append(row)
        per_symbol[sym] = rows

    all_rows = [r for rows in per_symbol.values() for r in rows]
    if not all_rows:
        raise RuntimeError("沒有任何有效訊號樣本，無法回測")

    summary = {name: _summarise([r for r in all_rows if fn(r)]) for name, fn in GROUPS.items()}
    by_symbol = {sym: _summarise(rows) for sym, rows in per_symbol.items()}
    last_prices = {}
    for sym in SYMBOLS:
        try:
            last_prices[sym] = str(_close_series(sym, df).index[-1].date())
        except Exception:  # noqa: BLE001
            pass
    return {
        "method": "monthly signals, trailing-only, price-only (Close, no dividends), no costs",
        "symbols": SYMBOLS,
        "start": START,
        "price_last_date": max(last_prices.values()) if last_prices else None,
        "signal_last_date": str(max(r["date"] for r in all_rows)),
        "total_signals": len(all_rows),
        "summary": summary,
        "by_symbol": by_symbol,
        "signals": all_rows,
    }


def main() -> int:
    result = run()
    out = Path(__file__).resolve().parent / "data" / "backtest-long-term.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"訊號總數：{result['total_signals']}，價格最後日期：{result['price_last_date']}")
    print(f"已寫入：{out}")
    for name, s in result["summary"].items():
        print(name, s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
