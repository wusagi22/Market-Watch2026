#!/usr/bin/env python3
"""
tw_news.py — 台股每日市場討論（給「今天市場在擔心什麼」頁的台灣市場分頁）

來源（皆已實測可從 GitHub Actions 存取）：
  - 鉅亨網 API：台股新聞、總經
    （頭條／國際股兩個分類已移除：內容以美股新聞為主，美股新聞已在「美國市場」分頁，
     留在台股分頁會讓美台新聞混在一起）
  - Yahoo 奇摩股市 RSS：台股盤勢
  （財經M平方有 Cloudflare 驗證頁，自動化程式無法存取，不納入）

情緒：有 LLM（OpenRouter 等，見 fingpt_bridge）時一次批次評分；
      沒有或失敗時用中文財經關鍵字詞典評分。
"""
from __future__ import annotations

import json
import math
import re
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

import requests

TZ_TW = timezone(timedelta(hours=8))
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 Chrome/126 Safari/537.36"}
WINDOW_HOURS = 30

CNYES_CATS = {"tw_stock": "鉅亨網・台股", "tw_macro": "鉅亨網・總經"}
YAHOO_RSS = "https://tw.stock.yahoo.com/rss?category=tw-market"
# 只列標題與連結、不送進 LLM 的來源：
#   經濟日報（udn）使用條款明文禁止用於 LLM／AI；工商時報的 robots.txt 封鎖 AI 爬蟲（ClaudeBot、GPTBot 等）。
#   這些標題只用詞典評分，也不放進 AI 解讀。鉅亨網與證交所 OpenAPI 沒有這類限制。
#   Yahoo 奇摩股市的 robots.txt 也封鎖 AI 爬蟲，但使用者指定照舊送 LLM（2026-11-06）。
EXTRA_RSS = {
    "經濟日報・證券": "https://money.udn.com/rssfeed/news/1001/5590?ch=money",
    "工商時報・證券": "https://www.ctee.com.tw/rss_web/livenews/stock",
}
NO_LLM_SOURCES = ("經濟日報", "工商時報")
TWSE_MATERIAL = "https://openapi.twse.com.tw/v1/opendata/t187ap04_L"   # 上市公司每日重大訊息（證交所 OpenAPI）
# PTT、Dcard、Mobile01 由 Cloudflare 擋自動存取，不繞過；非凡沒有 RSS；股市爆料同學會為 App 為主、網頁是動態載入，暫不納入。

# AI 供應鏈：龍頭與瓶頸環節（可依需要增減）。鴻海等系統組裝不列入（使用者指定：不看鴻海）。
# 第四欄 True ＝ 產業供應鏈上定義為瓶頸的公司（結構性分類，不是當天新聞判斷）。
AI_CHAIN = {
    "2330": ("台積電", ["台積電", "台積"], "晶圓代工・CoWoS", True),
    "3711": ("日月光投控", ["日月光"], "封測", False),
    "2449": ("京元電子", ["京元電"], "AI 晶片測試", True),
    "3131": ("弘塑", ["弘塑"], "CoWoS 設備", True),
    "3583": ("辛耘", ["辛耘"], "CoWoS 設備", True),
    "6187": ("萬潤", ["萬潤"], "CoWoS 設備", True),
    "6640": ("均華", ["均華"], "CoWoS 設備", True),
    "6223": ("旺矽", ["旺矽"], "探針卡", True),
    "6515": ("穎崴", ["穎崴"], "測試座", True),
    "3661": ("世芯-KY", ["世芯"], "ASIC", False),
    "3443": ("創意", ["創意電子", "創意("], "ASIC", False),
    "2454": ("聯發科", ["聯發科"], "ASIC・IC 設計", False),
    "5274": ("信驊", ["信驊"], "BMC 龍頭", False),
    "3037": ("欣興", ["欣興"], "ABF 載板", True),
    "8046": ("南電", ["南電"], "ABF 載板", True),
    "3189": ("景碩", ["景碩"], "ABF 載板", True),
    "2383": ("台光電", ["台光電"], "高階 CCL", True),
    "6274": ("台燿", ["台燿"], "高階 CCL", True),
    "2368": ("金像電", ["金像電"], "伺服器 PCB", False),
    "3017": ("奇鋐", ["奇鋐"], "散熱", True),
    "3324": ("雙鴻", ["雙鴻"], "散熱", True),
    "2308": ("台達電", ["台達電"], "電源", True),
    "2301": ("光寶科", ["光寶"], "電源", False),
    "3533": ("嘉澤", ["嘉澤"], "連接器", False),
    "3665": ("貿聯-KY", ["貿聯"], "高速線材", False),
    "3450": ("聯鈞", ["聯鈞"], "光通訊・CPO", True),
    "3363": ("上詮", ["上詮"], "光通訊・CPO", True),
    "4979": ("華星光", ["華星光"], "光通訊・CPO", True),
    "2345": ("智邦", ["智邦"], "交換器", False),
    "2059": ("川湖", ["川湖"], "滑軌", False),
}
EXCLUDE_CODES = {"2317"}   # 鴻海：不列入熱門個股與 AI 解讀
# 例行公告（財報、自結營收、董事會／股東會、取得或處分設備、背書保證、資金貸與…）：只列出、不評情緒、不進 AI 解讀
ROUTINE_FILING = re.compile(r"財務報告|財報|自結|營收|董事會|股東會|股東常會|取得.{0,12}設備|處分.{0,12}設備|取得.{0,10}使用權|背書|資金貸與|"
                            r"除權|除息|配息|股利|發言人|代理|異動|更正|補充|說明會|法說|澄清|媒體報導")

# Yahoo 的分類偶爾混入社會／娛樂新聞，標題至少要有一個財經詞才收
FINANCE_HINT = re.compile(
    r"台股|股|指數|大盤|加權|櫃買|漲|跌|營收|財報|法人|外資|投信|自營|殖利率|央行|利率|匯率|新台幣|ETF|"
    r"半導體|晶片|台積電|電子|金融|期貨|選擇權|上市|上櫃|EPS|獲利|配息|除息|AI|伺服器|記憶體|美債|聯準會|Fed"
)

TOPICS = {
    "🤖 半導體 / AI": ["半導體", "晶片", "晶圓", "AI", "伺服器", "記憶體", "DRAM", "台積電", "輝達", "Nvidia", "先進封裝",
                     "CoWoS", "IC設計", "算力", "GPU", "ASIC", "矽光子"],
    "💰 法人 / 資金": ["外資", "投信", "自營", "法人", "買超", "賣超", "融資", "融券", "資金", "ETF", "籌碼", "主力"],
    "📊 大盤 / 指數": ["台股", "大盤", "加權", "指數", "櫃買", "創高", "新高", "萬點", "點", "收盤"],
    "🏦 營收 / 財報": ["營收", "財報", "EPS", "獲利", "毛利", "法說", "配息", "除息", "股利", "財測", "年增", "月增"],
    "📈 利率 / 匯率": ["央行", "利率", "升息", "降息", "聯準會", "Fed", "美債", "殖利率", "匯率", "新台幣", "通膨", "CPI"],
    "⚡ 能源 / 原物料": ["油價", "原油", "天然氣", "電價", "綠能", "風電", "黃金", "銅", "鋼"],
    "🌍 地緣 / 政策": ["關稅", "川普", "兩岸", "中國", "美中", "制裁", "出口管制", "戰爭", "選舉", "立法院", "政策"],
    "🚢 航運 / 傳產": ["航運", "貨櫃", "長榮", "陽明", "萬海", "運價", "塑化", "紡織", "汽車"],
    "🏠 房地產 / 金融": ["房市", "房貸", "營建", "建商", "金控", "銀行", "壽險", "保險"],
}

# 常見個股：名稱 → 代號（標題多寫名稱）
STOCK_NAMES = {
    "台積電": "2330", "鴻海": "2317", "聯發科": "2454", "廣達": "2382", "緯創": "3231", "台達電": "2308",
    "日月光": "3711", "聯電": "2303", "國巨": "2327", "長榮": "2603", "陽明": "2609", "萬海": "2615",
    "富邦金": "2881", "國泰金": "2882", "中信金": "2891", "華碩": "2357", "技嘉": "2376", "緯穎": "6669",
    "世芯": "3661", "創意": "3443", "南亞科": "2408", "華邦電": "2344", "力積電": "6770", "大立光": "3008",
    "欣興": "3037", "景碩": "3189", "中華電": "2412", "台塑": "1301", "中鋼": "2002", "英業達": "2356",
    "仁寶": "2324", "光寶科": "2301", "瑞昱": "2379", "智邦": "2345", "奇鋐": "3017", "台光電": "2383",
    "金像電": "2368", "川湖": "2059", "嘉澤": "3533", "信驊": "5274", "京元電": "2449", "群創": "3481", "友達": "2409",
}
CODE_IN_TITLE = re.compile(r"[（(](\d{4,6})[)）]")

POS = {"大漲": 2, "飆": 2, "漲停": 2, "創新高": 2, "創高": 1.5, "新高": 1.5, "噴": 1.5, "亮燈": 1.5, "強勢": 1.5,
       "上漲": 1, "漲": 1, "勁揚": 1.5, "走高": 1, "反彈": 1, "回升": 1, "利多": 1.5, "看好": 1, "成長": 1,
       "年增": 1, "優於預期": 1.5, "超預期": 1.5, "買超": 1, "加碼": 1, "上修": 1.5, "樂觀": 1, "旺": 1, "站回": 1, "收復": 1}
NEG = {"大跌": 2, "重挫": 2, "崩": 2, "跌停": 2, "暴跌": 2, "殺": 1.5, "破底": 1.5, "新低": 1.5, "走弱": 1.5,
       "下跌": 1, "跌": 1, "走低": 1, "回檔": 1, "利空": 1.5, "看壞": 1, "衰退": 1.5, "年減": 1, "不如預期": 1.5,
       "低於預期": 1.5, "賣超": 1, "減碼": 1, "下修": 1.5, "悲觀": 1, "警訊": 1.5, "賣壓": 1.5, "疑慮": 1, "風險": 0.5,
       "震盪": 0.5, "失守": 1.5, "跌破": 1.5, "假象": 1}


# ---------------------------------------------------------------- 抓取
def _norm(t: str) -> str:
    return re.sub(r"[\s\W_]+", "", t).lower()[:40]


def fetch_cnyes(cat: str, limit: int = 30) -> list[dict]:
    r = requests.get(f"https://api.cnyes.com/media/api/v1/newslist/category/{cat}", params={"limit": limit},
                     headers=UA, timeout=20)
    r.raise_for_status()
    out = []
    for it in r.json().get("items", {}).get("data", []):
        title = (it.get("title") or "").strip()
        if not title:
            continue
        ts = it.get("publishAt")
        stocks = []
        for s in it.get("stock") or []:
            code = s.get("code") if isinstance(s, dict) else s
            if code and re.fullmatch(r"\d{4,6}", str(code)):
                stocks.append(str(code))
        out.append({"title": title, "summary": re.sub(r"<[^>]+>", "", it.get("summary") or "")[:160],
                    "url": f"https://news.cnyes.com/news/id/{it.get('newsId')}", "source": CNYES_CATS[cat],
                    "published": datetime.fromtimestamp(ts, TZ_TW) if ts else None, "stocks": stocks})
    return out


def fetch_yahoo() -> list[dict]:
    import feedparser
    r = requests.get(YAHOO_RSS, headers=UA, timeout=20)
    r.raise_for_status()
    out = []
    for e in feedparser.parse(r.content).entries:
        title = (e.get("title") or "").strip()
        if not title or not FINANCE_HINT.search(title):
            continue
        pub = None
        if e.get("published_parsed"):
            pub = datetime.fromtimestamp(time.mktime(e.published_parsed), timezone.utc).astimezone(TZ_TW)
        out.append({"title": title, "summary": re.sub(r"<[^>]+>", "", e.get("summary", ""))[:160],
                    "url": e.get("link", ""), "source": "Yahoo奇摩股市", "published": pub, "stocks": []})
    return out


def fetch_rss(name: str, url: str) -> list[dict]:
    import feedparser
    r = requests.get(url, headers=UA, timeout=20)
    r.raise_for_status()
    out = []
    for e in feedparser.parse(r.content).entries:
        title = (e.get("title") or "").strip()
        if not title:
            continue
        pub = None
        if e.get("published_parsed"):
            pub = datetime.fromtimestamp(time.mktime(e.published_parsed), timezone.utc).astimezone(TZ_TW)
        out.append({"title": title, "summary": "", "url": e.get("link", ""), "source": name, "published": pub, "stocks": []})
    return out


def fetch_extra() -> list[dict]:
    out = []
    for name, url in EXTRA_RSS.items():
        out += fetch_rss(name, url)
    return out


def fetch_twse_material() -> list[dict]:
    """證交所上市公司重大訊息（官方），只留 AI 供應鏈公司。"""
    r = requests.get(TWSE_MATERIAL, headers=UA, timeout=30)
    r.raise_for_status()
    out = []
    for x in r.json():
        code = str(x.get("公司代號", "")).strip()
        if code not in AI_CHAIN:
            continue
        subj = re.sub(r"\s+", " ", str(x.get("主旨 ") or x.get("主旨") or "")).strip()
        d, t = str(x.get("發言日期", "")), str(x.get("發言時間", "")).zfill(6)
        pub = None
        if len(d) == 7:
            try:
                pub = datetime(int(d[:3]) + 1911, int(d[3:5]), int(d[5:7]), int(t[:2]), int(t[2:4]), tzinfo=TZ_TW)
            except ValueError:
                pub = None
        out.append({"title": f"{AI_CHAIN[code][0]}（{code}）重大訊息：{subj}", "summary": "",
                    "url": "https://mops.twse.com.tw/mops/#/web/t05sr01_1", "source": "證交所重大訊息",
                    "published": pub, "stocks": [code], "routine": bool(ROUTINE_FILING.search(subj))})
    return out


def fetch_all(now: datetime | None = None, cnyes=fetch_cnyes, yahoo=fetch_yahoo, extra=fetch_extra,
              twse=fetch_twse_material) -> tuple[list[dict], list[str]]:
    now = now or datetime.now(TZ_TW)
    items, errors, seen = [], [], set()
    jobs = ([(name, (lambda c=c: cnyes(c))) for c, name in CNYES_CATS.items()] + [("Yahoo奇摩股市", yahoo)]
            + [("經濟日報／工商時報", extra), ("證交所重大訊息", twse)])
    for name, fn in jobs:
        try:
            for it in fn():
                key = _norm(it["title"])
                if key in seen:
                    continue
                if it["published"] and now - it["published"] > timedelta(hours=WINDOW_HOURS):
                    continue
                seen.add(key)
                it["llm_ok"] = not it["source"].startswith(NO_LLM_SOURCES)
                items.append(it)
        except Exception as e:  # noqa: BLE001 — 單一來源失敗不影響其他
            errors.append(f"{name}: {type(e).__name__}: {e}")
    return items, errors


# ---------------------------------------------------------------- 情緒
def lexicon_score(text: str) -> float:
    pos = sum(w for k, w in POS.items() if k in text)
    neg = sum(w for k, w in NEG.items() if k in text)
    # 「漲」「跌」是子字串，若已命中更強的詞就別重複計
    if any(k in text for k in ("大漲", "漲停", "上漲")):
        pos -= POS["漲"] if "漲" in text else 0
    if any(k in text for k in ("大跌", "跌停", "下跌", "跌破")):
        neg -= NEG["跌"] if "跌" in text else 0
    raw = pos - neg
    return round(math.tanh(raw / 2.5), 3)


LLM_BATCH = 25   # 一次太多則，模型常回傳長度不符的陣列（實測 114 則一次送會失敗）


def llm_scores(titles: list[str]) -> list[float] | None:
    """請 LLM 評一批標題；任何失敗都回 None，由詞典接手。"""
    try:
        from fingpt_bridge import _openai_chat, fingpt_mode
    except Exception:  # noqa: BLE001
        return None
    try:
        mode = fingpt_mode()
    except Exception:  # noqa: BLE001 — 模式判斷失敗也改用詞典
        return None
    if mode not in ("openai", "openrouter"):
        return None
    numbered = "\n".join(f"{i + 1}. {t}" for i, t in enumerate(titles))
    try:
        content = _openai_chat([
        {"role": "system", "content": (
            "你是台股財經新聞情緒分析師。對每則標題，判斷它對台灣股市或相關個股的影響，"
            "給一個 -1 到 1 的分數（-1 很負面、0 中性、1 很正面）。"
            "只輸出 JSON 陣列，長度必須等於標題數，例如 [0.4,-0.2,0]。")},
        {"role": "user", "content": numbered},
    ], max_tokens=12 * len(titles) + 20)
    except Exception as e:  # noqa: BLE001 — API 超時／限流／5xx 都改用詞典，不拖垮整段台股新聞
        print(f"⚠️ LLM 評分失敗，改用詞典：{type(e).__name__}: {e}")
        return None
    if not content:
        return None
    m = re.search(r"\[[\s\S]*\]", content)
    try:
        arr = json.loads(m.group(0)) if m else None
    except json.JSONDecodeError:
        return None
    if not isinstance(arr, list) or len(arr) != len(titles):
        print(f"⚠️ LLM 回傳 {len(arr) if isinstance(arr, list) else '非陣列'}，預期 {len(titles)}，此批改用詞典")
        return None
    try:
        return [max(-1.0, min(1.0, float(x))) for x in arr]
    except (TypeError, ValueError):
        return None


def score(items: list[dict], llm=llm_scores) -> str:
    """分批請 LLM 評分，每批失敗各自退回詞典。回傳多數標題使用的引擎。"""
    for it in items:
        if it.get("routine"):              # 例行公告不評多空
            it["score"], it["engine"] = 0.0, "filing"
        elif not it.get("llm_ok", True):     # 來源不允許 AI 使用 → 只用詞典
            it["score"], it["engine"] = lexicon_score(it["title"] + " " + it["summary"]), "lexicon"
    ok = [it for it in items if it.get("llm_ok", True) and not it.get("routine")]
    for start in range(0, len(ok), LLM_BATCH):
        chunk = ok[start:start + LLM_BATCH]
        try:
            scores = llm([it["title"] for it in chunk])
        except Exception:  # noqa: BLE001 — 評分函式拋錯也改用詞典，不拖垮整段
            scores = None
        for i, it in enumerate(chunk):
            if scores:
                it["score"], it["engine"] = round(scores[i], 3), "llm"
            else:
                it["score"], it["engine"] = lexicon_score(it["title"] + " " + it["summary"]), "lexicon"
    n_llm = sum(1 for it in items if it.get("engine") == "llm")
    return "llm" if items and n_llm >= len(items) / 2 else "lexicon"


# ---------------------------------------------------------------- 分類
def classify(items: list[dict]) -> list[dict]:
    rows = []
    for name, kws in TOPICS.items():
        hit = [it for it in items if any(k.lower() in it["title"].lower() for k in kws)]
        for it in hit:
            it.setdefault("topics", []).append(name)
        if hit:
            avg = sum(it["score"] for it in hit) / len(hit)
            rows.append({"name": name, "count": len(hit), "avgScore": round(avg, 3),
                         "sentiment": "😊 偏多" if avg > 0.05 else "😟 偏空" if avg < -0.05 else "😐 中性"})
    for it in items:
        it.setdefault("topics", [])
    return sorted(rows, key=lambda r: -r["count"])


def stock_names() -> dict[str, str]:
    """FinMind 台股清單（免費、一次請求）→ {代號: 名稱}，補齊鉅亨網只給代號的個股。"""
    try:
        r = requests.get("https://api.finmindtrade.com/api/v4/data", params={"dataset": "TaiwanStockInfo"}, timeout=30)
        r.raise_for_status()
        return {str(x["stock_id"]): x["stock_name"] for x in r.json().get("data", []) if x.get("stock_name")}
    except Exception:  # noqa: BLE001
        return {}


def hot_stocks(items: list[dict], names=stock_names) -> list[dict]:
    code_name = {v: k for k, v in STOCK_NAMES.items()}
    c: Counter = Counter()
    for it in items:
        found = set(it.get("stocks") or [])
        found |= {STOCK_NAMES[n] for n in STOCK_NAMES if n in it["title"]}
        found |= set(CODE_IN_TITLE.findall(it["title"]))
        c.update(found)
    for code in EXCLUDE_CODES:
        c.pop(code, None)
    top = c.most_common(12)
    if any(code not in code_name for code, _ in top):
        code_name = {**names(), **code_name}
    return [{"code": code, "name": code_name.get(code, ""), "count": n} for code, n in top]


def chain_hits(it: dict) -> set[str]:
    found = {c for c in (it.get("stocks") or []) if c in AI_CHAIN}
    for code, (_, aliases, _, _) in AI_CHAIN.items():
        if any(a in it["title"] for a in aliases):
            found.add(code)
    return found


def ai_chain(items: list[dict]) -> list[dict]:
    """AI 供應鏈龍頭／瓶頸公司今天的新聞熱度（則數、平均情緒、前三則標題）。"""
    rows = {}
    for it in items:
        for code in chain_hits(it):
            rows.setdefault(code, []).append(it)
    out = []
    for code, all_its in rows.items():
        name, _, role, bottleneck = AI_CHAIN[code]
        its = [x for x in all_its if not x.get("routine")]
        filings = [x for x in all_its if x.get("routine")]
        avg = sum(x["score"] for x in its) / len(its) if its else 0.0
        top = (sorted(its, key=lambda x: abs(x["score"]), reverse=True) + filings)[:3]
        out.append({"code": code, "name": name, "role": role, "bottleneck": bottleneck, "count": len(its), "filings": len(filings),
                    "avgScore": round(avg, 3),
                    "sentiment": "偏多" if avg > 0.05 else "偏空" if avg < -0.05 else "中性",
                    "headlines": [{"title": x["title"], "url": x["url"], "source": x["source"], "score": x["score"],
                                   "published": x["published"].strftime("%m-%d %H:%M") if x.get("published") else ""} for x in top]})
    return sorted(out, key=lambda r: (-r["count"], -r["filings"], -abs(r["avgScore"])))


def brief(items: list[dict], topics: list[dict], stocks: list[dict], chain: list[dict] | None = None) -> str | None:
    try:
        from fingpt_bridge import _openai_chat, fingpt_mode
    except Exception:  # noqa: BLE001
        return None
    ok = [it for it in items if it.get("llm_ok", True) and not it.get("routine")]   # 只用允許 AI 使用的來源，排除例行公告
    if fingpt_mode() not in ("openai", "openrouter") or not ok:
        return None
    chain_items = [it for it in ok if chain_hits(it)]
    other = [it for it in ok if not chain_hits(it) and not any(n in it["title"] for n in ("鴻海",))]
    top = (sorted(chain_items, key=lambda x: abs(x["score"]), reverse=True)[:18]
           + sorted(other, key=lambda x: abs(x["score"]), reverse=True)[:8])
    chain_line = "；".join(f"{r['name']}（{r['role']}{'；產業定義的供應鏈瓶頸' if r['bottleneck'] else ''}）{r['count']} 則 {r['sentiment']}"
                          for r in (chain or []) if r["count"])[:700] or "今天沒有 AI 供應鏈公司的新聞"
    prompt = (
        "根據以下今日台股新聞標題，用繁體中文寫給台股投資人的簡報，重點放在 AI 供應鏈的龍頭與瓶頸環節：\n"
        "## 今日台股主軸（大盤與資金面，2 點內）\n"
        "## AI 供應鏈：龍頭與瓶頸（只談標題裡有新聞的公司；先談被產業定義為供應鏈瓶頸的公司，再談其他龍頭。"
        "括號內的環節與「產業定義的供應鏈瓶頸」是結構性分類，可以當背景寫，但不是今天的新聞內容）\n"
        "## 風險\n## 觀察重點（一句，不要喊單）\n\n"
        "AI 供應鏈新聞熱度：" + chain_line + "\n"
        "主題統計：" + "；".join(f"{t['name']} {t['count']} 則 {t['sentiment']}" for t in topics[:6]) + "\n\n"
        "標題：\n- " + "\n- ".join(f"{t['title']}（{t['score']:+.2f}）" for t in top)
    )
    return _openai_chat([
        {"role": "system", "content": ("你是台股 AI 供應鏈分析師，寫精簡、具體、不誇張的繁體中文簡報，不給買賣建議。"
                                       "不要討論鴻海與一般系統組裝廠；聚焦 AI 供應鏈龍頭與瓶頸環節的公司。"
                                       "「瓶頸」指產業供應鏈上公認的瓶頸環節（結構性），可以點名；"
                                       "但今天的事實（股價、營收、訂單、產能、擴產等）每一句都必須能在標題中找到根據，不要自行補充或推測公司意圖；"
                                       "標題沒提到的公司就不要寫。")},
        {"role": "user", "content": prompt},
    ], max_tokens=800)


# ---------------------------------------------------------------- 主流程
def build(now: datetime | None = None, cnyes=fetch_cnyes, yahoo=fetch_yahoo, llm=llm_scores, brief_fn=brief,
          names=stock_names, extra=fetch_extra, twse=fetch_twse_material) -> dict:
    now = now or datetime.now(TZ_TW)
    items, errors = fetch_all(now, cnyes, yahoo, extra, twse)
    engine = score(items, llm)
    topics = classify(items)
    stocks = hot_stocks(items, names)
    chain = ai_chain(items)
    text = None
    try:
        text = brief_fn(items, topics, stocks, chain)
    except Exception as e:  # noqa: BLE001
        errors.append(f"brief: {e}")
    return {
        "updatedAt": now.strftime("%Y-%m-%d %H:%M:%S"),
        "headlineCount": len(items),
        "sentimentEngine": engine,
        "engineCounts": dict(Counter(it.get("engine", "lexicon") for it in items)),
        "sourceCounts": dict(Counter(it["source"] for it in items).most_common()),
        "topTopics": topics,
        "hotStocks": stocks,
        "aiChain": chain,
        "noLlmSources": sorted({it["source"] for it in items if not it.get("llm_ok", True)}),
        "brief": text,
        "errors": errors,
        "headlines": sorted([
            {"title": it["title"], "titleZh": "", "source": it["source"], "publisher": "", "url": it["url"],
             "score": it["score"], "engine": it["engine"], "topics": it["topics"],
             "published": it["published"].strftime("%m-%d %H:%M") if it["published"] else ""}
            for it in items], key=lambda x: abs(x["score"]), reverse=True),
    }


def markdown(tw: dict) -> list[str]:
    if not tw or not tw.get("headlineCount"):
        return []
    out = ["", "---", "", f"## 🇹🇼 台股市場討論（{tw['headlineCount']} 則，情緒引擎：{'LLM' if tw['sentimentEngine'] == 'llm' else '中文詞典'}）", "",
           "| 主題 | 則數 | 情緒 |", "|------|:----:|:----:|"]
    out += [f"| {t['name']} | {t['count']} | {t['sentiment']} |" for t in tw["topTopics"]]
    if tw.get("hotStocks"):
        out += ["", "最常被提到：" + "、".join(f"{s['name']}({s['code']}) {s['count']}" for s in tw["hotStocks"][:8])]
    if tw.get("brief"):
        out += ["", tw["brief"]]
    out += ["", "### 情緒最強的標題", ""]
    out += [f"- {h['score']:+.2f} [{h['title']}]({h['url']})（{h['source']}{(' ' + h['published']) if h.get('published') else ''}）" for h in tw["headlines"][:15]]
    return out


if __name__ == "__main__":
    print(json.dumps(build(), ensure_ascii=False, indent=2)[:3000])
