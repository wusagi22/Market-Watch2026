"""Parse TAIFEX official daily files into a TX night-session series.

Input (--taifex-dir): files downloaded by hand from the TAIFEX download page
  https://www.taifex.com.tw/cht/3/dlFutDailyMarketView
  (no login required):
  - annual all-product zips, one per year (2021-2025), Big5 CSV inside;
  - monthly TX-only CSVs for the current year (2026 files use the open-data
    header style). Both header styles are normalized here.
  The TAIFEX open-data endpoint only returns the LATEST day, and the
  >30-day tick history is paid, so the download page is the free route
  for multi-year history.

Attribution rule (TAIFEX-confirmed): the 盤後 row dated t IS the session
  t-1 15:00 -> t 05:00, known before t's 09:00 open, so it aligns to gap t.
  No shifting is applied here; validate_night.py merges on equal dates.

Rollover handling: on monthly expiry day (3rd Wednesday) the expiring
  contract's 結算價 shows 0, which breaks any "prior-day front-month
  settlement" computation on the next day (71 dates). The fix: night_ret
  is computed from the 盤後 row's OWN 漲跌價, which the exchange already
  computed against the same contract's prior settlement
  (e.g. 20210121 盤後 +59 = 15,792 - 202102-contract 01/20 settlement 15,733).
  Near-month = smallest 6-digit monthly expiry with a valid close.

Output (--out, default: data/night_series.csv next to this script):
  date, night_close, night_exp, night_chg, prev_settle, night_ret,
  day_close, day_settle, day_vol
  night_ret = 盤後漲跌價 / (盤後收盤價 - 盤後漲跌價) * 100

Verified anchors: 20261102 盤後 44,433; 20261103 盤後 44,310;
  20261104 盤後 43,779 (all match the TAIFEX daily report).

Usage:
  python parse_night.py --taifex-dir DIR [--out FILE]
"""

import argparse
import csv
import glob
import io
import os
import re
import zipfile

import pandas as pd


def read_rows(path):
    if path.endswith(".zip"):
        z = zipfile.ZipFile(path)
        raw = z.read(z.namelist()[0])
    else:
        raw = open(path, "rb").read()
    for enc in ["utf-8-sig", "big5"]:
        try:
            txt = raw.decode(enc)
            break
        except Exception:
            continue
    else:
        raise ValueError("decode fail " + path)
    rdr = csv.DictReader(io.StringIO(txt))
    for r in rdr:
        yield {(k.strip() if k else k): (v.strip() if isinstance(v, str) else v)
               for k, v in r.items()}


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
    ap.add_argument("--taifex-dir", required=True,
                    help="directory holding TAIFEX annual zips + monthly CSVs")
    ap.add_argument(
        "--out",
        default=os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "data", "night_series.csv"),
    )
    args = ap.parse_args()

    files = (sorted(glob.glob(os.path.join(args.taifex_dir, "*202*_fut.zip")))
             + sorted(glob.glob(os.path.join(args.taifex_dir, "*.csv"))))

    # per (date, session): pick smallest 6-digit monthly expiry with numeric close
    best = {}
    skipped = 0
    for f in files:
        for r in read_rows(f):
            contract = r.get("契約") or r.get("契約代號")
            if contract != "TX":
                continue
            d = (r.get("交易日期") or r.get("日期") or "").replace("/", "")
            if not re.fullmatch(r"\d{8}", d):
                skipped += 1
                continue
            exp = (r.get("到期月份(週別)") or "").strip()
            if not re.fullmatch(r"\d{6}", exp):
                continue  # monthly only
            sess = (r.get("交易時段") or "").strip()
            if sess not in ("一般", "盤後"):
                continue
            close = num(r.get("收盤價") or r.get("最後成交價"))
            if close is None:
                continue
            key = (d, sess)
            if key not in best or exp < best[key]["exp"]:
                best[key] = {
                    "exp": exp,
                    "close": close,
                    "settle": num(r.get("結算價")),
                    "vol": num(r.get("成交量") or r.get("合計成交量")),
                    "chg": num(r.get("漲跌價")),
                }

    dates = sorted({d for d, _ in best})
    rows = []
    for i, d in enumerate(dates):
        day = best.get((d, "一般"))
        night = best.get((d, "盤後"))
        prev_settle = None
        if i > 0:
            prev_day = best.get((dates[i - 1], "一般"))
            if prev_day:
                prev_settle = prev_day["settle"]
        # night_ret from the 盤後 row's own 漲跌價 (see module docstring).
        night_ret = None
        if night and night.get("chg") is not None and (night["close"] - night["chg"]) != 0:
            night_ret = night["chg"] / (night["close"] - night["chg"]) * 100
        rows.append({
            "date": d,
            "night_close": night["close"] if night else None,
            "night_exp": night["exp"] if night else None,
            "night_chg": night["chg"] if night else None,
            "prev_settle": prev_settle,
            "night_ret": night_ret,
            "day_close": day["close"] if day else None,
            "day_settle": day["settle"] if day else None,
            "day_vol": day["vol"] if day else None,
        })

    df = pd.DataFrame(rows)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    df.to_csv(args.out, index=False)
    print("dates:", len(df), df["date"].min(), "->", df["date"].max())
    print("night rows:", df["night_close"].notna().sum(),
          "| night_ret rows:", df["night_ret"].notna().sum())
    print("missing night dates (first 10):",
          df[df["night_close"].isna()]["date"].head(10).tolist())
    for d in ["20261102", "20261103", "20261104"]:
        sub = df[df["date"] == d]
        if not sub.empty:
            print(sub.to_string(index=False))


if __name__ == "__main__":
    main()
