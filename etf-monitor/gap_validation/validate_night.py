"""v2: add the TAIFEX TX night session to the gap validation.

Design (kept separate from v1 on purpose): night data starts 2021, so v2
refits ALL models on its own window -- train 2021-01-01 -> 2023-12-31
(n=728), test 2024-01-01 -> 2026-11-03 (n=684). v2 MAEs are NOT comparable
to v1's (this window is more volatile: zero baselines TAIEX 0.484,
TSMC 1.269 vs v1's 0.408 / 1.158). Compare models only within v2.

Merge: night_series.csv row dated t joins to the aligned gap row dated t
(the 盤後 row dated t is the session t-1 15:00 -> t 05:00, known pre-open).

Inputs (in --data-dir, default: data/ next to this script):
  aligned_dataset.csv  (output of validate_gaps.py)
  night_series.csv     (output of parse_night.py; a copy is shipped in data/)
Output: aligned_dataset_night.csv

Reference results (test set, 2024-01 -> 2026-11-03):
  model                TAIEX MAE / dirAcc   TSMC MAE / dirAcc
  SPX+SOX                0.371 / 77.6%        0.947 / 66.5%
  SPX+SOX+ADR            0.359 / 77.3%        0.855 / 69.7%
  night only             0.339 / 81.7%        0.792 / 75.4%
  ADR+night (best)       0.325 / 83.8%        0.726 / 76.5%
  SPX+SOX+ADR+night      0.328 / 83.9%        0.758 / 76.3%
  night_ret vs gap correlation (test): TAIEX 0.730, TSMC 0.782.
  Adding US indices on top of ADR+night HURTS TSMC (0.726 -> 0.758, SPX
  coefficient flips negative): multicollinearity -- night already embeds
  US overnight information.

Usage:
  python validate_night.py [--data-dir DIR]
"""

import argparse
import os

import numpy as np
import pandas as pd

MODELS = {
    "SPX+SOX": ["SPX", "SOX"],
    "SPX+SOX+ADR": ["SPX", "SOX", "TSM_ADR"],
    "night only": ["night_ret"],
    "ADR+night": ["TSM_ADR", "night_ret"],
    "SPX+SOX+ADR+night": ["SPX", "SOX", "TSM_ADR", "night_ret"],
}


def ols_fit(X, y):
    X1 = np.column_stack([np.ones(len(X)), X])
    beta, *_ = np.linalg.lstsq(X1, y, rcond=None)
    return beta


def ols_pred(beta, X):
    return np.column_stack([np.ones(len(X)), X]) @ beta


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--data-dir",
        default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"),
    )
    args = ap.parse_args()

    data = pd.read_csv(os.path.join(args.data_dir, "aligned_dataset.csv"),
                       index_col=0, parse_dates=True)
    night = pd.read_csv(os.path.join(args.data_dir, "night_series.csv"))
    night["date"] = pd.to_datetime(night["date"], format="%Y%m%d")
    night = night.set_index("date")[["night_ret", "night_close"]]

    merged = data.join(night, how="inner")
    merged = merged.dropna(subset=["night_ret"])
    print("merged rows:", len(merged), "from", merged.index.min().date(),
          "to", merged.index.max().date())

    train = merged[merged.index <= "2023-12-31"]
    test = merged[merged.index >= "2024-01-01"]
    print(f"train n={len(train)}  test n={len(test)}")

    for target in ["TWII_gap", "TSMC_gap"]:
        y_te = test[target].values
        print(f"\n===== {target} gap, TEST (n={len(test)}) =====")
        print(f"  zero baseline MAE: {np.mean(np.abs(y_te)):.4f}")
        for name, feats in MODELS.items():
            beta = ols_fit(train[feats].values, train[target].values)
            p = ols_pred(beta, test[feats].values)
            mae = np.mean(np.abs(p - y_te))
            dacc = np.mean(np.sign(p) == np.sign(y_te)) * 100
            print(f"  {name:22s} MAE {mae:.4f}  dirAcc {dacc:5.1f}%  "
                  f"coef {np.round(beta, 4)}")
        corr = np.corrcoef(test["night_ret"].values, y_te)[0, 1]
        print(f"  night_ret vs gap correlation (test): {corr:.3f}")

    merged.to_csv(os.path.join(args.data_dir, "aligned_dataset_night.csv"))
    print("\nsaved aligned_dataset_night.csv")


if __name__ == "__main__":
    main()
