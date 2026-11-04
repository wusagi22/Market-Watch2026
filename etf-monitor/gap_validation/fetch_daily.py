"""Download daily OHLC data for the Taiwan gap validation.

Sources: Yahoo Finance (yfinance) only.
  Taiwan: ^TWII (TAIEX), 2330.TW (TSMC spot).
  US / FX: ^GSPC (S&P 500), ^SOX (PHLX Semiconductor), ^IXIC (Nasdaq),
           TSM (TSMC ADR), NVDA, TWD=X (USD/TWD).

Outputs (into --out-dir, default: data/ next to this script):
  taiwan_daily.csv   TWII_open/close, TSMC_open/close by Taiwan trading day
  us_daily.csv       US closes by US trading day

Caveats (see README.md):
  - This is Yahoo Finance data, not exchange-official data.
  - yfinance ^TWII can return NaN for the latest close; validate_gaps.py
    builds gaps from open vs the PREVIOUS close, so a missing current close
    does not drop the day.
  - Night-session data is NOT fetched here; it comes from TAIFEX official
    daily files via parse_night.py (manual download, no login required).

Usage:
  python fetch_daily.py [--start YYYY-MM-DD] [--end YYYY-MM-DD] [--out-dir DIR]
"""

import argparse
import os

import pandas as pd
import yfinance as yf

DEFAULT_START = "2016-01-01"

TICKERS = {
    "TWII": "^TWII",
    "TSMC": "2330.TW",
    "SPX": "^GSPC",
    "SOX": "^SOX",
    "NDX": "^IXIC",
    "TSM_ADR": "TSM",
    "NVDA": "NVDA",
    "TWD": "TWD=X",
}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--start", default=DEFAULT_START)
    ap.add_argument("--end", default=None, help="default: today")
    ap.add_argument(
        "--out-dir",
        default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"),
    )
    args = ap.parse_args()
    os.makedirs(args.out_dir, exist_ok=True)

    frames = {}
    for name, tk in TICKERS.items():
        df = yf.download(tk, start=args.start, end=args.end,
                         auto_adjust=False, progress=False)
        if df.empty:
            print(name, "EMPTY")
            continue
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        df = df[["Open", "Close"]].copy()
        df.columns = [f"{name}_open" if c == "Open" else f"{name}_close"
                      for c in df.columns]
        df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
        frames[name] = df
        print(name, len(df), df.index.min().date(), "->", df.index.max().date())

    tw = frames["TWII"].join(frames["TSMC"], how="outer")
    tw.to_csv(os.path.join(args.out_dir, "taiwan_daily.csv"))

    us = None
    for name in ["SPX", "SOX", "NDX", "TSM_ADR", "NVDA", "TWD"]:
        d = frames[name][[f"{name}_close"]].copy()
        us = d if us is None else us.join(d, how="outer")
    us.to_csv(os.path.join(args.out_dir, "us_daily.csv"))
    print("saved.")


if __name__ == "__main__":
    main()
