"""5 年：證交所 T86（2330 法人買賣超）、BFI82U（全市場三大法人金額）、FinMind 匯率、Yahoo 匯率/DXY/TSM。"""
import os, time, json, sys
import requests, pandas as pd, yfinance as yf

OUT = "bt-data/fxflow"
os.makedirs(OUT, exist_ok=True)
START = "2020-09-01"
TOKEN = os.getenv("FINMIND_TOKEN", "")
H = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 Chrome/126 Safari/537.36"}


def finmind(dataset, data_id="", start=START):
    p = {"dataset": dataset, "start_date": start}
    if data_id:
        p["data_id"] = data_id
    r = requests.get("https://api.finmindtrade.com/api/v4/data", params=p,
                     headers={"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}, timeout=60)
    r.raise_for_status()
    return pd.DataFrame(r.json().get("data", []))


px = finmind("TaiwanStockPrice", "2330"); px.to_csv(f"{OUT}/px_2330.csv", index=False)
finmind("TaiwanStockInstitutionalInvestorsBuySell", "2330").to_csv(f"{OUT}/fm_inst_2330.csv", index=False)
finmind("TaiwanStockTotalInstitutionalInvestors").to_csv(f"{OUT}/fm_inst_total.csv", index=False)
try:
    finmind("TaiwanExchangeRate", "USD").to_csv(f"{OUT}/fm_usd.csv", index=False)
except Exception as e:
    print("::warning::fm usd", e)
for sym, name in (("TWD=X", "yh_twd"), ("DX-Y.NYB", "yh_dxy"), ("TSM", "yh_tsm"), ("2330.TW", "yh_2330")):
    try:
        d = yf.download(sym, start=START, progress=False, auto_adjust=False)
        if hasattr(d.columns, "levels"):
            d.columns = d.columns.get_level_values(0)
        d.to_csv(f"{OUT}/{name}.csv")
    except Exception as e:
        print("::warning::", sym, e)
print("::notice::finmind/yahoo done", len(px))

days = sorted(px["date"].unique())
t86, bfi, fails = [], [], []
s = requests.Session(); s.headers.update(H)


def get(url):
    for k in range(4):
        try:
            r = s.get(url, timeout=30)
            if r.status_code == 200 and r.text.strip().startswith("{"):
                return r.json()
        except Exception:
            pass
        time.sleep(8 * (k + 1))
    return None


for i, d in enumerate(days):
    ymd = d.replace("-", "")
    j = get(f"https://www.twse.com.tw/rwd/zh/fund/T86?date={ymd}&selectType=24&response=json")
    if j and j.get("stat") == "OK":
        fields = j["fields"]
        for row in j["data"]:
            if row[0].strip() == "2330":
                t86.append({"date": d, **dict(zip(fields, row))})
    else:
        fails.append(("T86", d, (j or {}).get("stat")))
    time.sleep(1.8)
    j = get(f"https://www.twse.com.tw/rwd/zh/fund/BFI82U?type=day&dayDate={ymd}&response=json")
    if j and j.get("stat") == "OK":
        for row in j["data"]:
            bfi.append({"date": d, "item": row[0], "buy": row[1], "sell": row[2], "net": row[3]})
    else:
        fails.append(("BFI82U", d, (j or {}).get("stat")))
    time.sleep(1.8)
    if i % 100 == 0:
        print(i, d, len(t86), len(fails), flush=True)
        pd.DataFrame(t86).to_csv(f"{OUT}/twse_t86_2330.csv", index=False)
        pd.DataFrame(bfi).to_csv(f"{OUT}/twse_bfi82u.csv", index=False)

pd.DataFrame(t86).to_csv(f"{OUT}/twse_t86_2330.csv", index=False)
pd.DataFrame(bfi).to_csv(f"{OUT}/twse_bfi82u.csv", index=False)
json.dump(fails, open(f"{OUT}/fails.json", "w"), ensure_ascii=False)
print(f"::notice::TWSE days={len(days)} t86={len(t86)} bfi_rows={len(bfi)} fails={len(fails)}")
