# ============================================================
# market_buzz.py — 每日市場討論表
# 整合 RSS + GDELT 新聞、恐慌貪婪指數、熱門股票萃取、金融情緒分析
# 執行方式：python etf-monitor/market_buzz.py
# 開箱即用，不需要任何 API Key
#
# 環境變數（皆為選用）：
#   BUZZ_SENTIMENT=auto|finbert|vader   情緒引擎，預設 auto
#   BUZZ_GDELT=0                        關閉 GDELT 來源
#   BUZZ_GDELT_TIMESPAN=48h             GDELT 回溯時間，預設 24h
#   BUZZ_GDELT_MAX=40                   每個 GDELT 查詢筆數，預設 60（上限 250）
#   BUZZ_GDELT_DOMAINS=reuters.com,...  GDELT 來源白名單
#   BUZZ_TRANSLATE=0                    關閉標題翻譯（加速）
#   BUZZ_TRANSLATE_LANG=zh-CN           翻譯目標語言，預設 zh-TW
#   BIGDATA_API_KEY=xxx                 啟用 Bigdata.com/RavenPack 來源
#   FINGPT_MODE=openrouter|openai       啟用 FinGPT
#
# 選用套件：
#   pip install transformers torch      啟用 FinBERT（財經專用情緒模型）
# ============================================================
from __future__ import annotations

import calendar
import os
import re
import time
import json
import datetime
from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import requests
import feedparser
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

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

# ------------------------------------------------------------------
# 路徑 — 以本檔案位置為基準，不依賴當前工作目錄
# ------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent          # etf-monitor/
REPO_DIR = BASE_DIR.parent                          # repo root
MD_OUT = BASE_DIR / "MARKET_BUZZ.md"
JSON_OUTS = [
    BASE_DIR / "data" / "market-buzz.json",
    REPO_DIR / "docs" / "reports" / "market-buzz.json",
]
REPORTS_DIR = REPO_DIR / "docs" / "reports"  # 新聞情緒存檔（dated JSON/MD、索引、週摘要）
ARCHIVE_KEEP_DAYS = 90  # 日期選擇只保留最近 90 天；更舊的仍在 git 歷史裡

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0 Safari/537.36"
)
REQUEST_TIMEOUT = 8             # 秒
MAX_HEADLINES_PER_SOURCE = 20   # 每個來源最多抓幾條
TRANSLATE_ENABLED = os.getenv("BUZZ_TRANSLATE", "1") not in ("0", "false", "off")

# ------------------------------------------------------------------
# 情緒分析器 — VADER + 金融詞彙補強
# VADER 原始語料是社群媒體，對財經用語幾乎無感，必須注入金融詞典
# ------------------------------------------------------------------
_analyzer = SentimentIntensityAnalyzer()
_analyzer.lexicon.update({
    # 偏多
    "beat": 2.0, "beats": 2.0, "tops": 1.8, "surge": 2.6, "surges": 2.6,
    "soar": 2.8, "soars": 2.8, "rally": 2.2, "rallies": 2.2, "jump": 1.8,
    "jumps": 1.8, "upgrade": 2.0, "upgrades": 2.0, "outperform": 2.0,
    "bullish": 2.5, "record": 1.5, "rebound": 1.8, "recovery": 1.5,
    "expands": 1.2, "raises": 1.5, "hike": 0.5, "breakout": 1.8,
    # 偏空
    "miss": -2.0, "misses": -2.0, "plunge": -2.8, "plunges": -2.8,
    "slump": -2.3, "slumps": -2.3, "tumble": -2.4, "tumbles": -2.4,
    "selloff": -2.5, "sell-off": -2.5, "downgrade": -2.2, "downgrades": -2.2,
    "bearish": -2.5, "recession": -2.6, "default": -2.0, "layoffs": -2.2,
    "bankruptcy": -3.0, "probe": -1.5, "lawsuit": -1.5, "warning": -1.5,
    "warns": -1.6, "slashes": -1.8, "halts": -1.5, "crash": -2.8,
    "correction": -1.2, "sanctions": -1.8, "tariff": -1.2, "tariffs": -1.2,
})

# ------------------------------------------------------------------
# RSS 新聞來源（可自由新增/刪除）
# 註：Reuters 官方 RSS 已於數年前停止服務，改用 Investing.com
# ------------------------------------------------------------------
RSS_FEEDS = {
    "Yahoo Finance":  "https://finance.yahoo.com/news/rssindex",
    "MarketWatch":    "https://www.marketwatch.com/rss/topstories",
    "CNBC Markets":   "https://www.cnbc.com/id/20910258/device/rss/rss.html",
    "Benzinga":       "https://www.benzinga.com/feed",
    "Investing.com":  "https://www.investing.com/rss/news_25.rss",
    "Seeking Alpha":  "https://seekingalpha.com/market_currents.xml",
}

# ------------------------------------------------------------------
# 常青內容過濾 —— 這是報告品質的關鍵
#
# 觀察到的實際問題：
#   Benzinga 的 feed 幾乎全是「Best XXX Stocks」這類常年掛著的 SEO 推薦頁，
#   不是新聞。而且標題帶 Best / Top，情緒一律被評成偏多 ——
#   能源主題有一半則數來自這種頁面，「偏多」是假訊號。
#   Yahoo 的綜合 feed 則塞滿信用卡與保險的個人理財常青文。
#
# 這些不是新聞，不該進入熱度統計，也不值得花翻譯成本。
# 關閉：export BUZZ_FILTER_EVERGREEN=0
# ------------------------------------------------------------------
FILTER_EVERGREEN = os.getenv("BUZZ_FILTER_EVERGREEN", "1") not in ("0", "false", "off")

# 標題型態：清單頁、教學文、產品評測
EVERGREEN_TITLE_RE = re.compile(
    r"^\s*(?:the\s+)?(?:best|top|cheapest|worst)\b.{0,60}?"
    r"\b(?:stocks?|etfs?|funds?|cards?|companies|brokers?|accounts?|"
    r"insurance|rates?|picks?)\b"
    r"|^\s*(?:how (?:to|do|much|many)|what (?:is|are)|can you|should you|is it)\b"
    r"|\b(?:explained|review|guide|for beginners|step by step)\s*[:?]?\s*$",
    re.IGNORECASE,
)

# 網址路徑：個人理財、產品推薦、評測專區
EVERGREEN_URL_RE = re.compile(
    r"/(?:personal-finance|money|review|reviews|banking|insurance|"
    r"credit-cards|loans|mortgages|taxes)/",
    re.IGNORECASE,
)


def is_evergreen(title: str, url: str = "") -> bool:
    """判斷是否為常青 SEO 內容而非新聞。"""
    if not FILTER_EVERGREEN:
        return False
    return bool(EVERGREEN_TITLE_RE.search(title or "")
                or (url and EVERGREEN_URL_RE.search(url)))

# ------------------------------------------------------------------
# GDELT DOC 2.0 — 免費、免註冊、無額度上限的全球新聞語料
#
# 涵蓋數萬家媒體，遠比 6 個 RSS 廣。零成本。
#
# 注意：artlist 模式「不會」逐篇回傳 tone 分數（tone 在 GKG 資料集，
# 或只能用 tone>5 當查詢條件）。所以 GDELT 負責出語料，
# 情緒分數交給下面的 FinBERT。
#
# 關閉：export BUZZ_GDELT=0
# ------------------------------------------------------------------
GDELT_ENABLED = os.getenv("BUZZ_GDELT", "1") not in ("0", "false", "off")
GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
GDELT_TIMESPAN = os.getenv("BUZZ_GDELT_TIMESPAN", "24h")
GDELT_MAX_RECORDS = int(os.getenv("BUZZ_GDELT_MAX", "40"))   # 上限 250
# GDELT 是學術服務，回應本來就慢（複雜查詢常要 20-40 秒），
# 而且對並行請求會限流。所以 timeout 放寬、並行數壓到 2、失敗重試一次。
GDELT_TIMEOUT = int(os.getenv("BUZZ_GDELT_TIMEOUT", "45"))
GDELT_WORKERS = int(os.getenv("BUZZ_GDELT_WORKERS", "2"))
GDELT_RETRIES = int(os.getenv("BUZZ_GDELT_RETRIES", "2"))
GDELT_RATELIMIT_BACKOFF = int(os.getenv("BUZZ_GDELT_BACKOFF", "20"))  # 429 專用

GDELT_QUERIES = [
    '("stock market" OR "S&P 500" OR nasdaq) sourcelang:eng',
    '("federal reserve" OR fomc OR inflation OR "interest rates") sourcelang:eng',
    '(semiconductor OR "artificial intelligence" OR nvidia) sourcelang:eng',
    '(earnings OR guidance OR "quarterly results") sourcelang:eng',
    '(tariffs OR "trade war" OR sanctions) sourcelang:eng',
    '("oil prices" OR opec OR gold OR commodities) sourcelang:eng',
]

# GDELT 什麼都收，含地方小報與內容農場 —— 必須做來源白名單
GDELT_ALLOWED_DOMAINS = {
    d.strip().lower()
    for d in os.getenv(
        "BUZZ_GDELT_DOMAINS",
        "reuters.com,apnews.com,bloomberg.com,ft.com,wsj.com,cnbc.com,"
        "marketwatch.com,barrons.com,investing.com,yahoo.com,finance.yahoo.com,"
        "businessinsider.com,forbes.com,economist.com,axios.com,"
        "theguardian.com,bbc.com,bbc.co.uk,nytimes.com,washingtonpost.com,"
        "seekingalpha.com,benzinga.com,fortune.com,nikkei.com,scmp.com",
    ).split(",")
    if d.strip()
}

# ------------------------------------------------------------------
# FinBERT — 本地金融情緒模型，取代 VADER
#
# VADER 的語料是社群媒體與影評，對財經用語幾乎無感。
# FinBERT 是在財報與財經新聞上微調的 BERT，同樣免費，
# 但完全在本機跑，沒有 API 額度問題。
#
# 啟用：pip install transformers torch
#       export BUZZ_SENTIMENT=finbert     （預設 auto：裝了就用）
# 首次執行會下載約 440MB 模型，之後純本地推論。
# ------------------------------------------------------------------
SENTIMENT_ENGINE = os.getenv("BUZZ_SENTIMENT", "auto").lower()  # auto|finbert|vader
FINBERT_MODEL = os.getenv("BUZZ_FINBERT_MODEL", "ProsusAI/finbert")
FINBERT_BATCH = int(os.getenv("BUZZ_FINBERT_BATCH", "16"))

# ------------------------------------------------------------------
# Bigdata.com (RavenPack) — 選用來源
#
# 沒有 RSS，是需要 API key 的開發者 API。
# 未設 BIGDATA_API_KEY 時自動略過，其餘功能完全不受影響。
#
# 取得 key：https://platform.bigdata.com/api-keys
# 啟用：export BIGDATA_API_KEY=xxxxx
#
# 它的價值不在「多幾則新聞」，而在每個 chunk 自帶 RavenPack 的
# 金融情緒分數 —— 專為財經文本訓練，遠勝 VADER 的通用詞典。
# 因此有 Bigdata 情緒時一律優先採用。
# ------------------------------------------------------------------
BIGDATA_API_KEY = os.getenv("BIGDATA_API_KEY", "").strip()
BIGDATA_URL = "https://api.bigdata.com/v1/search"
BIGDATA_SEARCH_MODE = os.getenv("BIGDATA_SEARCH_MODE", "fast")   # fast | smart
BIGDATA_MAX_CHUNKS = int(os.getenv("BIGDATA_MAX_CHUNKS", "20"))
BIGDATA_LOOKBACK_HOURS = int(os.getenv("BIGDATA_LOOKBACK_HOURS", "24"))

# 對應 TOPIC_KEYWORDS 的八大主題，每個主題查一次
BIGDATA_QUERIES = [
    "US stock market moves, S&P 500 and Nasdaq direction",
    "Federal Reserve policy, interest rates and inflation data",
    "AI, semiconductors and big tech developments",
    "corporate earnings results and guidance changes",
    "oil, gold and commodity market moves",
    "geopolitical risk, tariffs and trade tensions",
]

# ------------------------------------------------------------------
# 主題關鍵字對照表（可新增主題或關鍵字）
# ------------------------------------------------------------------
TOPIC_KEYWORDS = {
    "🤖 AI / 科技":   ["ai", "artificial intelligence", "semiconductor", "chip",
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
    # 註：不能用裸的 "buyback" —— "Treasury buyback" / "debt buyback"
    # 是國債回購，與企業庫藏股無關，會把整批財政部新聞誤收進來。
    "🏦 財報 / 企業":  ["earnings", "revenue", "profit", "quarterly", "results",
                       "guidance", "ipo", "merger", "acquisition", "dividend",
                       "share buyback", "stock buyback", "share repurchase",
                       "eps", "operating margin"],
    "📊 股市整體":     ["s&p", "sp500", "dow jones", "nasdaq", "rally", "correction",
                       "bull", "bear", "volatility", "vix", "market"],
    "🏠 房地產":       ["housing", "real estate", "mortgage", "home price", "reits",
                       "property", "construction"],
}

# 常見美股代號 — 分成「明確」與「易混淆」兩組
# 易混淆的（ARM/COIN/MS/GS/BRK 也是普通英文字）必須有 $ 前綴或公司名佐證
UNAMBIGUOUS_TICKERS = {
    "NVDA", "AAPL", "MSFT", "GOOGL", "AMZN", "META", "TSLA", "AVGO",
    "AMD", "INTC", "TSM", "JPM", "BAC", "SPY", "QQQ", "VOO", "GLD",
    "TLT", "XLE", "SOXX", "SOXL", "ARKK", "PLTR", "SMCI", "ORCL",
    "CRM", "NFLX", "COIN", "BTC", "ETH", "VIX", "DXY", "WTI",
}
AMBIGUOUS_TICKERS = {"ARM", "MS", "GS", "BRK", "UBER"}

# 公司名 → 代號。財經標題多半寫公司全名而非代號，
# 這張表越完整，「最常提到的股票」那一欄才有參考價值。
NAME_TO_TICKER = {
    # 易混淆代號，必須靠公司名佐證
    "arm holdings": "ARM", "morgan stanley": "MS", "goldman sachs": "GS",
    "goldman": "GS", "berkshire": "BRK", "uber technologies": "UBER",
    # 大型科技
    "nvidia": "NVDA", "apple": "AAPL", "microsoft": "MSFT",
    "alphabet": "GOOGL", "google": "GOOGL", "amazon": "AMZN",
    "meta platforms": "META", "meta stock": "META", "facebook": "META",
    "tesla": "TSLA", "broadcom": "AVGO", "intel": "INTC",
    "palantir": "PLTR", "oracle": "ORCL", "netflix": "NFLX",
    "advanced micro": "AMD", "qualcomm": "QCOM", "micron": "MU",
    "arm ": "ARM", "asml": "ASML", "salesforce": "CRM", "adobe": "ADBE",
    "servicenow": "NOW", "snowflake": "SNOW", "datadog": "DDOG",
    "crowdstrike": "CRWD", "cloudflare": "NET", "supermicro": "SMCI",
    "super micro": "SMCI", "dell technologies": "DELL",
    "hewlett packard enterprise": "HPE", "hpe ": "HPE",
    "taiwan semiconductor": "TSM", "tsmc": "TSM", "samsung": "SSNLF",
    "applied materials": "AMAT", "lam research": "LRCX", "marvell": "MRVL",
    "texas instruments": "TXN", "ibm": "IBM", "cisco": "CSCO",
    # 金融
    "jpmorgan": "JPM", "jp morgan": "JPM", "bank of america": "BAC",
    "wells fargo": "WFC", "citigroup": "C", "blackrock": "BLK",
    "charles schwab": "SCHW", "visa": "V", "mastercard": "MA",
    "paypal": "PYPL", "jefferies": "JEF",
    # 消費 / 醫療 / 工業
    "walmart": "WMT", "costco": "COST", "target corp": "TGT",
    "home depot": "HD", "starbucks": "SBUX", "mcdonald": "MCD",
    "nike": "NKE", "disney": "DIS", "eli lilly": "LLY",
    "novo nordisk": "NVO", "pfizer": "PFE", "johnson & johnson": "JNJ",
    "unitedhealth": "UNH", "merck": "MRK", "abbvie": "ABBV",
    "boeing": "BA", "caterpillar": "CAT", "ge aerospace": "GE",
    # 能源 / 原物料
    "exxon": "XOM", "chevron": "CVX", "conocophillips": "COP",
    "occidental": "OXY", "newmont": "NEM", "freeport": "FCX",
    # 加密 / 其他
    "coinbase": "COIN", "microstrategy": "MSTR", "strategy inc": "MSTR",
    "robinhood": "HOOD", "block inc": "XYZ", "gopro": "GPRO",
    "reddit": "RDDT", "snap inc": "SNAP", "spotify": "SPOT",
}

CASHTAG_RE = re.compile(r"\$([A-Za-z]{1,5})\b")
UPPER_RE = re.compile(r"\b[A-Z]{2,5}\b")


def _compile_topic_patterns() -> dict[str, re.Pattern]:
    """
    以「單字邊界」編譯主題關鍵字。
    原本用 `kw in text` 是子字串比對，"ai" 會命中 raised/said/China，
    "eth" 命中 whether/together，"war" 命中 warning/software —— 熱度全被灌水。
    這裡改為前後不接英數字，並允許複數 s（chip→chips、tariff→tariffs）。
    """
    patterns = {}
    for topic, keywords in TOPIC_KEYWORDS.items():
        alts = "|".join(re.escape(k.lower()) for k in
                        sorted(keywords, key=len, reverse=True))
        patterns[topic] = re.compile(
            rf"(?<![a-z0-9])(?:{alts})s?(?![a-z0-9])"
        )
    return patterns


TOPIC_PATTERNS = _compile_topic_patterns()


TZ_TW = datetime.timezone(datetime.timedelta(hours=8))  # 台北／新加坡時間（UTC+8），與 tw_news.py 一致


def _rss_published(entry) -> datetime.datetime | None:
    """RSS published_parsed（feedparser 轉成 UTC 的 struct_time）→ 台北時間；缺失或解析失敗回 None。"""
    parsed = entry.get("published_parsed")
    if not parsed:
        return None
    try:
        return datetime.datetime.fromtimestamp(
            calendar.timegm(parsed), datetime.timezone.utc
        ).astimezone(TZ_TW)
    except Exception:
        return None


def _gdelt_published(raw: str | None) -> datetime.datetime | None:
    """GDELT seendate（20261120T063000Z，UTC）→ 台北時間；缺失或解析失敗回 None。"""
    if not raw:
        return None
    try:
        return datetime.datetime.strptime(raw, "%Y%m%dT%H%M%SZ").replace(
            tzinfo=datetime.timezone.utc
        ).astimezone(TZ_TW)
    except Exception:
        return None


def _iso_published(raw) -> datetime.datetime | None:
    """ISO 時間字串（2026-11-20T06:30:00Z）→ 台北時間；缺失或解析失敗回 None。"""
    if not raw or not isinstance(raw, str):
        return None
    try:
        dt = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(TZ_TW)
    except Exception:
        return None


# ============================================================
# 資料抓取
# ============================================================
def _fetch_one_feed(source: str, url: str) -> tuple[str, list[dict], str | None]:
    """抓單一 RSS。回傳 (來源, 項目清單, 錯誤訊息)。"""
    try:
        r = requests.get(
            url, timeout=REQUEST_TIMEOUT, headers={"User-Agent": USER_AGENT}
        )
        r.raise_for_status()
        feed = feedparser.parse(r.content)
    except Exception as exc:
        return source, [], f"{type(exc).__name__}: {exc}"

    if not feed.entries:
        return source, [], "feed 回傳 0 筆（來源可能已失效）"

    items = []
    skipped = 0
    for entry in feed.entries:
        if len(items) >= MAX_HEADLINES_PER_SOURCE:
            break
        title = (entry.get("title") or "").strip()
        if not title:
            continue
        link = entry.get("link", "")
        # 常青 SEO 內容不算新聞，且會扭曲主題情緒
        if is_evergreen(title, link):
            skipped += 1
            continue
        summary = re.sub(r"<[^>]+>", "", entry.get("summary", "")).strip()[:200]
        # 情緒分數用 title + summary，與主題分類的判斷基準一致
        blob = f"{title}. {summary}" if summary else title
        items.append({
            "source": source,
            "publisher": "",
            "title": title,
            "summary": summary,
            "score": _analyzer.polarity_scores(blob)["compound"],
            "sentiment_engine": "vader",
            "url": link,
            "published": _rss_published(entry),
        })
    if skipped:
        return source, items, f"__skipped__{skipped}"
    return source, items, None


def _gdelt_search(query: str) -> tuple[list[dict], str | None]:
    """向 GDELT DOC 2.0 查一個主題。免 API key。逾時會重試。"""
    data = None
    last_err = None
    for attempt in range(1, GDELT_RETRIES + 1):
        try:
            r = requests.get(
                GDELT_URL,
                params={
                    "query": query,
                    "mode": "artlist",
                    "maxrecords": GDELT_MAX_RECORDS,
                    "timespan": GDELT_TIMESPAN,
                    "sort": "hybridrel",
                    "format": "json",
                },
                headers={"User-Agent": USER_AGENT},
                timeout=GDELT_TIMEOUT,
            )
            r.raise_for_status()
            # GDELT 偶爾回傳非 JSON 的錯誤字串，而且仍是 HTTP 200
            text = r.text.strip()
            if not text.startswith("{"):
                return [], f"非 JSON 回應：{text[:120]}"
            data = json.loads(text)
            break
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status == 429:
                # 限流時短間隔重試只會加重問題。退一大步，且只再試一次。
                if attempt == 1:
                    last_err = "429 限流"
                    time.sleep(GDELT_RATELIMIT_BACKOFF)
                    continue
                return [], ("429 限流（短時間內查詢過多，GDELT 暫時拒絕）。"
                            "正常每日執行不會遇到；連續測試時可設 BUZZ_GDELT=0")
            last_err = f"{type(exc).__name__}: {exc}"
            if attempt < GDELT_RETRIES:
                time.sleep(3 * attempt)   # 一般錯誤：短退避後重試
    if data is None:
        return [], f"{last_err}（已重試 {GDELT_RETRIES} 次）"

    items = []
    for art in data.get("articles", []):
        title = (art.get("title") or "").strip()
        domain = (art.get("domain") or "").lower()
        if not title or not domain:
            continue
        # 白名單過濾 —— GDELT 連內容農場都收，不過濾會嚴重稀釋品質
        if GDELT_ALLOWED_DOMAINS and not any(
            domain == d or domain.endswith("." + d) for d in GDELT_ALLOWED_DOMAINS
        ):
            continue
        items.append({
            "source": "GDELT",
            "publisher": domain,
            "title": title,
            "summary": "",
            "score": 0.0,             # 稍後由 score_headlines() 統一評分
            "sentiment_engine": "pending",
            "url": art.get("url", ""),
            "published": _gdelt_published(art.get("seendate")),
        })
    return items, None


def fetch_gdelt_headlines() -> list[dict]:
    """平行查詢 GDELT 各主題。"""
    if not GDELT_ENABLED:
        return []

    print(f"\n  🌐 GDELT 已啟用（免 API key，回溯 {GDELT_TIMESPAN}，"
          f"timeout={GDELT_TIMEOUT}s）")
    all_items: list[dict] = []
    with ThreadPoolExecutor(max_workers=max(1, GDELT_WORKERS)) as pool:
        for query, (items, err) in zip(
            GDELT_QUERIES, pool.map(_gdelt_search, GDELT_QUERIES)
        ):
            label = re.sub(r"\s*sourcelang:eng\s*", "", query)[:38]
            if err:
                print(f"  ⚠️  GDELT「{label}」失敗 — {err}")
            else:
                print(f"  ✅ GDELT「{label:<39}」{len(items):>3} 則（已過濾來源）")
            all_items.extend(items)
    return all_items


def _bigdata_search(query: str) -> tuple[list[dict], float, str | None]:
    """
    向 Bigdata.com 查一個主題。
    回傳 (項目清單, 消耗的 query units, 錯誤訊息)。
    """
    now = datetime.datetime.now(datetime.timezone.utc)
    start = now - datetime.timedelta(hours=BIGDATA_LOOKBACK_HOURS)
    body = {
        "search_mode": BIGDATA_SEARCH_MODE,
        "query": {
            "text": query,
            "filters": {
                "timestamp": {
                    "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "end": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                },
                "document_type": {
                    "mode": "INCLUDE",
                    "values": [{"type": "NEWS", "subtypes": []}],
                },
            },
        },
        "max_chunks": BIGDATA_MAX_CHUNKS,
        "ranking_params": {"reranker": {"enabled": True, "threshold": 0.2}},
    }
    try:
        r = requests.post(
            BIGDATA_URL,
            json=body,
            headers={"X-API-KEY": BIGDATA_API_KEY,
                     "Content-Type": "application/json"},
            timeout=REQUEST_TIMEOUT * 3,   # smart 模式較慢
        )
        r.raise_for_status()
        data = r.json()
    except Exception as exc:
        detail = ""
        if isinstance(exc, requests.HTTPError) and exc.response is not None:
            detail = f" — {exc.response.text[:160]}"
        return [], 0.0, f"{type(exc).__name__}: {exc}{detail}"

    items = []
    for doc in data.get("results", []):
        title = (doc.get("headline") or "").strip()
        if not title:
            continue
        chunks = doc.get("chunks") or []
        texts = [c.get("text", "") for c in chunks if c.get("text")]
        summary = re.sub(r"\s+", " ", " ".join(texts)).strip()[:200]

        # RavenPack 的情緒分數，與 VADER compound 同為 -1..1
        sents = [c["sentiment"] for c in chunks
                 if isinstance(c.get("sentiment"), (int, float))]
        if sents:
            score = sum(sents) / len(sents)
            engine = "bigdata"
        else:
            blob = f"{title}. {summary}" if summary else title
            score = _analyzer.polarity_scores(blob)["compound"]
            engine = "vader"

        items.append({
            "source": "Bigdata.com",
            "publisher": (doc.get("source") or {}).get("name", ""),
            "title": title,
            "summary": summary,
            "score": round(float(score), 4),
            "sentiment_engine": engine,
            "url": doc.get("url", ""),
            "published": _iso_published(doc.get("timestamp")),
        })

    units = float((data.get("usage") or {}).get("api_query_units", 0.0))
    return items, units, None


def fetch_bigdata_headlines() -> list[dict]:
    """平行查詢 Bigdata.com 各主題。未設定 API key 時回傳空清單。"""
    if not BIGDATA_API_KEY:
        return []

    print(f"\n  🧬 Bigdata.com 已啟用（search_mode={BIGDATA_SEARCH_MODE}，"
          f"回溯 {BIGDATA_LOOKBACK_HOURS}h）")
    all_items: list[dict] = []
    total_units = 0.0
    with ThreadPoolExecutor(max_workers=min(4, len(BIGDATA_QUERIES))) as pool:
        for query, (items, units, err) in zip(
            BIGDATA_QUERIES, pool.map(_bigdata_search, BIGDATA_QUERIES)
        ):
            label = query[:38] + ("…" if len(query) > 38 else "")
            if err:
                print(f"  ⚠️  Bigdata「{label}」失敗 — {err}")
            else:
                print(f"  ✅ Bigdata「{label:<39}」{len(items):>3} 則")
                total_units += units
            all_items.extend(items)

    if total_items := len(all_items):
        graded = sum(1 for i in all_items if i["sentiment_engine"] == "bigdata")
        print(f"  📊 Bigdata 共 {total_items} 則，其中 {graded} 則帶 RavenPack "
              f"情緒分數 ｜ 本次消耗 {total_units:.2f} query units")
    return all_items


def _normalize(title: str) -> str:
    """去重用的正規化標題。"""
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def fetch_all_headlines() -> list[dict]:
    """平行抓取所有 RSS 來源，去重後回傳。每個來源的結果都會回報。"""
    all_items: list[dict] = []
    with ThreadPoolExecutor(max_workers=len(RSS_FEEDS)) as pool:
        results = pool.map(
            lambda kv: _fetch_one_feed(*kv), RSS_FEEDS.items()
        )
        for source, items, err in results:
            if err and err.startswith("__skipped__"):
                n = err.removeprefix("__skipped__")
                print(f"  ✅ {source:<16} {len(items):>3} 則"
                      f"（濾掉 {n} 則常青內容）")
            elif err:
                print(f"  ⚠️  {source:<16} 失敗 — {err}")
            else:
                print(f"  ✅ {source:<16} {len(items):>3} 則")
            all_items.extend(items)

    # GDELT（免費）與 Bigdata.com（選用）— 去重時 Bigdata 優先
    all_items.extend(fetch_gdelt_headlines())
    all_items.extend(fetch_bigdata_headlines())

    # 去重：同一則新聞常被多家轉載，不去重會灌水熱度。
    # 重複時保留 Bigdata 版本，因為它帶 RavenPack 專業情緒分數。
    best: dict[str, dict] = {}
    order: list[str] = []
    for item in all_items:
        key = _normalize(item["title"])
        if not key:
            continue
        if key not in best:
            best[key] = item
            order.append(key)
        elif (item.get("sentiment_engine") == "bigdata"
              and best[key].get("sentiment_engine") != "bigdata"):
            best[key] = item

    deduped = [best[k] for k in order]
    dropped = len(all_items) - len(deduped)
    if dropped:
        print(f"  🧹 去除 {dropped} 則重複標題")
    return deduped


def fetch_fear_greed() -> dict:
    """
    抓 CNN 股市恐慌貪婪指數（非官方端點，需瀏覽器 UA）。
    失敗時回傳 N/A，不會拿加密貨幣指數魚目混珠。
    """
    url = "https://production.dataviz.cnn.io/index/fearandgreed/graphdata"
    try:
        r = requests.get(
            url,
            timeout=REQUEST_TIMEOUT,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        r.raise_for_status()
        node = r.json()["fear_and_greed"]
        value = int(round(float(node["score"])))
        label = str(node.get("rating", "")).title()
        return {"value": value, "label": label, "emoji": _fg_emoji(value),
                "market": "US Stocks (CNN)"}
    except Exception as exc:
        print(f"  ⚠️  CNN 恐慌貪婪指數抓取失敗 — {type(exc).__name__}: {exc}")
        return {"value": None, "label": "N/A", "emoji": "⚠️ 無法取得",
                "market": "US Stocks (CNN)"}


def fetch_fear_greed_crypto() -> dict:
    """加密貨幣恐慌貪婪指數（alternative.me）— 這是 BTC 情緒，不等於股市。"""
    url = "https://api.alternative.me/fng/?limit=1"
    try:
        r = requests.get(url, timeout=REQUEST_TIMEOUT,
                         headers={"User-Agent": "ETF-Market-Buzz/1.0"})
        r.raise_for_status()
        data = r.json()["data"][0]
        value = int(data["value"])
        return {"value": value, "label": data["value_classification"],
                "emoji": _fg_emoji(value), "market": "Crypto (alternative.me)"}
    except Exception:
        return {"value": None, "label": "N/A", "emoji": "⚠️ 無法取得",
                "market": "Crypto (alternative.me)"}


def _fg_emoji(value: int) -> str:
    if value >= 75:
        return "🤑 極度貪婪"
    if value >= 55:
        return "😊 貪婪"
    if value >= 45:
        return "😐 中性"
    if value >= 25:
        return "😟 恐慌"
    return "🫨 極度恐慌"


# ============================================================
# 情緒評分 — FinBERT 優先，VADER 保底
# ============================================================
_finbert_pipe = None
_finbert_failed = False


def _get_finbert():
    """延遲載入 FinBERT。載不起來就回 None，由呼叫端退回 VADER。"""
    global _finbert_pipe, _finbert_failed
    if _finbert_pipe is not None or _finbert_failed:
        return _finbert_pipe
    try:
        from transformers import pipeline
        print(f"  🧠 載入 FinBERT（{FINBERT_MODEL}）… 首次執行需下載約 440MB")
        _finbert_pipe = pipeline(
            "text-classification",
            model=FINBERT_MODEL,
            top_k=None,
            truncation=True,
            max_length=512,
        )
        print("  🧠 FinBERT 就緒")
    except ImportError:
        if SENTIMENT_ENGINE == "finbert":
            print("  ⚠️  BUZZ_SENTIMENT=finbert 但未安裝 transformers"
                  "（pip install transformers torch），退回 VADER")
        _finbert_failed = True
    except Exception as exc:
        print(f"  ⚠️  FinBERT 載入失敗，退回 VADER — {type(exc).__name__}: {exc}")
        _finbert_failed = True
    return _finbert_pipe


def _finbert_scores(texts: list[str]) -> list[float] | None:
    """
    回傳 -1..1 的分數，與 VADER compound 同尺度。
    FinBERT 輸出 positive/negative/neutral 機率，取 P(pos) - P(neg)。
    """
    pipe = _get_finbert()
    if pipe is None:
        return None
    try:
        raw = pipe(texts, batch_size=FINBERT_BATCH)
    except Exception as exc:
        print(f"  ⚠️  FinBERT 推論失敗，退回 VADER — {type(exc).__name__}: {exc}")
        return None

    out = []
    for entry in raw:
        probs = {d["label"].lower(): float(d["score"]) for d in entry}
        out.append(round(probs.get("positive", 0.0) - probs.get("negative", 0.0), 4))
    return out


def score_headlines(headlines: list[dict]) -> None:
    """
    統一評分。優先順序：
      1. Bigdata/RavenPack 已有分數 → 保留（專業金融模型）
      2. FinBERT（本地，財經專用）
      3. VADER + 金融詞彙補強（保底）
    """
    todo = [h for h in headlines if h.get("sentiment_engine") != "bigdata"]
    if not todo:
        return

    texts = [
        f"{h['title']}. {h['summary']}" if h["summary"] else h["title"]
        for h in todo
    ]

    if SENTIMENT_ENGINE in ("auto", "finbert"):
        scores = _finbert_scores(texts)
        if scores is not None:
            for item, score in zip(todo, scores):
                item["score"] = score
                item["sentiment_engine"] = "finbert"
            print(f"  🧠 FinBERT 評分 {len(todo)} 則")
            return

    for item, text in zip(todo, texts):
        item["score"] = round(_analyzer.polarity_scores(text)["compound"], 4)
        item["sentiment_engine"] = "vader"
    print(f"  📊 VADER 評分 {len(todo)} 則")


# ============================================================
# 翻譯 — 三層保險：磁碟快取 → 免依賴端點 → deep-translator
#
# 為什麼不用 googletrans：
#   googletrans 4.0.2 起 translate() 改為 async coroutine，
#   舊寫法 translator.translate(x).text 會拋 AttributeError。
#   若被裸 except 吃掉，翻譯等於從未生效而你不會發現。
# ============================================================
TRANSLATE_CACHE_PATH = BASE_DIR / "data" / "translation-cache.json"
TRANSLATE_TARGET = os.getenv("BUZZ_TRANSLATE_LANG", "zh-TW")
TRANSLATE_WORKERS = 6
TRANSLATE_CACHE_MAX = 5000     # 超過就丟掉最舊的，避免無限長大

# OpenRouter 翻譯備援 —— Google 免費端點會封鎖資料中心 IP，
# 在 GitHub Actions runner 上必定失敗。有 OPENROUTER_API_KEY 時改走這條。
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
TRANSLATE_MODEL = os.getenv(
    "BUZZ_TRANSLATE_MODEL",
    os.getenv("FINGPT_MODEL", "openai/gpt-4o-mini"),
)
TRANSLATE_BATCH = int(os.getenv("BUZZ_TRANSLATE_BATCH", "25"))
LANG_NAMES = {"zh-TW": "Traditional Chinese (Taiwan)",
              "zh-CN": "Simplified Chinese", "ja": "Japanese", "ko": "Korean"}

_translation_cache: dict[str, str] = {}


def _load_translation_cache() -> None:
    """載入磁碟快取。每天新聞多有重複，命中率通常很高。"""
    if not TRANSLATE_CACHE_PATH.exists():
        return
    try:
        data = json.loads(TRANSLATE_CACHE_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            _translation_cache.update(
                {k: v for k, v in data.items() if isinstance(v, str)}
            )
    except Exception as exc:
        print(f"  ⚠️  翻譯快取讀取失敗（將重建）— {type(exc).__name__}: {exc}")


def _save_translation_cache() -> None:
    try:
        items = [(k, v) for k, v in _translation_cache.items() if v]
        if len(items) > TRANSLATE_CACHE_MAX:
            items = items[-TRANSLATE_CACHE_MAX:]
        TRANSLATE_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        TRANSLATE_CACHE_PATH.write_text(
            json.dumps(dict(items), ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8",
        )
    except Exception as exc:
        print(f"  ⚠️  翻譯快取寫入失敗 — {type(exc).__name__}: {exc}")


def _translate_via_endpoint(text: str) -> str:
    """
    免依賴翻譯：直接打 Google 免費端點（deep-translator / googletrans
    底層包的就是這個）。只需要 requests，不必額外安裝套件。
    """
    resp = requests.get(
        "https://translate.googleapis.com/translate_a/single",
        params={"client": "gtx", "sl": "auto", "tl": TRANSLATE_TARGET,
                "dt": "t", "q": text},
        headers={"User-Agent": USER_AGENT},
        timeout=REQUEST_TIMEOUT,
    )
    resp.raise_for_status()
    payload = resp.json()
    # 回傳格式：[[["譯文片段","原文片段",...], ...], ...]
    return "".join(seg[0] for seg in payload[0] if seg and seg[0]).strip()


def _translate_via_openrouter(pending: list[str]) -> dict[str, str]:
    """
    用 OpenRouter 批次翻譯。CI 環境的主力方案。
    以編號清單送出、編號清單收回，避免模型自由發揮打亂對應。
    77 則標題用 gpt-4o-mini 約 $0.005，可忽略。
    """
    if not OPENROUTER_API_KEY:
        return {}

    lang = LANG_NAMES.get(TRANSLATE_TARGET, TRANSLATE_TARGET)
    out: dict[str, str] = {}

    for i in range(0, len(pending), TRANSLATE_BATCH):
        batch = pending[i:i + TRANSLATE_BATCH]
        numbered = "\n".join(f"{n}. {t}" for n, t in enumerate(batch, 1))
        prompt = (
            f"Translate each numbered financial news headline into {lang}.\n"
            f"Rules:\n"
            f"- Output exactly {len(batch)} lines, same numbering, same order.\n"
            f"- Format each line as: <number>. <translation>\n"
            f"- Keep ticker symbols, company names and numbers as-is.\n"
            f"- No commentary, no blank lines, no markdown.\n\n"
            f"{numbered}"
        )
        try:
            r = requests.post(
                OPENROUTER_URL,
                headers={
                    "Authorization": f"Bearer {OPENROUTER_API_KEY}",
                    "Content-Type": "application/json",
                    "HTTP-Referer": os.getenv("FINGPT_SITE_URL", ""),
                    "X-Title": os.getenv("FINGPT_APP_NAME", "market-buzz"),
                },
                json={
                    "model": TRANSLATE_MODEL,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0,
                },
                timeout=90,
            )
            r.raise_for_status()
            content = r.json()["choices"][0]["message"]["content"]
        except Exception as exc:
            print(f"  ⚠️  OpenRouter 翻譯批次失敗 — {type(exc).__name__}: {exc}")
            continue

        # 依編號回填，模型漏行或多行都不會錯位
        for line in content.splitlines():
            m = re.match(r"\s*(\d{1,3})[.、)]\s*(.+)", line)
            if not m:
                continue
            idx = int(m.group(1)) - 1
            if 0 <= idx < len(batch):
                out[batch[idx]] = m.group(2).strip()

    return out


def _translate_via_deep_translator(pending: list[str]) -> dict[str, str]:
    """備援：若環境有裝 deep-translator，用它的批次介面。"""
    from deep_translator import GoogleTranslator   # 可能 ImportError，由呼叫端接
    translator = GoogleTranslator(source="auto", target=TRANSLATE_TARGET)
    out: dict[str, str] = {}
    for i in range(0, len(pending), 20):
        batch = pending[i:i + 20]
        for src, dst in zip(batch, translator.translate_batch(batch)):
            out[src] = (dst or "").strip()
    return out


def translate_titles(headlines: list[dict]) -> None:
    """就地為每則標題加上 title_zh。任何失敗都會明確印出，不靜默跳過。"""
    for item in headlines:
        item.setdefault("title_zh", "")

    if not TRANSLATE_ENABLED:
        print("  🌐 翻譯已停用（BUZZ_TRANSLATE=0）")
        return

    _load_translation_cache()

    # 去重：同一標題只翻一次，兩個輸出區塊共用結果
    pending = sorted({
        h["title"] for h in headlines
        if not _translation_cache.get(h["title"])
    })
    cached = len({h["title"] for h in headlines}) - len(pending)
    if cached:
        print(f"  💾 翻譯快取命中 {cached} 則")

    if not pending:
        _apply_translations(headlines)
        return

    # --- 第一層：免依賴端點，平行處理 ---
    failures: list[str] = []
    with ThreadPoolExecutor(max_workers=TRANSLATE_WORKERS) as pool:
        for src, result in zip(pending, pool.map(_safe_translate, pending)):
            if result:
                _translation_cache[src] = result
            else:
                failures.append(src)

    # --- 第二層：OpenRouter（CI 環境的主力，Google 端點會封鎖機房 IP）---
    if failures:
        if OPENROUTER_API_KEY:
            print(f"  ⚠️  免依賴端點失敗 {len(failures)} 則"
                  f"（機房 IP 常被 Google 擋），改用 OpenRouter…")
            for src, dst in _translate_via_openrouter(failures).items():
                if dst:
                    _translation_cache[src] = dst
            failures = [s for s in failures if not _translation_cache.get(s)]
        elif len(failures) == len(pending):
            print("  ⚠️  免依賴端點全數失敗，且未設 OPENROUTER_API_KEY")

    # --- 第三層：deep-translator ---
    if failures and len(failures) == len(pending):
        print(f"  ⚠️  改試 deep-translator（{len(failures)} 則）…")
        try:
            for src, dst in _translate_via_deep_translator(failures).items():
                if dst:
                    _translation_cache[src] = dst
            failures = [s for s in failures if not _translation_cache.get(s)]
        except ImportError:
            print("  ⚠️  未安裝 deep-translator，備援不可用"
                  "（pip install deep-translator）")
        except Exception as exc:
            print(f"  ⚠️  deep-translator 也失敗 — {type(exc).__name__}: {exc}")

    done = len(pending) - len(failures)
    if failures:
        print(f"  🌐 翻譯 {done}/{len(pending)} 則成功，"
              f"{len(failures)} 則失敗（該則僅顯示英文原文）")
    else:
        print(f"  🌐 翻譯完成 {done}/{len(pending)} 則")

    _save_translation_cache()
    _apply_translations(headlines)


def _safe_translate(text: str) -> str:
    """單則翻譯，失敗回空字串（給 ThreadPoolExecutor.map 用）。"""
    try:
        return _translate_via_endpoint(text)
    except Exception:
        return ""


def _apply_translations(headlines: list[dict]) -> None:
    for item in headlines:
        item["title_zh"] = _translation_cache.get(item["title"], "")


def display_title(item: dict) -> str:
    """輸出用標題，含中譯；跳脫 Markdown 表格分隔符。"""
    zh = item.get("title_zh")
    text = f"{item['title']} / {zh}" if zh else item["title"]
    return text.replace("|", "\\|")


# ============================================================
# 分析邏輯
# ============================================================
def classify_topics(headlines: list[dict]) -> dict:
    """
    依主題關鍵字分類。比對只做一次，結果連同命中的標題一起存進 items，
    輸出階段直接取用，不再重算。
    """
    topic_data = {
        t: {"count": 0, "scores": [], "items": []} for t in TOPIC_KEYWORDS
    }

    for item in headlines:
        text = (item["title"] + " " + item["summary"]).lower()
        for topic, pattern in TOPIC_PATTERNS.items():
            if pattern.search(text):
                bucket = topic_data[topic]
                bucket["count"] += 1
                bucket["scores"].append(item["score"])
                bucket["items"].append(item)

    result = {}
    for topic, data in topic_data.items():
        if data["count"] == 0:
            continue
        avg = sum(data["scores"]) / len(data["scores"])
        if avg > 0.05:
            sentiment = "😊 偏多"
        elif avg < -0.05:
            sentiment = "😟 偏空"
        else:
            sentiment = "😐 中性"
        top = sorted(data["items"], key=lambda x: abs(x["score"]), reverse=True)
        result[topic] = {
            "count": data["count"],
            "avg_score": round(avg, 3),
            "sentiment": sentiment,
            "top_titles": [i["title"] for i in top[:2]],
            "items": sorted(data["items"], key=lambda x: x["score"], reverse=True),
        }
    return dict(sorted(result.items(), key=lambda x: -x[1]["count"]))


def extract_hot_tickers(headlines: list[dict]) -> list[tuple]:
    """
    萃取熱門代號。不做 .upper()，保留大小寫資訊：
      - $TSLA 這種 cashtag 一律採用
      - 全大寫且在明確清單中者採用
      - ARM / MS / GS 這類同時是普通英文字的，需公司全名佐證
    """
    counter: Counter = Counter()
    for item in headlines:
        raw = item["title"]
        lower = raw.lower()
        found: set[str] = set()

        for m in CASHTAG_RE.findall(raw):
            sym = m.upper()
            if sym in UNAMBIGUOUS_TICKERS or sym in AMBIGUOUS_TICKERS:
                found.add(sym)

        for w in UPPER_RE.findall(raw):   # 原文比對，非 .upper()
            if w in UNAMBIGUOUS_TICKERS:
                found.add(w)

        for name, sym in NAME_TO_TICKER.items():
            if name in lower:
                found.add(sym)

        counter.update(found)             # 同標題同代號只計一次
    return counter.most_common(10)


def heat_bar(count: int, max_count: int) -> str:
    ratio = count / max(max_count, 1)
    if ratio >= 0.7:
        return "🔥🔥🔥"
    if ratio >= 0.4:
        return "🔥🔥"
    if ratio >= 0.15:
        return "🔥"
    return "·"


def _sign(score: float) -> str:
    return "📈" if score > 0.05 else ("📉" if score < -0.05 else "➖")


def _source_label(item: dict) -> str:
    """來源標籤。Bigdata 項目附上實際發稿媒體，並標記 🧬 表示專業情緒分數。"""
    src = item["source"]
    pub = item.get("publisher")
    if src in ("Bigdata.com", "GDELT") and pub:
        src = f"{'Bigdata' if src == 'Bigdata.com' else 'GDELT'} · {pub}"
    mark = {"bigdata": " 🧬", "finbert": " 🧠"}.get(item.get("sentiment_engine"), "")
    return (src + mark).replace("|", "\\|")


def _headline_line(item: dict, with_source: bool = True) -> str:
    title = display_title(item)
    url = item.get("url")
    if url:
        title = f"[{title}]({url})"
    prefix = f"**[{_source_label(item)}]** " if with_source else ""
    pub = item.get("published")
    stamp = f"（{pub.strftime('%m-%d %H:%M')}）" if pub else ""
    return f"- {_sign(item['score'])} {prefix}{title}{stamp}"


# ============================================================
# 報告輸出
# ============================================================
def write_market_buzz(
    topics: dict,
    fear_greed: dict,
    fear_greed_crypto: dict,
    hot_tickers: list[tuple],
    headlines: list[dict],
    total_count: int,
    fingpt_brief: str | None = None,
) -> None:
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    max_count = max((v["count"] for v in topics.values()), default=1)
    engine = fingpt_mode()
    counts = Counter(h.get("sentiment_engine", "vader") for h in headlines)
    labels = {
        "bigdata": "RavenPack／Bigdata.com",
        "finbert": "FinBERT（本地金融模型）",
        "vader": "VADER + 金融詞彙補強",
    }
    parts = [f"{labels[k]}（{counts[k]} 則）" for k in
             ("bigdata", "finbert", "vader") if counts.get(k)]
    if engine not in ("", "off", "0", "false", "vader"):
        parts.append(f"FinGPT（FINGPT_MODE={engine}）")
    sentiment_note = " ＋ ".join(parts) if parts else "無"
    if not counts.get("finbert") and not counts.get("bigdata"):
        sentiment_note += ("。安裝 transformers 可自動改用 FinBERT，"
                           "財經文本準確度遠高於 VADER")

    lines = [
        "# 📰 每日市場討論表",
        f"更新時間：{now} ｜ 共抓取 {total_count} 條標題（已去重）",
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
        if data["top_titles"]:
            t = data["top_titles"][0].replace("|", "\\|")
            top_title = (t[:55] + "…") if len(t) > 55 else t
        else:
            top_title = "—"
        lines.append(
            f"| {topic} | {heat} | {data['count']} | {data['sentiment']} | {top_title} |"
        )

    lines += [
        "",
        "> **💡 指標定義說明：**",
        "> * **熱度 (🔥)**：根據當日新聞出現頻率加權計算 (🔥 ≥15%, 🔥🔥 ≥40%, 🔥🔥🔥 ≥70%)。",
        "> * **則數**：該主題相關的新聞報導總篇數（同一則新聞跨來源已去重）。",
        f"> * **市場情緒**：{sentiment_note}；平均得分 >0.05 為偏多，< -0.05 為偏空。",
        "> * **評分標記**：🧬 RavenPack ｜ 🧠 FinBERT ｜ 無標記為 VADER。"
        "前兩者為金融專用模型，可信度高於通用 NLP。",
        "",
    ]
    lines += format_brief_section(fingpt_brief, engine if engine != "off" else "—")

    # ---- Fear & Greed ----
    lines += [
        "",
        "---",
        "",
        "## 😱 恐慌貪婪指數（Fear & Greed Index）",
        "",
        "| 市場 | 指數 | 狀態 |",
        "|------|:----:|------|",
    ]
    for fg in (fear_greed, fear_greed_crypto):
        val = f"{fg['value']} / 100" if fg["value"] is not None else "N/A"
        lines.append(f"| {fg['market']} | **{val}** | {fg['emoji']} {fg['label']} |")
    lines += [
        "",
        "> 0–24 極度恐慌 ／ 25–44 恐慌 ／ 45–55 中性 ／ 56–74 貪婪 ／ 75–100 極度貪婪",
        "> ⚠️ 兩者衡量不同市場，請勿互相代用。股市判斷請看 CNN 那一列。",
        "",
    ]

    # ---- Hot tickers ----
    if hot_tickers:
        lines += [
            "---",
            "",
            "## 🏆 今日標題最常提到的股票",
            "",
            "| 排名 | 代號 | 出現則數 |",
            "|:----:|------|:-------:|",
        ]
        for i, (ticker, count) in enumerate(hot_tickers, 1):
            lines.append(f"| {i} | **{ticker}** | {count} |")
        lines.append("")

    # ---- 依主題 ----
    lines += ["---", "", "## 🗂️ 今日新聞標題（依主題分類）", ""]
    for topic, data in topics.items():
        lines.append(f"### {topic} {data['sentiment']} ({data['count']} 則)")
        for item in data["items"]:     # 已在 classify_topics 排序，不重算
            lines.append(_headline_line(item, with_source=True))
        lines.append("")

    # ---- 依來源 ----
    lines += ["---", "", "## 📋 所有標題（依來源）", ""]
    by_source: dict[str, list] = {}
    for item in headlines:
        by_source.setdefault(item["source"], []).append(item)
    for source, items in by_source.items():
        lines.append(f"### {source} ({len(items)} 則)")
        for item in sorted(items, key=lambda x: x["score"], reverse=True):
            lines.append(_headline_line(item, with_source=False))
        lines.append("")

    lines += ["---", "*由 ETF 風險監測系統自動彙整，僅供參考。先看來源，再看結論。*", ""]

    MD_OUT.parent.mkdir(parents=True, exist_ok=True)
    MD_OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"📰 {MD_OUT} 已更新")


def _headlines_payload(headlines: list[dict], topics: dict) -> list[dict]:
    """每則標題附上所屬主題（一則可屬多個主題）與情緒分數。"""
    topic_of: dict[int, list[str]] = {}
    for name, d in topics.items():
        for item in d["items"]:
            topic_of.setdefault(id(item), []).append(name)
    out = []
    for h in headlines:
        out.append({
            "title": h["title"],
            "titleZh": h.get("title_zh") or "",
            "source": h["source"],
            "publisher": h.get("publisher") or "",
            "url": h.get("url") or "",
            "score": round(float(h.get("score", 0)), 3),
            "engine": h.get("sentiment_engine", "vader"),
            "published": h["published"].strftime("%m-%d %H:%M") if h.get("published") else "",
            "topics": topic_of.get(id(h), []),
        })
    return sorted(out, key=lambda x: abs(x["score"]), reverse=True)


def write_market_buzz_json(
    topics: dict,
    fear_greed: dict,
    fear_greed_crypto: dict,
    hot_tickers: list[tuple],
    headlines: list[dict],
    total_count: int,
    fingpt_brief: str | None = None,
    taiwan: dict | None = None,
) -> None:
    """輸出 market-buzz.json 供 Pages UI 讀取。"""
    engine = fingpt_mode()
    active = engine not in ("", "off", "0", "false", "vader")
    eng_counts = Counter(h.get("sentiment_engine", "vader") for h in headlines)
    bd_count = eng_counts.get("bigdata", 0)
    by_source = Counter(h["source"] for h in headlines)
    payload = {
        "version": 4,
        "updatedAt": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "headlineCount": total_count,
        "fingpt": {
            "engine": engine if active else "off",
            "available": bool(fingpt_brief),
            "brief": fingpt_brief,
            "hint": (
                None if fingpt_brief else
                "FinGPT 未產出：請在 GitHub Secrets 設定 OPENROUTER_API_KEY，"
                "或本地 export FINGPT_MODE=openrouter"
            ),
        },
        "bigdata": {
            "enabled": bool(BIGDATA_API_KEY),
            "scoredHeadlines": bd_count,
            "searchMode": BIGDATA_SEARCH_MODE if BIGDATA_API_KEY else None,
            "hint": (
                None if BIGDATA_API_KEY else
                "設定 BIGDATA_API_KEY 可加入 Bigdata.com 來源並取得 "
                "RavenPack 金融情緒分數（https://platform.bigdata.com/api-keys）"
            ),
        },
        "gdelt": {
            "enabled": GDELT_ENABLED,
            "timespan": GDELT_TIMESPAN if GDELT_ENABLED else None,
            "headlines": by_source.get("GDELT", 0),
        },
        "sentimentEngines": dict(eng_counts.most_common()),
        "sourceCounts": dict(by_source.most_common()),
        "fearGreed": fear_greed,               # 股市（CNN）— 與 v1 欄位相容
        "fearGreedCrypto": fear_greed_crypto,  # 加密貨幣（alternative.me）
        "topTopics": [
            {"name": name, "count": d["count"], "sentiment": d["sentiment"],
             "avgScore": d["avg_score"]}
            for name, d in list(topics.items())[:8]
        ],
        "hotTickers": [{"symbol": t, "count": c} for t, c in hot_tickers[:10]],
        # v4：逐則標題，供網頁版報告做篩選與排序
        "headlines": _headlines_payload(headlines, topics),
        # 台灣市場分頁（鉅亨網 + Yahoo 奇摩股市，見 tw_news.py）
        "taiwan": taiwan or {},
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    for path in JSON_OUTS:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    print("📰 market-buzz.json 已更新")


def print_buzz_summary(
    topics: dict, fear_greed: dict, fear_greed_crypto: dict,
    hot_tickers: list[tuple],
) -> None:
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    sep = "=" * 60
    print(f"\n{sep}")
    print(f"  每日市場討論表  {now}")
    print(sep)

    for fg in (fear_greed, fear_greed_crypto):
        if fg["value"] is not None:
            print(f"\n  {fg['market']:<28} {fg['emoji']}  {fg['value']}/100")
        else:
            print(f"\n  {fg['market']:<28} 無法取得")

    print("\n  ─ 今日熱門主題 ──────────────────────")
    max_c = max((v["count"] for v in topics.values()), default=1)
    for topic, data in list(topics.items())[:6]:
        print(f"  {heat_bar(data['count'], max_c)} {topic:<16} "
              f"{data['count']:>3}則  {data['sentiment']}")

    if hot_tickers:
        print("\n  ─ 最常提到的股票 ────────────────────")
        print("  " + "  ".join(f"{t}({c})" for t, c in hot_tickers[:5]))
    print(f"\n{sep}\n")


# ============================================================
# 新聞情緒存檔（日期選擇＋週末本週摘要）
#   每次跑完：market-buzz-YYYY-MM-DD.json/.md 備份＋索引重建（最近 90 天）。
#   台北時間週六／週日：再讀本週一～五的備份，寫 weekly-news-summary.json。
#   失敗不影響今日報告（呼叫端 try/except）。檔案都在 docs/reports/，
#   report-pipeline.yml 的 `git add docs/reports/` 會自動把它們 commit 上去。
# ============================================================
def taipei_now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))


def archive_market_buzz() -> None:
    reports = REPORTS_DIR
    reports.mkdir(parents=True, exist_ok=True)
    today = taipei_now().date()
    day = today.isoformat()
    src_json = reports / "market-buzz.json"
    if src_json.exists():
        (reports / f"market-buzz-{day}.json").write_text(
            src_json.read_text(encoding="utf-8"), encoding="utf-8")
    if MD_OUT.exists():
        (reports / f"market-buzz-{day}.md").write_text(
            MD_OUT.read_text(encoding="utf-8"), encoding="utf-8")
    # 索引：掃描目錄自癒；只留最近 90 天
    pat = re.compile(r"^market-buzz-(\d{4}-\d{2}-\d{2})\.(json|md)$")
    dates = sorted({m.group(1) for f in reports.iterdir() if (m := pat.match(f.name))})
    cutoff = (today - datetime.timedelta(days=ARCHIVE_KEEP_DAYS)).isoformat()
    for d in [d for d in dates if d < cutoff]:
        for ext in ("json", "md"):
            old = reports / f"market-buzz-{d}.{ext}"
            if old.exists():
                old.unlink()
    dates = [d for d in dates if d >= cutoff]
    index = {"latest": dates[-1] if dates else day, "dates": dates,
             "updatedAt": taipei_now().strftime("%Y-%m-%d %H:%M:%S")}
    (reports / "market-buzz-index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"🗄️ 新聞存檔：{day}（共 {len(dates)} 天）")
    if today.weekday() in (5, 6):  # 週六／週日才做本週摘要
        try:
            from weekly_news import build_from_reports_dir, week_monday_friday
            monday, friday = week_monday_friday(today)
            summary = build_from_reports_dir(reports, monday, friday)
            if summary is None:
                print("📅 本週摘要：存檔不足 2 天，略過")
            else:
                (reports / "weekly-news-summary.json").write_text(
                    json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                print(f"📅 本週摘要：{summary['weekLabel']}（{len(summary['days'])} 天）")
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 本週摘要失敗（不影響今日報告）：{exc}")


# ============================================================
# 主程式
# ============================================================
def run_market_buzz() -> None:
    print("正在抓取市場討論資料，請稍候...\n")
    headlines = fetch_all_headlines()
    if not headlines:
        print("\n❌ 所有 RSS 來源都失敗，中止。請檢查網路或來源網址。")
        return

    print()
    score_headlines(headlines)          # FinBERT / VADER，Bigdata 分數保留

    mode = fingpt_mode()
    if mode not in ("", "off", "0", "false", "vader"):
        print(f"  🧠 FinGPT 橋接啟用：FINGPT_MODE={mode}")
        headlines = enrich_headlines(headlines)

    translate_titles(headlines)

    fear_greed = fetch_fear_greed()
    fear_greed_crypto = fetch_fear_greed_crypto()
    topics = classify_topics(headlines)
    hot_tickers = extract_hot_tickers(headlines)
    brief = generate_daily_brief(topics, fear_greed, hot_tickers, headlines)

    print_buzz_summary(topics, fear_greed, fear_greed_crypto, hot_tickers)
    write_market_buzz(topics, fear_greed, fear_greed_crypto, hot_tickers,
                      headlines, len(headlines), fingpt_brief=brief)

    # 台股：獨立抓取與評分，失敗不影響美股報告
    taiwan = {}
    try:
        import tw_news
        print("\n🇹🇼 抓取台股新聞（鉅亨網、Yahoo 奇摩股市）…")
        taiwan = tw_news.build()
        print(f"  🇹🇼 {taiwan['headlineCount']} 則，情緒引擎：{taiwan['sentimentEngine']}"
              + (f"；錯誤：{taiwan['errors']}" if taiwan["errors"] else ""))
        extra = tw_news.markdown(taiwan)
        if extra:
            MD_OUT.write_text(MD_OUT.read_text(encoding="utf-8") + "\n".join(extra) + "\n", encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ 台股新聞失敗，略過：{exc}")

    write_market_buzz_json(topics, fear_greed, fear_greed_crypto, hot_tickers,
                           headlines, len(headlines), fingpt_brief=brief, taiwan=taiwan)

    # 新聞情緒存檔：每日 dated 備份＋索引；週末加做本週摘要
    try:
        archive_market_buzz()
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ 新聞存檔失敗（不影響今日報告）：{exc}")


if __name__ == "__main__":
    run_market_buzz()
