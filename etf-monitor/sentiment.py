# ============================================================
# sentiment.py — 情緒分析師
# 整合新聞、StockTwits、Reddit → 單一情緒讀數
# 不需要任何 API Key
# ============================================================

import requests
import yfinance as yf
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

_analyzer = SentimentIntensityAnalyzer()

# ------------------------------------------------------------------
# 各來源權重（加總為 1.0；第 4 步起分母固定，不再因缺資料自動正規化）
# ------------------------------------------------------------------
WEIGHT_NEWS       = 0.4   # yfinance 新聞標題
WEIGHT_STOCKTWITS = 0.4   # StockTwits 多空標籤
WEIGHT_REDDIT     = 0.2   # Reddit 討論標題

# 情緒分數門檻（VADER compound 範圍 -1 ~ +1）
SENTIMENT_BULL_THRESHOLD = 0.05   # > 此值 → 正面偏多
SENTIMENT_BEAR_THRESHOLD = -0.05  # < 此值 → 負面偏空

REQUEST_TIMEOUT = 6   # 秒，避免網路太慢卡住


# ============================================================
# 工具函式
# ============================================================

def _vader(text: str) -> float:
    return _analyzer.polarity_scores(text)["compound"]


def _clean_symbol(symbol: str) -> str:
    """移除交易所後綴，例如 0050.TW → 0050"""
    return symbol.split(".")[0]


def _score_to_label(score: float) -> str:
    if score > SENTIMENT_BULL_THRESHOLD:
        return "😊 正面偏多"
    elif score < SENTIMENT_BEAR_THRESHOLD:
        return "😟 負面偏空"
    else:
        return "😐 中性觀望"


# ============================================================
# 三個資料來源
# ============================================================

def fetch_news_sentiment(symbol: str) -> dict:
    """
    yfinance .news → 取最新 10 則標題 → VADER 評分
    台股 / 美股均適用
    """
    try:
        ticker = yf.Ticker(symbol)
        news_items = ticker.news or []
        scores, titles = [], []
        for item in news_items[:10]:
            # 相容新舊版 yfinance 格式
            title = (
                item.get("content", {}).get("title")
                or item.get("title")
                or ""
            )
            if title:
                s = _vader(title)
                scores.append(s)
                titles.append(title[:60])   # 截短方便顯示
        avg = sum(scores) / len(scores) if scores else 0.0
        return {"avg_score": round(avg, 3), "count": len(scores), "titles": titles}
    except Exception:
        return {"avg_score": 0.0, "count": 0, "titles": []}


def fetch_stocktwits_sentiment(symbol: str) -> dict:
    """
    StockTwits 公開 API（免認證）
    直接使用平台的 Bullish / Bearish 標籤計算多空比
    """
    clean = _clean_symbol(symbol)
    url = f"https://api.stocktwits.com/api/2/streams/symbol/{clean}.json"
    try:
        r = requests.get(url, timeout=REQUEST_TIMEOUT,
                         headers={"User-Agent": "ETF-Sentiment-Monitor/1.0"})
        if r.status_code != 200:
            return {"avg_score": 0.0, "count": 0, "bullish": 0, "bearish": 0}

        messages = r.json().get("messages", [])
        bull, bear = 0, 0
        vader_scores = []

        for m in messages:
            sent = (m.get("entities") or {}).get("sentiment") or {}
            label = sent.get("basic")
            if label == "Bullish":
                bull += 1
            elif label == "Bearish":
                bear += 1
            else:
                # 無標籤的訊息用 VADER 補充
                vader_scores.append(_vader(m.get("body", "")))

        labeled = bull + bear
        if labeled > 0:
            score = (bull - bear) / labeled          # -1 ~ +1
        elif vader_scores:
            score = sum(vader_scores) / len(vader_scores)
        else:
            score = 0.0

        return {
            "avg_score": round(score, 3),
            "count": len(messages),
            "bullish": bull,
            "bearish": bear,
        }
    except Exception:
        return {"avg_score": 0.0, "count": 0, "bullish": 0, "bearish": 0}


def fetch_reddit_sentiment(symbol: str) -> dict:
    """
    Reddit 公開 JSON 搜尋 API（免認證）
    搜尋 r/investing + r/wallstreetbets 近一週討論
    """
    clean = _clean_symbol(symbol)
    url = (
        f"https://www.reddit.com/search.json"
        f"?q={clean}+ETF&sort=new&limit=15&t=week"
    )
    try:
        r = requests.get(url, timeout=REQUEST_TIMEOUT,
                         headers={"User-Agent": "ETF-Sentiment-Monitor/1.0"})
        if r.status_code != 200:
            return {"avg_score": 0.0, "count": 0}

        posts = r.json().get("data", {}).get("children", [])
        scores = []
        for post in posts:
            title = post.get("data", {}).get("title", "")
            if title:
                scores.append(_vader(title))

        avg = sum(scores) / len(scores) if scores else 0.0
        return {"avg_score": round(avg, 3), "count": len(scores)}
    except Exception:
        return {"avg_score": 0.0, "count": 0}


# ============================================================
# 情緒彙總入口
# ============================================================

def calc_sentiment(symbol: str) -> dict:
    """
    彙總三個來源，加權平均後回傳情緒讀數

    回傳 dict:
      score   — 加權情緒分數 (-1 ~ +1)
      label   — 文字標籤（正面偏多 / 中性觀望 / 負面偏空）
      news    — 新聞來源細節
      twits   — StockTwits 細節
      reddit  — Reddit 細節
    """
    news   = fetch_news_sentiment(symbol)
    twits  = fetch_stocktwits_sentiment(symbol)
    reddit = fetch_reddit_sentiment(symbol)

    # 第 4 步草稿：分母固定為全部權重和，不再因來源缺資料而重新正規化。
    # 零樣本來源貢獻 0，但仍保留在 counts 裡，報告可標註樣本數。
    total_w = WEIGHT_NEWS + WEIGHT_STOCKTWITS + WEIGHT_REDDIT
    final = (
        news["avg_score"] * WEIGHT_NEWS
        + twits["avg_score"] * WEIGHT_STOCKTWITS
        + reddit["avg_score"] * WEIGHT_REDDIT
    ) / total_w if total_w else 0.0

    if news["count"] == 0 and twits["count"] == 0 and reddit["count"] == 0:
        label = "⚠️ 無資料"
    else:
        label = _score_to_label(final)

    return {
        "score":  round(final, 3),
        "label":  label,
        "counts": {"news": news["count"], "stocktwits": twits["count"], "reddit": reddit["count"]},
        "denominator": total_w,
        "news":   news,
        "twits":  twits,
        "reddit": reddit,
    }
