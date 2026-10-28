import requests, json, time, os
os.makedirs("bt-data/fxflow", exist_ok=True)
H={"User-Agent":"Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 Chrome/126 Safari/537.36"}
out={}
for k in range(6):
    j=requests.get("https://www.twse.com.tw/rwd/zh/fund/T86?date=20261028&selectType=24&response=json",headers=H,timeout=30).json()
    if j.get("stat")=="OK":
        for row in j["data"]:
            if row[0].strip()=="2330": out["t86"]=dict(zip(j["fields"],row))
        break
    print("::notice::T86 not ready", j.get("stat")); time.sleep(60)
b=requests.get("https://www.twse.com.tw/rwd/zh/fund/BFI82U?type=day&dayDate=20261028&response=json",headers=H,timeout=30).json()
out["bfi"]=b.get("data") if b.get("stat")=="OK" else b.get("stat")
json.dump(out,open("bt-data/fxflow/today.json","w"),ensure_ascii=False)
t=out.get("t86",{}); print("::notice::2330", {k:v for k,v in t.items() if "外" in k})
print("::notice::BFI", out["bfi"])
