"""TX continuous contract + rollover module.

Rules (designed to avoid artificial price gaps):
1. Near-month = smallest 6-digit monthly expiry with a valid close on that
   day (weekly contracts, if present, are excluded by the 6-digit rule).
2. Held contract = near-month of the day. On a monthly expiry day the
   expiring contract still trades and is still the near-month, so it is
   held through expiry day. The roll happens the NEXT trading day.
3. Daily benchmark return / point P&L are ALWAYS computed within one
   contract: close_t vs the SAME contract's close on the previous trading
   day. On the first day holding a new contract, the base is the new
   contract's own prior-day close -- the calendar spread between the old
   and new contract is never differenced, so no rollover jump enters the
   equity curve.
4. Expiry-day settlement: TAIFEX files show an unreliable settlement field
   for the expiring contract around expiry (0 or blank in the file for the
   contract once it stops trading). The module therefore NEVER uses the
   settlement field for returns; it uses traded closes only. Settlement
   values are reported in the audit for reference.

Output: data/continuous.csv
  date, held_expiry, open, high, low, close, volume, benchmark_ret,
  benchmark_pts, roll_flag, prev_close_same_contract
"""
import calendar
from datetime import date

import pandas as pd

import os
W = os.path.dirname(os.path.abspath(__file__))

def third_wednesday(year, month):
    c = calendar.monthcalendar(year, month)
    wednesdays = [week[calendar.WEDNESDAY] for week in c if week[calendar.WEDNESDAY] != 0]
    return date(year, month, wednesdays[2])

def main():
    df = pd.read_csv(os.path.join(W, 'data', 'tx_daily.csv'), dtype={'expiry': str})
    df['date'] = pd.to_datetime(df['date'])
    df = df[(df['date'] >= '2023-12-01') & (df['date'] <= '2026-11-03')].copy()
    df['expiry'] = df['expiry'].str.strip()
    # audit: non-6-digit expiries (weeklies)
    non6 = sorted(df[~df['expiry'].str.match(r'^\d{6}$')]['expiry'].unique())
    print('non-6-digit expiry codes present:', non6)
    df = df[df['expiry'].str.match(r'^\d{6}$') & df['close'].notna()].copy()
    # near-month per day
    df = df.sort_values(['date', 'expiry'])
    near = df.groupby('date').first().reset_index()  # smallest expiry = near-month
    near = near.rename(columns={'expiry': 'held_expiry'})
    # same-contract prior close lookup
    close_map = {(r['date'], r['expiry']): r['close']
                 for _, r in df.iterrows()}
    dates = sorted(near['date'].unique())
    date_index = {d: i for i, d in enumerate(dates)}
    rows = []
    prev_held = None
    for _, r in near.iterrows():
        d = r['date']
        held = r['held_expiry']
        roll = bool(prev_held is not None and held != prev_held)
        # prior trading day
        i = date_index[d]
        ret = pts = None
        prev_close = None
        if i > 0:
            prev_date = dates[i - 1]
            prev_close = close_map.get((prev_date, held))
            if prev_close is not None and prev_close != 0:
                ret = r['close'] / prev_close - 1
                pts = r['close'] - prev_close
        rows.append({
            'date': d, 'held_expiry': held,
            'open': r['open'], 'high': r['high'], 'low': r['low'],
            'close': r['close'], 'volume': r['volume'],
            'benchmark_ret': ret, 'benchmark_pts': pts,
            'roll_flag': roll, 'prev_close_same_contract': prev_close,
        })
        prev_held = held
    cont = pd.DataFrame(rows)
    cont.to_csv(os.path.join(W, 'data', 'continuous.csv'), index=False)
    print(f'continuous days: {len(cont)}, rolls: {int(cont["roll_flag"].sum())}')
    print('roll dates:', [str(d.date()) for d in cont[cont["roll_flag"]]['date']])
    print('days missing same-contract prior close:', int(cont['benchmark_ret'].isna().sum()))
    # expiry-day settlement audit
    print('\nExpiry-day audit (expiring contract row on its 3rd-Wednesday expiry day):')
    # simpler: for each monthly expiry in range, find its expiry day row
    expiries = sorted(df['expiry'].unique())
    for exp in expiries:
        y, m = int(exp[:4]), int(exp[4:6])
        ed = pd.Timestamp(third_wednesday(y, m))
        row = df[(df['date'] == ed) & (df['expiry'] == exp)]
        if len(row):
            r = row.iloc[0]
            print(f'  expiry {exp} day {ed.date()}: close={r["close"]}, settlement={r["settlement"]}, volume={r["volume"]}')
    print('\nfirst/last continuous rows:')
    print(cont.head(3).to_string())
    print(cont.tail(3).to_string())

if __name__ == '__main__':
    main()
