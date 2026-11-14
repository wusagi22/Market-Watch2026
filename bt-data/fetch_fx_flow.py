import os, requests, pandas as pd, yfinance as yf
OUT="bt-data/boll10"; os.makedirs(OUT, exist_ok=True)
TOKEN=os.getenv("FINMIND_TOKEN","")
parts=[]
for y in range(2015,2027):
    r=requests.get("https://api.finmindtrade.com/api/v4/data",params={"dataset":"TaiwanStockPrice","data_id":"2330","start_date":f"{y}-01-01","end_date":f"{y}-12-31"},headers={"Authorization":f"Bearer {TOKEN}"} if TOKEN else {},timeout=60)
    parts.append(pd.DataFrame(r.json().get("data",[])))
px=pd.concat(parts); px.to_csv(f"{OUT}/px_2330.csv",index=False)
t=yf.Ticker("2330.TW"); t.dividends.to_csv(f"{OUT}/div_2330.csv")
print(f"::notice::rows={len(px)} first={px.date.min()} last={px.date.max()} divs={len(t.dividends)}")
