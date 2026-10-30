import os, time, requests, pandas as pd, yfinance as yf
OUT="bt-data/us_tw10"; os.makedirs(OUT, exist_ok=True)
H={"User-Agent":"Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 Chrome/126 Safari/537.36"}
for sym in ("^SOX","^GSPC","TSM"):
    d=yf.download(sym,start="2016-06-01",progress=False,auto_adjust=False)
    if hasattr(d.columns,"levels"): d.columns=d.columns.get_level_values(0)
    d.to_csv(f"{OUT}/{sym.replace('^','')}.csv"); print(sym,len(d))
rows=[]
for m in pd.period_range("2016-07","2021-09",freq="M"):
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
pd.DataFrame(rows).to_csv(f"{OUT}/twse_taiex_2016.csv",index=False)
TOKEN=os.getenv("FINMIND_TOKEN","")
parts=[]
for y in range(2016,2027):
    r=requests.get("https://api.finmindtrade.com/api/v4/data",params={"dataset":"TaiwanStockPrice","data_id":"2330","start_date":f"{y}-01-01","end_date":f"{y}-12-31"},headers={"Authorization":f"Bearer {TOKEN}"} if TOKEN else {},timeout=60)
    parts.append(pd.DataFrame(r.json().get("data",[])))
pd.concat(parts).to_csv(f"{OUT}/px_2330_2016.csv",index=False)
print(f"::notice::taiex2016 rows={len(rows)} 2330 rows={sum(len(p) for p in parts)}")
