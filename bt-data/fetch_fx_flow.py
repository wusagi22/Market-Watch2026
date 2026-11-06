import requests, re, json, os, urllib.parse as up
H={"User-Agent":"Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36","Accept-Language":"zh-TW,zh;q=0.9"}
q=up.quote("台積電")
U={
 "yahoo_rss_stock":"https://tw.stock.yahoo.com/rss?s=2330.TW",
 "yahoo_rss_market":"https://tw.stock.yahoo.com/rss?category=tw-market",
 "yahoo_news_page":"https://tw.stock.yahoo.com/quote/2330.TW/news",
 "udn_money_rss":"https://money.udn.com/rssfeed/news/1001/5590?ch=money",
 "udn_money_search":f"https://money.udn.com/search/result/1001/{q}",
 "ctee_rss":"https://www.ctee.com.tw/rss_web/livenews/stock",
 "ctee_feed":"https://www.ctee.com.tw/feed",
 "ctee_home":"https://www.ctee.com.tw/",
 "ustv_home":"https://news.ustv.com.tw/",
 "twse_material":"https://openapi.twse.com.tw/v1/opendata/t187ap04_L",
 "ptt_stock":"https://www.ptt.cc/bbs/Stock/index.html",
 "ptt_search":f"https://www.ptt.cc/bbs/Stock/search?q={q}",
 "dcard_api":"https://www.dcard.tw/service/api/v2/forums/stock/posts?limit=10",
 "dcard_page":"https://www.dcard.tw/f/stock",
 "cmoney_forum":"https://www.cmoney.tw/forum/stock/2330",
 "mobile01":"https://www.mobile01.com/topiclist.php?f=291",
 "wearn":"https://www.wearn.com/bbs/t1004.html",
}
R={"ptt":"https://www.ptt.cc/robots.txt","dcard":"https://www.dcard.tw/robots.txt","cmoney":"https://www.cmoney.tw/robots.txt",
   "mobile01":"https://www.mobile01.com/robots.txt","wearn":"https://www.wearn.com/robots.txt","yahoo":"https://tw.stock.yahoo.com/robots.txt",
   "udn":"https://money.udn.com/robots.txt","ctee":"https://www.ctee.com.tw/robots.txt"}
out={}
for k,u in U.items():
    try:
        r=requests.get(u,headers=H,timeout=20)
        t=r.text
        cf=any(x in t for x in ("cf-chl","Just a moment","challenge-platform","Attention Required","cf_chl")) or r.headers.get("cf-mitigated")
        titles=re.findall(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>",t)[:4]
        out[k]={"status":r.status_code,"ctype":r.headers.get("content-type","")[:40],"len":len(t),"cf":bool(cf),"server":r.headers.get("server",""),"titles":titles}
    except Exception as e:
        out[k]={"err":str(e)[:120]}
rob={}
for k,u in R.items():
    try:
        r=requests.get(u,headers=H,timeout=20); rob[k]={"status":r.status_code,"text":r.text[:600]}
    except Exception as e: rob[k]={"err":str(e)[:100]}
os.makedirs("bt-data/news",exist_ok=True)
json.dump({"probe":out,"robots":rob},open("bt-data/news/probe.json","w"),ensure_ascii=False,indent=1)
for k,v in out.items(): print(f"::notice::{k} {json.dumps(v,ensure_ascii=False)[:300]}")
