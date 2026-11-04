"""Append the latest TAIFEX TX night-session row to night_series.csv.

Source: TAIFEX open-data endpoint (free, no key), which returns ONLY the
latest trading day, split into 一般 / 盤後 sessions:
  https://www.taifex.com.tw/data_gov/taifex_open_data.asp?data_name=DailyMarketReportFut

Why this script exists: the multi-year history in night_series.csv comes
from manual downloads (see parse_night.py), but going forward one new row
per trading day is enough, and the open-data endpoint provides exactly that.

Known limitation (observed 2026-11-04): at 11:02 SGT the endpoint still
showed 20261103 rows, i.e. it lags the just-ended night session. The script
is therefore idempotent and safe to run twice a day: it appends only when
the endpoint's date is newer than the series' last date, and otherwise
exits with "no new row". A stale endpoint never overwrites or fabricates
a row. The pre-open prediction for day t still comes from live 06:00
sources (morning briefing), not from this file alone.

Row construction mirrors parse_night.py: near-month = smallest 6-digit
monthly expiry with a valid 最後成交價; night_ret from the 盤後 row's own
漲跌價 (robust across monthly rollover); prev_settle = the most recent
non-null day_settle already in the series; day_* from the same file's
一般 near-month row (may be null if the day session has not ended yet).

Usage:
  python append_latest_night.py [--data-dir DIR] [--url URL]
"""

import argparse
import csv
import io
import os
import re
import urllib.request

DEFAULT_URL = ("https://www.taifex.com.tw/data_gov/taifex_open_data.asp"
               "?data_name=DailyMarketReportFut")


def num(s):
    if s is None:
        return None
    s = str(s).replace(",", "").strip()
    if s in ("", "-", "NULL"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--data-dir",
        default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"),
    )
    ap.add_argument("--url", default=DEFAULT_URL)
    args = ap.parse_args()

    series_path = os.path.join(args.data_dir, "night_series.csv")
    if not os.path.exists(series_path):
        raise SystemExit(f"night_series.csv not found in {args.data_dir}; "
                         "build history with parse_night.py first, do not "
                         "fabricate it from this endpoint.")

    req = urllib.request.Request(args.url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read()
    for enc in ["utf-8-sig", "big5"]:
        try:
            txt = raw.decode(enc)
            break
        except Exception:
            continue
    else:
        raise SystemExit("could not decode TAIFEX open-data response")

    best = {}  # session -> row dict
    file_date = None
    for r in csv.DictReader(io.StringIO(txt)):
        r = {(k.strip() if k else k): (v.strip() if isinstance(v, str) else v)
             for k, v in r.items()}
        if (r.get("契約代號") or r.get("契約")) != "TX":
            continue
        d = (r.get("日期") or r.get("交易日期") or "").replace("/", "")
        if not re.fullmatch(r"\d{8}", d):
            continue
        file_date = d
        exp = (r.get("到期月份(週別)") or "").strip()
        if not re.fullmatch(r"\d{6}", exp):
            continue  # monthly only
        sess = (r.get("交易時段") or "").strip()
        if sess not in ("一般", "盤後"):
            continue
        close = num(r.get("最後成交價") or r.get("收盤價"))
        if close is None:
            continue
        if sess not in best or exp < best[sess]["exp"]:
            best[sess] = {
                "exp": exp,
                "close": close,
                "settle": num(r.get("結算價")),
                "vol": num(r.get("合計成交量") or r.get("成交量")),
                "chg": num(r.get("漲跌價")),
            }

    if file_date is None or "盤後" not in best:
        raise SystemExit("no TX 盤後 row in TAIFEX open-data response")

    import pandas as pd
    series = pd.read_csv(series_path, dtype={"date": str})
    last_date = series["date"].max()
    if file_date <= last_date:
        print(f"no new row: endpoint date {file_date} <= series last {last_date}")
        return

    night = best["盤後"]
    day = best.get("一般", {})
    prev_settle = None
    for v in reversed(series["day_settle"].tolist()):
        if pd.notna(v):
            prev_settle = v
            break
    night_ret = None
    if night.get("chg") is not None and (night["close"] - night["chg"]) != 0:
        night_ret = night["chg"] / (night["close"] - night["chg"]) * 100
    row = {
        "date": file_date,
        "night_close": night["close"],
        "night_exp": night["exp"],
        "night_chg": night["chg"],
        "prev_settle": prev_settle,
        "night_ret": night_ret,
        "day_close": day.get("close"),
        "day_settle": day.get("settle"),
        "day_vol": day.get("vol"),
    }
    series = pd.concat([series, pd.DataFrame([row])], ignore_index=True)
    series.to_csv(series_path, index=False)
    print("appended:", row)


if __name__ == "__main__":
    main()
