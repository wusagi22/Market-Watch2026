# ============================================================
# market_buzz.py — 每日市場討論表
# 整合 RSS 新聞、恐慌貪婪指數、熱門股票萃取
# 執行方式：python market_buzz.py
# 不需要任何 API Key
# ============================================================

import re
import datetime
import json
from pathlib import Path
import requests
import feedparser
from collections import Counter
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
# 新增這兩行
from googletrans import Translator

try:
    from fingpt_bridge import (
        enrich_headlines,
        fingpt_mode,
        format_brief_section,
        generate_daily_brief,
    )
except ImportError:  # pragma: no cover
    def fingpt_mode() -> str:
        return "off"

    def enrich_headlines(headlines, limit=40):
        return headlines

    def generate_daily_brief(*_args, **_kwargs):
        return None

    def format_brief_section(*_args, **_kwargs):
        return []

_analyzer = SentimentIntensityAnalyzer()
# 初始化翻譯器
translator = Translator()

# ------------------------------------------------------------------
# RSS 新聞來源（可自由新增/刪除）
# ------------------------------------------------------------------
RSS_FEEDS = {
    "Yahoo Finance":  "https://feeds.finance.yahoo.com/rss/2.0/headline?region=US&lang=en-US",
    "MarketWatch":    "https://www.marketwatch.com/rss/topstories",
    "Reuters":        "https://feeds.reuters.com/reuters/businessNews",
    "CNBC Markets":   "https://www.cnbc.com/id/20910258/device/rss/rss.html",
    "Benzinga":       "https://www.benzinga.com/feed",
}

MAX_HEADLINES_PER_SOURCE = 20   # 每個來源最多抓幾條
REQUEST_TIMEOUT = 8             # 秒

# ------------------------------------------------------------------
# 主題關鍵字對照表（可新增主題或關鍵字）
# ------------------------------------------------------------------
TOPIC_KEYWORDS = {
    "🤖 AI / 科技":   ["AI", "artificial intelligence", "semiconductor", "chip",
                       "nvidia", "nvda", "tsmc", "microsoft", "apple", "google",
                       "meta", "tech", "robot", "quantum", "data center"],
    "📈 利率 / Fed":   ["fed", "federal reserve", "rate hike", "rate cut", "fomc",
                       "inflation", "cpi", "yield", "bond", "powell", "interest rate",
                       "treasury", "monetary"],
    "⚡ 能源 / 大宗":  ["oil", "crude", "opec", "energy", "gold", "copper", "silver",
                       "natural gas", "commodity", "brent", "wti"],
    "🌍 地緣政治":     ["war", "china", "trade war", "tariff", "sanction", "geopolit",
                       "ukraine", "russia", "middle east", "iran", "taiwan strait",
                       "north korea"],
    "₿ 加密貨幣":      ["bitcoin", "crypto", "ethereum", "btc", "eth", "blockchain",
                       "defi", "stablecoin", "coinbase", "binance"],
    "🏦 財報 / 企業":  ["earnings", "revenue", "profit", "quarterly", "results",
                       "guidance", "ipo", "merger", "acquisition", "buyback",
                       "dividend"],
    "📊 股市整體":     ["s&p", "sp500", "dow jones", "nasdaq", "rally", "correction",
                       "bull", "bear", "volatility", "vix", "market"],
    "🏠 房地產":       ["housing", "real estate", "mortgage", "home price", "reits",
                       "property", "construction"],
}

# 常見美股代號（用來從標題中萃取熱門股票）
KNOWN_TICKERS = [
    "NVDA", "AAPL", "MSFT", "GOOGL", "AMZN", "META", "TSLA", "AVGO",
    "AMD", "INTC", "TSM", "JPM", "BAC", "GS", "MS", "BRK", "SPY",
    "QQQ", "VOO", "GLD", "TLT", "XLE", "SOXX", "SOXL", "ARKK",
    "PLTR", "ARM", "SMCI", "ORCL", "CRM", "NFLX", "UBER", "COIN",
    "BTC", "ETH", "VIX", "DXY", "WTI",
]


# ============================================================
# 資料抓取
# ============================================================

def fetch_all_headlines() -> list[dict]:
    """從所有 RSS 來源抓取標題，回傳 list of {source, title, summary}"""
    all_items = []
    for source, url in RSS_FEEDS.items():
        try:
            feed = feedparser.parse(url)
            count = 0
            for entry in feed.entries:
                if count >= MAX_HEADLINES_PER_SOURCE:
                    break
                title = entry.get("title", "").strip()
                summary = entry.get("summary", "").strip()[:200]
                if title:
                    all_items.append({
                        "source":  source,
                        "title":   title,
                        "summary": summary,
                        "score":   _analyzer.polarity_scores(title)["compound"],
                    })
                    count += 1
        except Exception:
            continue
    return all_items


def fetch_fear_greed() -> dict:
    """
    抓取 CNN 恐慌貪婪指數（使用 alternative.me 公開 API）
    回傳 {value, label, timestamp}
    """
    url = "https://api.alternative.me/fng/?limit=1"
    try:
        r = requests.get(url, timeout=REQUEST_TIMEOUT,
                         headers={"User-Agent": "ETF-Market-Buzz/1.0"})
        data = r.json()["data"][0]
        value = int(data["value"])
        label = data["value_classification"]
        if value >= 75:
            emoji = "😱 極度貪婪"
        elif value >= 55:
            emoji = "😊 貪婪"
        elif value >= 45:
            emoji = "😐 中性"
        elif value >= 25:
            emoji = "😟 恐慌"
        else:
            emoji = "🫨 極度恐慌"
        return {"value": value, "label": label, "emoji": emoji}
    except Exception:
        return {"value": None, "label": "N/A", "emoji": "⚠️ 無法取得"}


# ============================================================
# 分析邏輯
# ============================================================

def classify_topics(headlines: list[dict]) -> dict:
    """
    將標題依主題關鍵字分類，統計各主題的：
      count     — 出現次數
      avg_score — 平均情緒分數
      top_titles — 代表標題（最高情緒絕對值的前 2 條）
    """
    topic_data = {t: {"count": 0, "scores": [], "titles": []} for t in TOPIC_KEYWORDS}

    for item in headlines:
        text = (item["title"] + " " + item["summary"]).lower()
        for topic, keywords in TOPIC_KEYWORDS.items():
            if any(kw.lower() in text for kw in keywords):
                topic_data[topic]["count"]  += 1
                topic_data[topic]["scores"].append(item["score"])
                topic_data[topic]["titles"].append((abs(item["score"]), item["title"]))

    result = {}
    for topic, data in topic_data.items():
        if data["count"] == 0:
            continue
        avg = sum(data["scores"]) / len(data["scores"])
        top = sorted(data["titles"], reverse=True)[:2]
        if avg > 0.05:
            sentiment = "😊 偏多"
        elif avg < -0.05:
            sentiment = "😟 偏空"
        else:
            sentiment = "😐 中性"
        result[topic] = {
            "count":     data["count"],
            "avg_score": round(avg, 3),
            "sentiment": sentiment,
            "top_titles": [t for _, t in top],
        }

    return dict(sorted(result.items(), key=lambda x: -x[1]["count"]))


def extract_hot_tickers(headlines: list[dict]) -> list[tuple]:
    """從所有標題中萃取最常出現的股票代號，回傳 [(ticker, count), ...]"""
    counter = Counter()
    for item in headlines:
        text = item["title"].upper()
        words = re.findall(r'\b[A-Z]{2,5}\b', text)
        for w in words:
            if w in KNOWN_TICKERS:
                counter[w] += 1
    return counter.most_common(10)


def heat_bar(count: int, max_count: int) -> str:
    """將出現次數轉成火焰熱度條"""
    ratio = count / max(max_count, 1)
    if ratio >= 0.7:
        return "🔥🔥🔥"
    elif ratio >= 0.4:
        return "🔥🔥"
    elif ratio >= 0.15:
        return "🔥"
    else:
        return "·"


# ============================================================
# 報告輸出
# ============================================================

def write_market_buzz(
    topics: dict,
    fear_greed: dict,
    hot_tickers: list[tuple],
    headlines: list[dict],
    total_count: int,
    fingpt_brief: str | None = None,
) -> None:
    """輸出每日市場討論表到 MARKET_BUZZ.md"""

    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    max_count = max((v["count"] for v in topics.values()), default=1)
    engine = fingpt_mode()
    sentiment_note = (
        "FinGPT 金融情緒（FINGPT_MODE=" + engine + "）"
        if engine not in ("", "off", "0", "false", "vader")
        else "VADER NLP（可用 FINGPT_MODE=openrouter 或 openai 升級為 FinGPT）"
    )

    lines = [
        "# 📰 每日市場討論表",
        f"更新時間：{now} ｜ 共抓取 {total_count} 條標題",
        "",
        "---",
        "",
        "## 🔍 今日市場在討論什麼",
        "",
        "| 主題 | 熱度 | 則數 | 市場情緒 | 代表標題 |",
        "|------|:----:|:----:|:--------:|---------|",
    ]

    for topic, data in topics.items():
        heat = heat_bar(data["count"], max_count)
        top_title = data["top_titles"][0][:55] + "…" if data["top_titles"] else "—"
        lines.append(
            f"| {topic} | {heat} | {data['count']} | {data['sentiment']} | {top_title} |"
        )

    # 在此加入定義說明
    lines += [
        "",
        "> **💡 指標定義說明：**",
        "> * **熱度 (🔥)**：根據當日新聞出現頻率加權計算 (🔥 ≥15%, 🔥🔥 ≥40%, 🔥🔥🔥 ≥70%)。",
        "> * **則數**：該主題相關的新聞報導總篇數。",
        f"> * **市場情緒**：{sentiment_note}；平均得分 >0.05 為偏多, < -0.05 為偏空。",
        "",
    ]

    lines += format_brief_section(fingpt_brief, engine if engine not in ("off",) else "—")

    # Fear & Greed
    fg = fear_greed
    fg_str = f"{fg['value']} / 100 — {fg['label']}" if fg["value"] else "N/A"
    lines += [
        "",
        "---",
        "",
        "## 😱 恐慌貪婪指數（Fear & Greed Index）",
        "",
        f"**{fg['emoji']} {fg_str}**",
        "",
        "> 0–24 極度恐慌 ／ 25–44 恐慌 ／ 45–55 中性 ／ 56–74 貪婪 ／ 75–100 極度貪婪",
        "",
    ]

    # Hot tickers
    if hot_tickers:
        lines += [
            "---",
            "",
            "## 🏆 今日標題最常提到的股票",
            "",
            "| 排名 | 代號 | 出現次數 |",
            "|:----:|------|:-------:|",
        ]
        for i, (ticker, count) in enumerate(hot_tickers, 1):
            lines.append(f"| {i} | **{ticker}** | {count} |")
        lines.append("")

    # All headlines by topic
    lines += [
        "---",
        "",
        "## 🗂️ 今日新聞標題（依主題分類）",
        "",
    ]

    for topic, data in topics.items():
        lines.append(f"### {topic} {data['sentiment']} ({data['count']} 則)")
        # Collect all headlines matching this topic
        matching = []
        for item in headlines:
            text = (item["title"] + " " + item["summary"]).lower()
            keywords = TOPIC_KEYWORDS[topic]
            if any(kw.lower() in text for kw in keywords):
                matching.append(item)
        # Sort by sentiment strength (most positive first, then most negative)
        matching.sort(key=lambda x: x["score"], reverse=True)
        for item in matching:
            sign = "📈" if item["score"] > 0.05 else ("📉" if item["score"] < -0.05 else "➖")
            
            # --- 新增翻譯邏輯 ---
            try:
                # 嘗試翻譯成繁體中文 (zh-tw)
                translated_title = translator.translate(item['title'], dest='zh-tw').text
                display_text = f"{item['title']} / {translated_title}"
            except:
                # 若翻譯失敗，則僅顯示原文
                display_text = item['title']
            # --------------------
            
            # 這裡修正為調用 display_text
            lines.append(f"- {sign} **[{item['source']}]** {display_text}")
        lines.append("")

    # All headlines by source
    lines += [
        "---",
        "",
        "## 📋 所有標題（依來源）",
        "",
    ]

    by_source: dict[str, list] = {}
    for item in headlines:
        by_source.setdefault(item["source"], []).append(item)

    for source, items in by_source.items():
        lines.append(f"### {source} ({len(items)} 則)")
        for item in sorted(items, key=lambda x: x["score"], reverse=True):
            sign = "📈" if item["score"] > 0.05 else ("📉" if item["score"] < -0.05 else "➖")
            
            # --- 依來源分類的區塊也同步新增翻譯邏輯 ---
            try:
                translated_title = translator.translate(item['title'], dest='zh-tw').text
                display_text = f"{item['title']} / {translated_title}"
            except:
                display_text = item['title']
            # --------------------
            
            lines.append(f"- {sign} {display_text}")
        lines.append("")

    lines += ["---", "*由 ETF 風險監測系統自動彙整，僅供參考。先看來源，再看結論。*", ""]

    with open("etf-monitor/MARKET_BUZZ.md", "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    print("📰 MARKET_BUZZ.md 已更新")


def write_market_buzz_json(
    topics: dict,
    fear_greed: dict,
    hot_tickers: list[tuple],
    total_count: int,
    fingpt_brief: str | None = None,
) -> None:
    """輸出 market-buzz.json 供 Pages UI 讀取 FinGPT 解讀。"""
    engine = fingpt_mode()
    active = engine not in ("", "off", "0", "false", "vader")
    payload = {
        "version": 1,
        "updatedAt": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "headlineCount": total_count,
        "fingpt": {
            "engine": engine if active else "off",
            "available": bool(fingpt_brief),
            "brief": fingpt_brief,
            "hint": (
                None
                if fingpt_brief
                else (
                    "FinGPT 未產出：請在 GitHub Secrets 設定 OPENROUTER_API_KEY，"
                    "或本地 export FINGPT_MODE=openrouter"
                )
            ),
        },
        "fearGreed": fear_greed,
        "topTopics": [
            {
                "name": name,
                "count": data.get("count"),
                "sentiment": data.get("sentiment"),
            }
            for name, data in list(topics.items())[:8]
        ],
        "hotTickers": [{"symbol": t, "count": c} for t, c in hot_tickers[:10]],
    }
    out_paths = [
        Path("etf-monitor/data/market-buzz.json"),
        Path("docs/reports/market-buzz.json"),
    ]
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    for path in out_paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    print("📰 market-buzz.json 已更新")


def print_buzz_summary(topics: dict, fear_greed: dict, hot_tickers: list[tuple]) -> None:
    """終端機快速摘要"""
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    sep = "=" * 60
    print(f"\n{sep}")
    print(f"  每日市場討論表  {now}")
    print(sep)

    fg = fear_greed
    print(f"\n  恐慌貪婪指數：{fg['emoji']}  {fg['value']}/100" if fg["value"] else "\n  恐慌貪婪指數：無法取得")

    print("\n  ─ 今日熱門主題 ──────────────────────")
    max_c = max((v["count"] for v in topics.values()), default=1)
    for topic, data in list(topics.items())[:6]:
        print(f"  {heat_bar(data['count'],max_c)} {topic:<16} {data['count']:>3}則  {data['sentiment']}")

    if hot_tickers:
        print("\n  ─ 最常提到的股票 ────────────────────")
        top5 = "  ".join(f"{t}({c})" for t, c in hot_tickers[:5])
        print(f"  {top5}")

    print(f"\n{sep}\n")


# ============================================================
# 主程式
# ============================================================

def run_market_buzz() -> None:
    print("正在抓取市場討論資料，請稍候...")
    headlines = fetch_all_headlines()
    mode = fingpt_mode()
    if mode not in ("", "off", "0", "false", "vader"):
        print(f"FinGPT 橋接啟用：FINGPT_MODE={mode}")
        headlines = enrich_headlines(headlines)

    fear_greed = fetch_fear_greed()
    topics = classify_topics(headlines)
    hot_tickers = extract_hot_tickers(headlines)
    brief = generate_daily_brief(topics, fear_greed, hot_tickers, headlines)

    print_buzz_summary(topics, fear_greed, hot_tickers)
    write_market_buzz(
        topics,
        fear_greed,
        hot_tickers,
        headlines,
        len(headlines),
        fingpt_brief=brief,
    )
    write_market_buzz_json(
        topics,
        fear_greed,
        hot_tickers,
        len(headlines),
        fingpt_brief=brief,
    )


if __name__ == "__main__":
    run_market_buzz()
