import os, time, requests, pandas as pd, yfinance as yf
OUT="bt-data/us_tw"; os.makedirs(OUT, exist_ok=True)
H={"User-Agent":"Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 Chrome/126 Safari/537.36"}
for sym in ("^DJI","^GSPC","VOO","^IXIC","^SOX","TSM","TWD=X","DX-Y.NYB","^TWII","ES=F"):
    d=yf.download(sym,start="2021-08-01",progress=False,auto_adjust=False)
    if hasattr(d.columns,"levels"): d.columns=d.columns.get_level_values(0)
    d.to_csv(f"{OUT}/{sym.replace('^','').replace('=','_')}.csv"); print(sym,len(d))
# 證交所：加權指數每日開高低收（MI_5MINS_HIST，每月一次）
rows=[]
for m in pd.period_range("2021-09","2026-10",freq="M"):
    ymd=f"{m.year}{m.month:02d}01"
    for k in range(4):
        try:
            j=requests.get(f"https://www.twse.com.tw/rwd/zh/TAIEX/MI_5MINS_HIST?date={ymd}&response=json",headers=H,timeout=30).json()
            if j.get("stat")=="OK":
                for r in j["data"]: rows.append({"roc_date":r[0],"open":r[1],"high":r[2],"low":r[3],"close":r[4]})
                break
        except Exception: pass
        time.sleep(6)
    time.sleep(2.5)
pd.DataFrame(rows).to_csv(f"{OUT}/twse_taiex.csv",index=False)
# 成交金額（FMTQIK）
rows=[]
for m in pd.period_range("2021-09","2026-10",freq="M"):
    ymd=f"{m.year}{m.month:02d}01"
    try:
        j=requests.get(f"https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK?date={ymd}&response=json",headers=H,timeout=30).json()
        if j.get("stat")=="OK":
            for r in j["data"]: rows.append({"roc_date":r[0],"shares":r[1],"value":r[2],"trades":r[3],"taiex":r[4],"chg":r[5]})
    except Exception as e: print("fmtqik",ymd,e)
    time.sleep(2.5)
pd.DataFrame(rows).to_csv(f"{OUT}/twse_fmtqik.csv",index=False)
TOKEN=os.getenv("FINMIND_TOKEN","")
r=requests.get("https://api.finmindtrade.com/api/v4/data",params={"dataset":"TaiwanExchangeRate","data_id":"USD","start_date":"2021-08-01"},headers={"Authorization":f"Bearer {TOKEN}"} if TOKEN else {},timeout=60)
pd.DataFrame(r.json().get("data",[])).to_csv(f"{OUT}/fm_usd.csv",index=False)
print(f"::notice::done taiex rows={len(pd.read_csv(f'{OUT}/twse_taiex.csv'))}")
