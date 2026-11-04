"""v1: overnight US -> Taiwan next-day gap validation (US + ADR + TWD).

Method (the discipline that matters):
  - Target: gap_t = (open_t - prior Taiwan close) / prior Taiwan close * 100,
    for TAIEX (^TWII) and TSMC (2330.TW) separately.
  - Features for Taiwan day t come ONLY from US rows with date strictly < t
    (latest US close before t, % change computed within the US series).
    This is the information-time alignment; using a same-calendar-date US
    close would leak ~17 hours of future information (the flaw found in the
    Nifty50 opening-price repo this work started from).
  - Chronological split only: train <= 2021-10-29, test >= 2021-11-01.
    No pre-split balancing (no SMOTE before the split), no shuffling.
  - Crash days are kept (largest test gaps: 2025-04-07 tariff crash).
  - Every model is reported against the zero-gap baseline and against
    naive baselines (always-majority class, follow-ADR-sign).
  - OLS via numpy lstsq; sklearn is not required.

Outputs (into --data-dir, default: data/ next to this script):
  aligned_dataset.csv   Taiwan days with gaps + US features (information-time aligned)

Usage:
  python validate_gaps.py [--data-dir DIR]
"""

import argparse
import os

import numpy as np
import pandas as pd

FEAT_MAP = {
    "SPX": "SPX_close",
    "SOX": "SOX_close",
    "NDX": "NDX_close",
    "TSM_ADR": "TSM_ADR_close",
    "NVDA": "NVDA_close",
    "TWD": "TWD_close",
}

# Pinned sanity anchors (TWSE-verified closes, 2026-11-02/03). If Yahoo revises
# history, the diff prints here instead of silently changing results.
SANITY = [
    ("2026-11-03", "TWII_open", 44481.59),
    ("2026-11-03", "TWII_close", 43307.54),
    ("2026-11-03", "TSMC_open", 2300.0),
    ("2026-11-03", "TSMC_close", 2295.0),
    ("2026-11-02", "TSMC_close", 2330.0),
]

MODELS = {
    "SPX only": ["SPX"],
    "SOX only": ["SOX"],
    "SPX+SOX": ["SPX", "SOX"],
    "ADR only": ["TSM_ADR"],
    "SPX+SOX+ADR": ["SPX", "SOX", "TSM_ADR"],
    "SPX+SOX+ADR+TWD": ["SPX", "SOX", "TSM_ADR", "TWD"],
    "all (SPX+SOX+NDX+ADR+NVDA+TWD)": ["SPX", "SOX", "NDX", "TSM_ADR", "NVDA", "TWD"],
}


def ols_fit(X, y):
    X1 = np.column_stack([np.ones(len(X)), X])
    beta, *_ = np.linalg.lstsq(X1, y, rcond=None)
    return beta


def ols_pred(beta, X):
    return np.column_stack([np.ones(len(X)), X]) @ beta


def report(target, train, test, models):
    y_te = test[target].values
    print(f"\n===== {target} gap, TEST (n={len(test)}) =====")
    print(f"  zero baseline MAE: {np.mean(np.abs(y_te)):.4f}")
    for name, feats in models.items():
        beta = ols_fit(train[feats].values, train[target].values)
        p = ols_pred(beta, test[feats].values)
        mae = np.mean(np.abs(p - y_te))
        dacc = np.mean(np.sign(p) == np.sign(y_te)) * 100
        mask = np.abs(y_te) > 0.25
        dacc_big = np.mean(np.sign(p[mask]) == np.sign(y_te[mask])) * 100
        print(f"  {name:28s} MAE {mae:.4f}  dirAcc {dacc:5.1f}%"
              f"  dirAcc(|gap|>0.25%) {dacc_big:5.1f}%  coef {np.round(beta, 4)}")


def to_class(g):
    return np.where(g > 0.25, "positive",
                    np.where(g < -0.25, "negative", "flat"))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--data-dir",
        default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"),
    )
    args = ap.parse_args()

    tw = pd.read_csv(os.path.join(args.data_dir, "taiwan_daily.csv"),
                     index_col=0, parse_dates=True)
    us = pd.read_csv(os.path.join(args.data_dir, "us_daily.csv"),
                     index_col=0, parse_dates=True)

    for d, col, expect in SANITY:
        try:
            v = tw.loc[d, col]
            print(f"sanity {d} {col}: yfinance={v} expected~{expect} "
                  f"diff={abs(v - expect):.2f}")
        except KeyError:
            print(f"sanity {d} {col}: not in downloaded window (skipped)")

    tw = tw.sort_index()
    tw = tw[(tw[["TWII_open", "TSMC_open"]] > 0).all(axis=1)]
    tw = tw.dropna(subset=["TWII_open", "TSMC_open"])
    # Targets use the PREVIOUS Taiwan trading day close, so a NaN current
    # close (yfinance ^TWII quirk) does not drop the day.
    for tgt in ["TWII", "TSMC"]:
        tw[f"{tgt}_gap"] = ((tw[f"{tgt}_open"] - tw[f"{tgt}_close"].shift(1))
                            / tw[f"{tgt}_close"].shift(1) * 100)

    us_pct = us[[c for c in us.columns]].copy().pct_change() * 100
    us_dates = us_pct.index
    rows = []
    for t in tw.index:
        prior = us_dates[us_dates < t]
        if len(prior) == 0:
            continue
        d = prior.max()
        r = {"date": t}
        for f, col in FEAT_MAP.items():
            r[f] = us_pct.loc[d, col]
        rows.append(r)
    feat = pd.DataFrame(rows).set_index("date")
    data = tw.join(feat, how="inner")
    data = data.dropna(subset=["TWII_gap", "TSMC_gap"] + list(FEAT_MAP.keys()))
    print("aligned rows:", len(data), "from", data.index.min().date(),
          "to", data.index.max().date())
    print("dropped (missing feature) rows:", len(tw) - len(data))

    train = data[data.index <= "2021-10-29"]
    test = data[data.index >= "2021-11-01"]
    print(f"train n={len(train)}  test n={len(test)}")
    print(f"test |gap| mean: TAIEX {test['TWII_gap'].abs().mean():.3f}  "
          f"TSMC {test['TSMC_gap'].abs().mean():.3f}")
    print(f"test max |gap|: TAIEX {test['TWII_gap'].abs().max():.2f} on "
          f"{test['TWII_gap'].abs().idxmax().date()}  TSMC "
          f"{test['TSMC_gap'].abs().max():.2f} on "
          f"{test['TSMC_gap'].abs().idxmax().date()}")
    print(f"test days |gap|>0.25%: TAIEX "
          f"{(test['TWII_gap'].abs() > 0.25).mean() * 100:.1f}%  TSMC "
          f"{(test['TSMC_gap'].abs() > 0.25).mean() * 100:.1f}%")

    report("TWII_gap", train, test, MODELS)
    report("TSMC_gap", train, test, MODELS)

    # Nifty-style 3-class framing for the best regression model, done honestly:
    # no balancing, chronological split, naive baselines shown alongside.
    for target, feats in [("TWII_gap", ["SPX", "SOX", "TSM_ADR"]),
                          ("TSMC_gap", ["SPX", "SOX", "TSM_ADR"])]:
        beta = ols_fit(train[feats].values, train[target].values)
        p = ols_pred(beta, test[feats].values)
        y_te = test[target].values
        pred_c, true_c = to_class(p), to_class(y_te)
        acc = np.mean(pred_c == true_c) * 100
        maj = pd.Series(true_c).value_counts(normalize=True).iloc[0] * 100
        adr_sign = np.sign(test["TSM_ADR"].values)
        naive_c = np.where(adr_sign > 0, "positive",
                           np.where(adr_sign < 0, "negative", "flat"))
        naive_acc = np.mean(naive_c == true_c) * 100
        print(f"\n3-class (flat |gap|<=0.25%) {target}: model {acc:.1f}%  "
              f"vs always-majority {maj:.1f}%  vs follow-ADR-sign {naive_acc:.1f}%")

    data.to_csv(os.path.join(args.data_dir, "aligned_dataset.csv"))
    print("\nsaved aligned_dataset.csv")


if __name__ == "__main__":
    main()
