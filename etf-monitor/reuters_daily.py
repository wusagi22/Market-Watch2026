# ============================================================
# reuters_daily.py — 日報用路透社頭條
#
# 用途：把路透社（Reuters）對 AI 產業鏈與台股相關主題的最新報導標題
# 放進每日報告（etf-monitor/README.md），作為背景新聞。
# 不改變任何分數、門檻與買賣規則；標題為英文原文，點連結看全文。
#
# 機制：沿用 market_buzz.py 已經驗證過的 GDELT DOC 2.0 路線
# （免費、免 API key），查詢後只保留 domain 為 reuters.com 的文章。
# 注意：Reuters 官方 RSS 已於數年前停止服務，所以這裡不用 RSS，
# 改走 GDELT 檢索（market_buzz.py 第 99 行註解同樣說明了這點）。
#
# 失敗原則（與 tw_factors.py 一致）：來源失敗時回傳「未取得」行，
# 絕不以舊聞填充，也絕不讓本模組的失敗拖垮主報告。
#
# GDELT 429 限流防禦（2026-11-02 新增）：GDELT 檢索結果原本會空白
# （有錯誤且零篇路透社文章）時，自動輪替至本地財經 RSS 備用（中央社產經／科技、
# 鉅亨網台股、自由財經），避免資訊斷層。觸發條件很窄：只有「GDELT
# 有錯誤且零篇路透社文章」才輪替；GDELT 成功但零篇（真的沒新聞）或
# 部分成功有文章時，不輪替。備用節的標題絕不寫成路透社，來源逐篇標明；
# 備用也失敗時，回落到原本的「未取得」行，並把兩邊的失敗原因都寫出來。
# 備用只用 Python 標準庫解析 RSS，不新增 feedparser 之外的依賴。
#
# 環境變數（皆為選用）：
#   REUTERS_TIMESPAN=24h    GDELT 回溯時間，預設 24h
#   REUTERS_MAX=10          每個查詢筆數，預設 10（上限 250）
#   REUTERS_TOP=8           報導列出的上限，預設 8
# ============================================================
from __future__ import annotations

import datetime
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

import requests

GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
USER_AGENT = "Market-Watch2026-reuters-daily/1.0"

TIMESPAN = os.getenv("REUTERS_TIMESPAN", "24h")
MAX_RECORDS = int(os.getenv("REUTERS_MAX", "25"))
TOP_N = int(os.getenv("REUTERS_TOP", "8"))
TIMEOUT = 45
RETRIES = 2
BACKOFF_429 = 20
# GDELT 明文要求每 5 秒最多一個查詢，平行打會被限流，
# 所以這裡刻意循序查詢（market_buzz.py 用 2 個 worker 是另一種取捨，
# 本模組只有 3 個查詢，循序加間隔最穩）。
QUERY_GAP_SECS = 6

# 主題鎖定 Serena 的關注範圍：台積電／台灣半導體、AI 基建舉債、
# 輝達與 AI 晶片。查詢語法與 market_buzz.py 的 GDELT_QUERIES 一致，
# 來源過濾在客戶端做（只留 reuters.com），不依賴 GDELT 的 domain 語法。
QUERIES = [
    '(TSMC OR "Taiwan Semiconductor" OR Taiwan) sourcelang:eng',
    '("AI infrastructure" OR neocloud OR "data center") sourcelang:eng',
    '(Nvidia OR "AI chips" OR semiconductors) sourcelang:eng',
]

# 本地財經 RSS 備用（GDELT 全部失敗時才用）。網址皆為各媒體官方 RSS 頁
# 列出的第一方 feed，2026-11-02 已驗證當日內容新鮮：
# 中央社產經證券、中央社科技、鉅亨網台股、自由財經。
FALLBACK_FEEDS = [
    ("中央社", "https://feeds.feedburner.com/rsscna/finance"),
    ("中央社", "https://feeds.feedburner.com/rsscna/technology"),
    ("鉅亨網", "https://news.cnyes.com/rss/v1/news/category/tw_stock"),
    ("自由財經", "https://news.ltn.com.tw/rss/business.xml"),
]
FALLBACK_TIMEOUT = 20
# 備用主題關鍵字：對齊上面三個 GDELT 主題（台積電／台灣半導體、
# AI 基建、輝達與 AI 晶片）。中文用子字串比對，英文用單詞邊界比對，
# 避免 AI 誤中 said 這類單詞。
FALLBACK_KEYWORDS_CJK = ("台積電", "半導體", "晶片", "人工智慧", "資料中心", "算力", "伺服器")
FALLBACK_KEYWORDS_ASCII = ("TSMC", "NVIDIA", "AI")


def _matches_topic(text: str) -> bool:
    """標題或摘要是否命中備用主題。"""
    if not text:
        return False
    for kw in FALLBACK_KEYWORDS_CJK:
        if kw in text:
            return True
    for kw in FALLBACK_KEYWORDS_ASCII:
        if re.search(rf"\b{re.escape(kw)}\b", text, re.IGNORECASE):
            return True
    return False


def _parse_pubdate(raw: str) -> float:
    """RSS pubDate（RFC 822）或 Atom 時間轉時間戳；解析失敗回 0（排最後）。"""
    if not raw:
        return 0.0
    try:
        return parsedate_to_datetime(raw.strip()).timestamp()
    except Exception:
        pass
    try:
        dt = datetime.datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        return dt.timestamp()
    except Exception:
        return 0.0


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _parse_feed(xml_text: str, source: str) -> list[dict]:
    """解析 RSS 2.0 或 Atom，只取標題、連結、時間、摘要。"""
    try:
        root = ET.fromstring(xml_text)
    except Exception:
        return []
    items: list[dict] = []
    for elem in root.iter():
        name = _local_name(elem.tag)
        if name not in ("item", "entry"):
            continue
        title = link = pub = summary = ""
        for child in elem:
            cname = _local_name(child.tag)
            ctext = (child.text or "").strip()
            if cname == "title" and not title:
                title = ctext
            elif cname == "link":
                href = (child.get("href") or "").strip()
                if href and not link:
                    link = href
                elif ctext and not link:
                    link = ctext
            elif cname in ("pubDate", "published", "updated") and not pub:
                pub = ctext
            elif cname in ("description", "summary") and not summary:
                summary = ctext
        if title and link:
            items.append({"title": title, "url": link, "source": source,
                          "pub": pub, "ts": _parse_pubdate(pub), "summary": summary})
    return items


def _fetch_one_fallback_feed(source: str, url: str) -> tuple[list[dict], str | None]:
    """抓一個備用 RSS，只留命中主題的文章。"""
    try:
        r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=FALLBACK_TIMEOUT)
        r.raise_for_status()
    except Exception as exc:
        return [], f"{source} RSS 失敗：{type(exc).__name__}"
    parsed = _parse_feed(r.text, source)
    if not parsed:
        return [], f"{source} RSS 無法解析或零篇"
    matched = [it for it in parsed if _matches_topic(it["title"]) or _matches_topic(it["summary"])]
    print(f"  ✅ 備用 RSS「{source}」{len(parsed)} 篇，命中主題 {len(matched)} 篇")
    return matched, None


def fetch_fallback_items() -> tuple[list[dict], list[str]]:
    """循序抓四個備用 RSS，去重後按時間倒序，取前 TOP_N 篇。"""
    all_items: list[dict] = []
    errors: list[str] = []
    for source, url in FALLBACK_FEEDS:
        items, err = _fetch_one_fallback_feed(source, url)
        if err:
            print(f"  ⚠️ 備用 RSS「{source}」失敗 — {err}")
            errors.append(err)
        all_items.extend(items)
    seen: set[str] = set()
    deduped: list[dict] = []
    for it in all_items:
        if it["url"] in seen:
            continue
        seen.add(it["url"])
        deduped.append(it)
    deduped.sort(key=lambda x: x.get("ts", 0.0), reverse=True)
    return deduped[:TOP_N], errors


def render_fallback_markdown(items: list[dict], gdelt_errors: list[str],
                             fallback_errors: list[str]) -> list[str]:
    """備用節行：標題明寫備用來源，絕不冒充路透社；來源逐篇標明。"""
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [
        "## 📰 本地財經快訊（備用來源）",
        "本節用途：路透社檢索失敗時的備用背景新聞，與路透社頭條節相同，只作背景；不改變任何分數、門檻與買賣規則。",
        f"檢索時間：{now}（新加坡時間）；路透社檢索失敗原因：{'; '.join(gdelt_errors)}；本節改用本地財經 RSS 備用（中央社、鉅亨網、自由財經），標題為中文原文，點連結看全文。",
        "",
    ]
    for it in items:
        stamp = ""
        if it.get("pub"):
            stamp = f"（{it['pub']}）"
        lines.append(f"- [{it['title']}]({it['url']})（{it['source']}）{stamp}")
    if fallback_errors:
        lines.append("")
        lines.append(f"註：部分備用來源失敗（{'; '.join(fallback_errors)}），上列為成功來源的部分。")
    return lines


def _gdelt_search(query: str) -> tuple[list[dict], str | None]:
    """向 GDELT DOC 2.0 查一個主題，只保留 reuters.com 的文章。"""
    data = None
    last_err = None
    for attempt in range(1, RETRIES + 1):
        try:
            r = requests.get(
                GDELT_URL,
                params={
                    "query": query,
                    "mode": "artlist",
                    "maxrecords": MAX_RECORDS,
                    "timespan": TIMESPAN,
                    # datedesc：日報要的是最新頭條，不是相關度排序
                    "sort": "datedesc",
                    "format": "json",
                },
                headers={"User-Agent": USER_AGENT},
                timeout=TIMEOUT,
            )
            r.raise_for_status()
            text = r.text.strip()
            if not text.startswith("{"):
                return [], f"非 JSON 回應：{text[:120]}"
            data = json.loads(text)
            break
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status == 429:
                if attempt == 1:
                    last_err = "429 限流"
                    time.sleep(BACKOFF_429)
                    continue
                return [], "429 限流（短時間內查詢過多，GDELT 暫時拒絕）"
            last_err = f"{type(exc).__name__}: {exc}"
            if attempt < RETRIES:
                time.sleep(3 * attempt)
    if data is None:
        return [], f"{last_err}（已重試 {RETRIES} 次）"

    items = []
    for art in data.get("articles", []):
        title = (art.get("title") or "").strip()
        url = art.get("url", "")
        domain = (art.get("domain") or "").lower()
        if not title or not url:
            continue
        # 只留路透社：GDELT 什麼都收，不過濾會混進其他來源
        if not (domain == "reuters.com" or domain.endswith(".reuters.com")):
            continue
        items.append({
            "title": title,
            "url": url,
            "seendate": art.get("seendate", ""),
        })
    return items, None


def fetch_reuters_items() -> tuple[list[dict], list[str]]:
    """循序查詢三個主題（配合 GDELT 每 5 秒一個查詢的限制），
    回傳（去重、按時間倒序的文章，錯誤訊息列表）。"""
    all_items: list[dict] = []
    errors: list[str] = []
    for idx, query in enumerate(QUERIES):
        if idx > 0:
            time.sleep(QUERY_GAP_SECS)
        items, err = _gdelt_search(query)
        label = re.sub(r"\s*sourcelang:eng\s*", "", query)[:38]
        if err:
            print(f"  ⚠️ GDELT 路透社「{label}」失敗 — {err}")
            errors.append(f"{label}：{err}")
        else:
            print(f"  ✅ GDELT 路透社「{label:<39}」{len(items):>3} 則")
        all_items.extend(items)
    # 去重（同一文章可能命中多個主題查詢），按 seendate 倒序
    seen: set[str] = set()
    deduped: list[dict] = []
    for it in all_items:
        if it["url"] in seen:
            continue
        seen.add(it["url"])
        deduped.append(it)
    deduped.sort(key=lambda x: x.get("seendate", ""), reverse=True)
    return deduped[:TOP_N], errors


def _fmt_seendate(raw: str) -> str:
    """GDELT seendate（20261101T123000Z）轉成可讀的 UTC 時間，解析失敗則原樣回傳。"""
    try:
        dt = datetime.datetime.strptime(raw, "%Y%m%dT%H%M%SZ")
        return dt.strftime("%Y-%m-%d %H:%M UTC")
    except Exception:
        return raw


def render_reuters_markdown(items: list[dict], errors: list[str]) -> list[str]:
    """把檢索結果轉成日報章節行。失敗或無結果時寫明原因，不填充舊聞。"""
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [
        "## 📰 路透社頭條（Reuters，GDELT 檢索）",
        "本節用途：看路透社對 AI 產業鏈與台股相關主題的最新報導標題，作為日報的背景新聞；不改變任何分數、門檻與買賣規則。",
        f"檢索時間：{now}（新加坡時間）；回溯窗口：{TIMESPAN}；來源：GDELT DOC 2.0，僅保留 reuters.com 文章，免 API key。標題為英文原文，點連結看全文。",
        "",
    ]
    if errors and not items:
        lines.append(f"本日路透社頭條未能取得（來源失敗：{'; '.join(errors)}），以下留白，不以舊聞填充。")
        return lines
    if not items:
        lines.append(f"過去 {TIMESPAN} 內，GDELT 未檢索到路透社相關主題頭條。")
        return lines
    for it in items:
        when = _fmt_seendate(it.get("seendate", ""))
        stamp = f"（{when}）" if when else ""
        lines.append(f"- [{it['title']}]({it['url']}){stamp}")
    if errors:
        lines.append("")
        lines.append(f"註：部分主題查詢失敗（{'; '.join(errors)}），上列為成功查詢到的部分。")
    return lines


def build_reuters_lines() -> list[str]:
    """日報接線用：永不拋出例外，失敗時回傳「未取得」行。
    GDELT 有錯誤且零篇時，自動輪替至本地財經 RSS 備用；備用也失敗時，
    回落到原本的路透社「未取得」行，並把兩邊的失敗原因都寫出來。
    GDELT 成功（即使零篇）或部分成功有文章時，不輪替。"""
    try:
        items, errors = fetch_reuters_items()
        if items or not errors:
            return render_reuters_markdown(items, errors)
        print("  ⚠️ GDELT 路透社檢索空白（有錯誤且零篇），輪替至本地財經 RSS 備用")
        fb_items, fb_errors = fetch_fallback_items()
        if fb_items:
            return render_fallback_markdown(fb_items, errors, fb_errors)
        return render_reuters_markdown([], errors + fb_errors)
    except Exception as exc:
        print(f"⚠️ 路透社頭條模組失敗：{exc}")
        return [
            "## 📰 路透社頭條（Reuters，GDELT 檢索）",
            "本節用途：看路透社對 AI 產業鏈與台股相關主題的最新報導標題，作為日報的背景新聞；不改變任何分數、門檻與買賣規則。",
            f"本日路透社頭條未能取得（模組失敗：{exc}），以下留白，不以舊聞填充。",
        ]


if __name__ == "__main__":
    for line in build_reuters_lines():
        print(line)
