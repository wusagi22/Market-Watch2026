import os, json, requests, pandas as pd, yfinance as yf
OUT="bt-data/night"; os.makedirs(OUT, exist_ok=True)
TOKEN=os.getenv("FINMIND_TOKEN","")
def fm(dataset, data_id, start, end=None):
    p={"dataset":dataset,"data_id":data_id,"start_date":start}
    if end: p["end_date"]=end
    r=requests.get("https://api.finmindtrade.com/api/v4/data",params=p,headers={"Authorization":f"Bearer {TOKEN}"} if TOKEN else {},timeout=120); r.raise_for_status()
    return pd.DataFrame(r.json().get("data",[]))
parts=[]
for y in range(2021,2027):
    d=fm("TaiwanFuturesDaily","TX",f"{y}-01-01",f"{y}-12-31"); print(y,len(d)); parts.append(d)
tx=pd.concat(parts); tx.to_csv(f"{OUT}/tx_daily.csv",index=False)
print("::notice::TX cols",list(tx.columns), "sessions", tx.get("trading_session",pd.Series()).unique().tolist() if "trading_session" in tx else None)
last=tx[tx["date"]>="2026-10-20"]
print("::notice::recent", last[["date","contract_date","trading_session","open","close","volume"]].head(30).to_dict("records") if "trading_session" in last else last.head(5).to_dict("records"))
h=yf.Ticker("TSM").history(period="60d",interval="15m",prepost=True,auto_adjust=False)
h.index=h.index.tz_convert("America/New_York"); h[["Open","High","Low","Close","Volume"]].to_csv(f"{OUT}/tsm_15m_prepost.csv")
d=h[h.index.date==pd.Timestamp("2026-10-29").date()]
print("::notice::TSM 10/29 rows",len(d), "last", str(d.index[-1]) if len(d) else None, "close1600", float(d.between_time("15:45","15:45")["Close"].iloc[0]) if len(d) else None, "last_px", float(d["Close"].iloc[-1]) if len(d) else None)
for s in ("INTC","^SOX"):
    try:
        x=yf.Ticker(s).history(period="5d",interval="15m",prepost=True); x.index=x.index.tz_convert("America/New_York"); print("::notice::",s,str(x.index[-1]),float(x["Close"].iloc[-1]))
    except Exception as e: print("::warning::",s,e)
