import requests, json, os
H={"User-Agent":"Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 Chrome/126 Safari/537.36"}
out={}
for k,u in {"cnyes_news":"https://news.cnyes.com/robots.txt","cnyes_api":"https://api.cnyes.com/robots.txt","yahoo":"https://tw.stock.yahoo.com/robots.txt","twse_openapi":"https://openapi.twse.com.tw/robots.txt"}.items():
    try: r=requests.get(u,headers=H,timeout=20); out[k]={"status":r.status_code,"text":r.text[:3000]}
    except Exception as e: out[k]={"err":str(e)}
r=requests.get("https://openapi.twse.com.tw/v1/opendata/t187ap04_L",headers=H,timeout=30); j=r.json()
out["twse_sample"]=j[:3]; out["twse_n"]=len(j)
os.makedirs("bt-data/news",exist_ok=True); json.dump(out,open("bt-data/news/probe2.json","w"),ensure_ascii=False,indent=1)
