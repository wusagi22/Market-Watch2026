"""Refit the ADR+night gap model on ALL merged data (trial coefficients).

This is the formula behind the one-line predicted gap trialled in the
weekday morning briefing (2026-11-05 ~ 11-11, observation only):
  TAIEX gap = 0.0382 + 0.0607 x ADR% + 0.3936 x night%
  TSMC  gap = 0.0305 + 0.2170 x ADR% + 0.9639 x night%
  (fit on 2021-01-04 -> 2026-11-03, n=1,412; reproduced by running this script)

Warnings, stated plainly:
  - This is an IN-SAMPLE refit on all data, including the v2 test window.
    Its in-sample MAE is optimistic; quote the OUT-OF-SAMPLE typical errors
    from validate_night.py instead (TAIEX +/-0.33pp, TSMC +/-0.73pp).
  - The output is a gap estimate for the open moment only, never a trading
    signal, never wired to the TSMC 2,300 tranche rule or any score.
  - Features: ADR% = prior US trading day TSM close % change (Yahoo Finance,
    single labelled source); night% = TAIFEX daily-report 盤後漲跌幅
    (night_ret in night_series.csv). If either feature is unverified on a
    given morning, the line stays blank -- never filled with stale numbers.

Usage:
  python fit_trial.py [--data-dir DIR]
"""

import argparse
import os

import numpy as np
import pandas as pd


def ols_fit(X, y):
    X1 = np.column_stack([np.ones(len(X)), X])
    beta, *_ = np.linalg.lstsq(X1, y, rcond=None)
    return beta


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--data-dir",
        default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"),
    )
    args = ap.parse_args()

    merged = pd.read_csv(
        os.path.join(args.data_dir, "aligned_dataset_night.csv"),
        index_col=0, parse_dates=True)
    merged = merged.dropna(subset=["TWII_gap", "TSMC_gap", "TSM_ADR", "night_ret"])
    print(f"rows: {len(merged)}  {merged.index.min().date()} -> "
          f"{merged.index.max().date()}")

    for target in ["TWII_gap", "TSMC_gap"]:
        beta = ols_fit(merged[["TSM_ADR", "night_ret"]].values,
                       merged[target].values)
        print(f"{target}: intercept {beta[0]:.4f}  ADR {beta[1]:.4f}  "
              f"night {beta[2]:.4f}")


if __name__ == "__main__":
    main()
