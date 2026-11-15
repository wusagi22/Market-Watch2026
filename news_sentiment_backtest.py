# ============================================================
# news_sentiment_backtest.py — 新聞情緒回測（台積電 2330）
#
# 兩階段：(1) 用 GDELT DOC 2.0 回填約 4.8 年英文新聞情緒序列；
#         (2) 回測情緒是否預測台積電前向報酬。
#
# 方法學與先前十一次驗證一致：同一價格資料集、同一基準口徑、
# 同一排列檢定（seed 19、10,000 次）、同一 n<10 可信門檻。
# 價格報酬（未還原收盤價），不含股息、不含交易成本。
#
# ---- 預先登記的設計（寫於實作之前，參數只取一組合理值）----
# 查詢（沿用 reuters_daily.py 的 TSMC／台灣半導體主題查詢，一字不改）：
#   (TSMC OR "Taiwan Semiconductor" OR Taiwan) sourcelang:eng
#   → 2026-11-15 實測修正為台積電本名／簡稱（見 QUERY 定義處註解與報告 §2.1）。
# 窗口：2021-11-01 → 2026-08-31（原預登記至 2026-11-13；
#   GDELT 最近索引 2026-09 起不完整／無法量測，2026-10／11 確認近乎空白，
#   故截斷於 2026-08-31，見報告 §2.2）。
# 來源白名單：沿用 market_buzz.py 的 GDELT_ALLOWED_DOMAINS（25 個媒體）。
# 分塊：按週（週一 00:00 UTC → 下週一 00:00 UTC），startdatetime/enddatetime。
#   單週原始回傳達 250 筆（maxrecords 上限）時拆半重查（深度上限 1，每週最多 3 次查詢）。
#   排序 datedesc。原始回傳筆數與上限命中次數全數記錄。
# 去重：標題正規化（小寫、非英數 → 空格，與 pipeline 的 _normalize 一致）
#   相同標題只計一次；URL 亦去重。跨媒體轉載的同一則新聞只計一次。
# 評分：LEXICON ONLY — VADER + market_buzz.py 的金融詞彙補強（一字不改），
#   只對標題評分（GDELT artlist 不回傳摘要；與 live pipeline 的 GDELT 項目一致）。
#   絕不用 FinBERT／LLM 做 5 年回填。
# 分類：score > 0.05 偏多、< -0.05 偏空、其餘中性（與 pipeline 相同門檻）。
# 日期：以 GDELT seendate 的 UTC 日期歸屬；非交易日（週末／假日）的新聞
#   併入下一個交易日的桶子（與 live pipeline 週末重收週五新聞的邏輯一致）。
#   每日序列以交易日為索引：n_articles、bull、neu、bear、avg_score。
# 主訊號：每日 avg_score；次訊號：bull 占比 − bear 占比。
# 極端日：全序列 avg_score 的最高／最低十分位（事前定義，非事後挑選）。
# 前向報酬：自訊號日收盤起算 +1/+5/+10/+20/+60 日；主窗口 +60 日。
#   排列檢定 10,000 次 seed 19；買方 ≥95%、賣方 ≤5% 才顯著；n<10 不可信。
# T2 策略：只有 T1 主訊號跨過顯著門檻才跑，否則不建策略。
# 限制（先寫明）：(1) 英文新聞為主，漏掉台股頁實際顯示的中文本地新聞；
#   (2) 詞典分數 ≠ live 的 FinBERT／LLM 分數（校準步驟量化差異）；
#   (3) 當日美股新聞多在台股收盤後才出，「新聞跟著價格走」的偏誤以
#   same-day 關係另行報告。
# ============================================================
from __future__ import annotations

import os as _os
import sys as _sys
# vaderSentiment 裝在工作目錄下的 .deps（持久化位置，VM 重啟不消失；
# 系統 site-packages 曾因 VM 重置而遺失）。若系統裝有則優先用系統版。
_deps = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), ".deps")
if _os.path.isdir(_deps) and _deps not in _sys.path:
    _sys.path.insert(0, _deps)

import csv
import datetime
import json
import math
import os
import random
import re
import sys
import time

import requests

from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

WORKDIR = os.path.dirname(os.path.abspath(__file__))
PRICE_CSV = os.path.join(WORKDIR, "data-10y",
                         "tsmc-2330-twse-daily-2016-2026-11-13.csv")
ARCHIVE_DIR = "/home/hatch/workspace/news-sentiment-date-picker/docs/reports"

GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
USER_AGENT = "Market-Watch2026-sentiment-backfill/1.0"
# 查詢：2026-11-15 實測後修正（見報告 §2.1；偏離預登記，理由寫在報告裡）。
#   原預登記查詢（沿用 reuters_daily.py，一字不改）：
#     (TSMC OR "Taiwan Semiconductor" OR Taiwan) sourcelang:eng
#   實測：2026-11-09 週回傳 246 篇，白名單只剩 4 篇，且 4 篇全是黃仁勳／輝達、
#   沒有一篇標題提到台積電——裸詞 "Taiwan" 把結果灌滿各地小媒體的台灣相關轉載。
#   改為只留台積電本名／簡稱（不新增主題，只是把查詢收斂到預登記的主題本身）：
QUERY = ('(TSMC OR "Taiwan Semiconductor" '
         'OR "Taiwan Semiconductor Manufacturing") sourcelang:eng')
MAX_RECORDS = 250
# 2026-11-15 實測：連續查詢（間隔 6 秒）時 429 率約 82%（22 週只成 4 週），
# 稀疏探測（間隔數分鐘）時成功率約 50%——放慢查詢有望提高成功率。
# 改為間隔 30 秒、429 退避 120 秒、最多重試 3 次。
QUERY_GAP_SECS = 30
GDELT_TIMEOUT = 90
GDELT_RETRIES = 3
BACKOFF_429 = 120

# 沿用 market_buzz.py 的 GDELT_ALLOWED_DOMAINS（一字不改）
GDELT_ALLOWED_DOMAINS = {
    "reuters.com", "apnews.com", "bloomberg.com", "ft.com", "wsj.com",
    "cnbc.com", "marketwatch.com", "barrons.com", "investing.com",
    "yahoo.com", "finance.yahoo.com", "businessinsider.com", "forbes.com",
    "economist.com", "axios.com", "theguardian.com", "bbc.com", "bbc.co.uk",
    "nytimes.com", "washingtonpost.com", "seekingalpha.com", "benzinga.com",
    "fortune.com", "nikkei.com", "scmp.com",
}

# 沿用 market_buzz.py 的 VADER 金融詞彙補強（一字不改）
FINANCE_LEXICON = {
    "beat": 2.0, "beats": 2.0, "tops": 1.8, "surge": 2.6, "surges": 2.6,
    "soar": 2.8, "soars": 2.8, "rally": 2.2, "rallies": 2.2, "jump": 1.8,
    "jumps": 1.8, "upgrade": 2.0, "upgrades": 2.0, "outperform": 2.0,
    "bullish": 2.5, "record": 1.5, "rebound": 1.8, "recovery": 1.5,
    "expands": 1.2, "raises": 1.5, "hike": 0.5, "breakout": 1.8,
    "miss": -2.0, "misses": -2.0, "plunge": -2.8, "plunges": -2.8,
    "slump": -2.3, "slumps": -2.3, "tumble": -2.4, "tumbles": -2.4,
    "selloff": -2.5, "sell-off": -2.5, "downgrade": -2.2, "downgrades": -2.2,
    "bearish": -2.5, "recession": -2.6, "default": -2.0, "layoffs": -2.2,
    "bankruptcy": -3.0, "probe": -1.5, "lawsuit": -1.5, "warning": -1.5,
    "warns": -1.6, "slashes": -1.8, "halts": -1.5, "crash": -2.8,
    "correction": -1.2, "sanctions": -1.8, "tariff": -1.2, "tariffs": -1.2,
}

_analyzer = SentimentIntensityAnalyzer()
_analyzer.lexicon.update(FINANCE_LEXICON)


def score_title(title: str) -> float:
    """VADER + 金融詞彙補強，只對標題評分。"""
    return round(_analyzer.polarity_scores(title)["compound"], 4)


def classify(score: float) -> str:
    if score > 0.05:
        return "bull"
    if score < -0.05:
        return "bear"
    return "neu"


def _normalize(title: str) -> str:
    """去重用的正規化標題（與 pipeline 的 _normalize 一致）。"""
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def _domain_allowed(domain: str) -> bool:
    d = (domain or "").lower()
    return any(d == a or d.endswith("." + a) for a in GDELT_ALLOWED_DOMAINS)


# ------------------------------------------------------------------
# GDELT 抓取
# ------------------------------------------------------------------
def _gdelt_fetch(start_dt: str, end_dt: str) -> tuple[list[dict], int, str | None]:
    """查一個區間。回傳（白名單內文章清單，API 原始回傳筆數，錯誤訊息）。
    上限判斷必須用原始筆數（白名單是 client-side 過濾，250 上限吃在原始回傳）。"""
    data = None
    last_err = None
    for attempt in range(1, GDELT_RETRIES + 1):
        try:
            r = requests.get(
                GDELT_URL,
                params={
                    "query": QUERY,
                    "mode": "artlist",
                    "maxrecords": MAX_RECORDS,
                    "startdatetime": start_dt,
                    "enddatetime": end_dt,
                    "sort": "datedesc",
                    "format": "json",
                },
                headers={"User-Agent": USER_AGENT},
                timeout=GDELT_TIMEOUT,
            )
            if r.status_code == 429:
                last_err = "429 限流"
                if attempt < GDELT_RETRIES:
                    time.sleep(BACKOFF_429)
                    continue
                return [], 0, "429 限流（已重試）"
            r.raise_for_status()
            text = r.text.strip()
            if not text.startswith("{"):
                return [], 0, f"非 JSON 回應：{text[:120]}"
            data = json.loads(text)
            break
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status == 429:
                last_err = "429 限流"
                if attempt < GDELT_RETRIES:
                    time.sleep(BACKOFF_429)
                    continue
                return [], 0, "429 限流（已重試）"
            last_err = f"{type(exc).__name__}: {exc}"
            if attempt < GDELT_RETRIES:
                time.sleep(3 * attempt)
    if data is None:
        return [], 0, f"{last_err}（已重試 {GDELT_RETRIES} 次）"
    raw_count = len(data.get("articles", []))
    items = []
    for art in data.get("articles", []):
        title = (art.get("title") or "").strip()
        url = art.get("url", "")
        domain = (art.get("domain") or "").lower()
        seendate = art.get("seendate", "")
        if not title or not url or not seendate:
            continue
        if not _domain_allowed(domain):
            continue
        items.append({"title": title, "url": url, "domain": domain,
                      "seendate": seendate})
    return items, raw_count, None


def _dt_str(d: datetime.date, hhmmss: str = "000000") -> str:
    return d.strftime("%Y%m%d") + hhmmss


def fetch_range(start: datetime.date, end: datetime.date,
                out_path: str, log_path: str) -> dict:
    """按週抓取 [start, end)，斷點續跑：每週結果 append 到 JSONL。
    回傳覆蓋統計。"""
    logf = open(log_path, "a", encoding="utf-8")

    def log(msg: str):
        line = (f"{datetime.datetime.now(datetime.timezone.utc).isoformat()} "
                f"{msg}")
        print(line, flush=True)
        logf.write(line + "\n")
        logf.flush()

    done_weeks = set()
    if os.path.exists(out_path):
        with open(out_path, encoding="utf-8") as f:
            for line in f:
                try:
                    done_weeks.add(json.loads(line)["week_start"])
                except Exception:
                    pass
    log(f"續跑：已完成 {len(done_weeks)} 週，輸出 {out_path}")

    # 週一為起點的週清單
    weeks = []
    cur = start - datetime.timedelta(days=start.weekday())
    while cur < end:
        weeks.append(cur)
        cur += datetime.timedelta(days=7)

    stats = {"weeks_total": len(weeks), "weeks_ok": 0, "weeks_failed": [],
             "weeks_capped": [], "articles_raw": 0, "articles_kept": 0,
             "queries": 0}

    def fetch_interval(a: datetime.date, b: datetime.date,
                       depth: int) -> tuple[list[dict], int, str | None]:
        """遞迴抓取 [a, b)。原始回傳達 250 上限且深度未滿時拆半重查。
        深度上限 1（週 → 半週），每週最多 3 次查詢。
        不拆更細：每週原始量約 500–800 篇，半週約 250–400 篇仍可能觸頂，
        但殘留的週內偏差（半週初段）已大幅縮小；拆到日級會使查詢數翻倍，
        在限流環境下不划算。殘留偏差以每日文章數分布在報告中揭露。"""
        items, raw_count, err = _gdelt_fetch(_dt_str(a), _dt_str(b))
        stats["queries"] += 1
        if err:
            return [], raw_count, err
        if raw_count >= MAX_RECORDS and depth < 1:
            mid = a + (b - a) / 2
            time.sleep(QUERY_GAP_SECS)
            items1, raw1, err1 = fetch_interval(a, mid, depth + 1)
            if err1:
                return [], raw1, err1
            time.sleep(QUERY_GAP_SECS)
            items2, raw2, err2 = fetch_interval(mid, b, depth + 1)
            if err2:
                return [], raw2, err2
            return items1 + items2, raw1 + raw2, None
        if raw_count >= MAX_RECORDS:
            stats["weeks_capped"].append(
                f"{a.isoformat()}~{b.isoformat()}（深度 3 仍觸頂）")
        return items, raw_count, None

    out = open(out_path, "a", encoding="utf-8")
    for i, monday in enumerate(weeks):
        ws = monday.isoformat()
        if ws in done_weeks:
            continue
        nxt = monday + datetime.timedelta(days=7)
        items, raw_count, err = fetch_interval(monday, nxt, 0)
        if err:
            stats["weeks_failed"].append(ws)
            log(f"[{i+1}/{len(weeks)}] {ws} 失敗：{err}")
            time.sleep(QUERY_GAP_SECS)
            continue
        stats["articles_raw"] += raw_count
        for it in items:
            it["week_start"] = ws
            out.write(json.dumps(it, ensure_ascii=False) + "\n")
        out.flush()
        stats["weeks_ok"] += 1
        stats["articles_kept"] += len(items)
        log(f"[{i+1}/{len(weeks)}] {ws} OK：白名單 {len(items)} 筆（原始 {raw_count} 筆）")
        time.sleep(QUERY_GAP_SECS)
    out.close()
    logf.close()
    return stats


# ------------------------------------------------------------------
# 聚合：JSONL → 每日交易日序列
# ------------------------------------------------------------------
def load_prices() -> list[dict]:
    with open(PRICE_CSV, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    out = []
    for r in rows:
        out.append({
            "date": r["Date"],
            "open": float(r["Open"]), "high": float(r["High"]),
            "low": float(r["Low"]), "close": float(r["Close"]),
            # CSV 存值：VolumeLots 已為張數（VolumeShares 為股數）
            "volume": float(r["VolumeLots"]),
        })
    return out


def build_daily_series(raw_jsonl: str, prices: list[dict],
                       out_csv: str) -> dict:
    """去重＋評分＋按交易日聚合。回傳覆蓋統計。"""
    trading = [p["date"] for p in prices]
    tset = set(trading)
    tindex = {d: i for i, d in enumerate(trading)}

    seen_title: set[str] = set()
    seen_url: set[str] = set()
    per_day: dict[str, list[float]] = {}
    n_raw = n_dup = n_nodate = 0
    with open(raw_jsonl, encoding="utf-8") as f:
        for line in f:
            try:
                it = json.loads(line)
            except Exception:
                continue
            n_raw += 1
            key = _normalize(it["title"])
            if not key or key in seen_title or it["url"] in seen_url:
                n_dup += 1
                continue
            seen_title.add(key)
            seen_url.add(it["url"])
            try:
                dt = datetime.datetime.strptime(
                    it["seendate"], "%Y%m%dT%H%M%SZ")
            except Exception:
                n_nodate += 1
                continue
            day = dt.date().isoformat()
            per_day.setdefault(day, []).append(score_title(it["title"]))

    # 非交易日併入下一個交易日
    rows_out = []
    coverage = {"trading_days": len(trading), "days_with_news": 0,
                "days_empty": 0, "articles_scored": 0}
    for i, d in enumerate(trading):
        scores = list(per_day.get(d, []))
        # 併入自上一個交易日之後、到本交易日為止的非交易日新聞
        if i > 0:
            prev = datetime.date.fromisoformat(trading[i - 1])
            cur = datetime.date.fromisoformat(d)
            extra = prev + datetime.timedelta(days=1)
            while extra < cur:
                scores.extend(per_day.get(extra.isoformat(), []))
                extra += datetime.timedelta(days=1)
        else:
            # 第一個交易日之前的新聞不計（窗口外）
            pass
        if scores:
            coverage["days_with_news"] += 1
        else:
            coverage["days_empty"] += 1
        coverage["articles_scored"] += len(scores)
        bull = sum(1 for s in scores if s > 0.05)
        bear = sum(1 for s in scores if s < -0.05)
        neu = len(scores) - bull - bear
        avg = round(sum(scores) / len(scores), 4) if scores else None
        rows_out.append({
            "date": d, "n_articles": len(scores), "bull": bull,
            "neu": neu, "bear": bear, "avg_score": avg,
            "bull_share_minus_bear_share": (
                round((bull - bear) / len(scores), 4) if scores else None),
        })
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows_out[0].keys()))
        w.writeheader()
        w.writerows(rows_out)
    coverage["n_raw"] = n_raw
    coverage["n_dup"] = n_dup
    coverage["n_nodate"] = n_nodate
    coverage["n_unique"] = len(seen_title)
    return coverage


# ------------------------------------------------------------------
# 校準：用 VADER＋詞彙重算 live 存檔的 US 頭條，對照存檔的 FinBERT 分數
# ------------------------------------------------------------------
def calibrate(days: list[str]) -> dict:
    """days 為 YYYY-MM-DD。回傳每一天的比較統計。"""
    out = {}
    for day in days:
        path = os.path.join(ARCHIVE_DIR, f"market-buzz-{day}.json")
        if not os.path.exists(path):
            out[day] = {"error": "archive missing"}
            continue
        d = json.load(open(path, encoding="utf-8"))
        # 全量 US 頭條（各來源）：存檔只留標題、沒有 summary，
        # 故以標題重算；存檔分數本身是 FinBERT 對「標題＋摘要」打的，
        # 比較結果同時反映引擎差異與輸入差異，如實註明。
        heads = d.get("headlines", [])
        pairs = []
        for h in heads:
            archived = h.get("score")
            mine = score_title(h.get("title", ""))
            pairs.append((archived, mine, h.get("title", "")))
        if not pairs:
            out[day] = {"error": "no headlines"}
            continue
        n = len(pairs)
        mae = sum(abs(a - b) for a, b, _ in pairs) / n
        # 皮爾森相關
        ma = sum(a for a, _, _ in pairs) / n
        mb = sum(b for _, b, _ in pairs) / n
        num = sum((a - ma) * (b - mb) for a, b, _ in pairs)
        den = math.sqrt(sum((a - ma) ** 2 for a, _, _ in pairs)
                        * sum((b - mb) ** 2 for _, b, _ in pairs))
        corr = num / den if den else None
        agree = sum(1 for a, b, _ in pairs
                    if classify(a) == classify(b)) / n
        sign_agree = sum(1 for a, b, _ in pairs
                         if (a > 0) == (b > 0)) / n
        out[day] = {
            "n_gdelt": n,
            "archived_engine": d.get("sentimentEngines"),
            "mae": round(mae, 3),
            "pearson": round(corr, 3) if corr is not None else None,
            "class_agree": round(agree, 3),
            "sign_agree": round(sign_agree, 3),
            "archived_mean": round(ma, 3),
            "lexicon_mean": round(mb, 3),
            "sample": [(a, b, t[:60]) for a, b, t in pairs[:10]],
        }
    return out


# ------------------------------------------------------------------
# 回測
# ------------------------------------------------------------------
def fwd_returns(prices: list[dict], windows=(1, 5, 10, 20, 60)):
    """任意一天買進的基準：對每個交易日算前向報酬（百分比，bp 單位不用）。
    回傳 {window: [returns...]}（以收盤價計，報酬為小數）。"""
    closes = [p["close"] for p in prices]
    out = {w: [] for w in windows}
    for i, c in enumerate(closes):
        for w in windows:
            if i + w < len(closes):
                out[w].append(closes[i + w] / c - 1.0)
    return out


def permutation_pct(event_rets: list[float], all_rets: list[float],
                    n_draws: int = 10000, seed: int = 19) -> float:
    """事件組均值在隨機抽樣分布中的百分位（0-100）。"""
    rng = random.Random(seed)
    n = len(event_rets)
    if n == 0 or len(all_rets) < n:
        return float("nan")
    mean_ev = sum(event_rets) / n
    cnt = 0
    for _ in range(n_draws):
        sample = rng.sample(all_rets, n)
        if sum(sample) / n <= mean_ev:
            cnt += 1
    return cnt / n_draws * 100.0


def backtest(series_csv: str, prices: list[dict],
             out_events: str, out_summary: str) -> dict:
    series = {}
    with open(series_csv, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            series[r["date"]] = r
    closes = {p["date"]: p["close"] for p in prices}
    dates = [p["date"] for p in prices]

    # 事件窗口：2021-11-01 → 2026-08-31（與回填窗口一致；見報告 §2.2）
    win = [d for d in dates if "2021-11-01" <= d <= "2026-08-31"]
    widx = {d: i for i, d in enumerate(dates)}
    all_fwd = fwd_returns([p for p in prices if "2021-11-01" <= p["date"] <= "2026-08-31"])
    # 基準：用窗口內序列重算（與先前驗證同一口徑）
    base = {}
    for w in (1, 5, 10, 20, 60):
        vals = all_fwd[w]
        base[w] = {"n": len(vals), "mean": sum(vals) / len(vals),
                   "median": sorted(vals)[len(vals) // 2]}

    # 極端日：全序列 avg_score 的最高／最低十分位（事前定義）
    scored = [(d, float(series[d]["avg_score"])) for d in win
              if series.get(d, {}).get("avg_score") not in (None, "")]
    scores_sorted = sorted(s for _, s in scored)
    n = len(scores_sorted)
    lo_cut = scores_sorted[int(0.10 * n)]
    hi_cut = scores_sorted[int(0.90 * n) - 1]
    hi_days = [d for d, s in scored if s >= scores_sorted[int(0.90 * n)]]
    lo_days = [d for d, s in scored if s <= scores_sorted[int(0.10 * n)]]

    def event_table(days: list[str], label: str):
        rows_out = []
        for d in days:
            i = widx[d]
            row = {"date": d, "group": label,
                   "avg_score": series[d]["avg_score"],
                   "n_articles": series[d]["n_articles"]}
            for w in (1, 5, 10, 20, 60):
                if i + w < len(dates):
                    row[f"ret{w}"] = round(
                        (closes[dates[i + w]] / closes[d] - 1.0) * 10000, 2)
                else:
                    row[f"ret{w}"] = ""
            rows_out.append(row)
        return rows_out

    events = event_table(hi_days, "extreme_pos") + event_table(lo_days, "extreme_neg")
    with open(out_events, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(events[0].keys()))
        w.writeheader()
        w.writerows(events)

    def group_stats(label: str, days: list[str]):
        res = {}
        for w in (1, 5, 10, 20, 60):
            vals = []
            for d in days:
                i = widx[d]
                if i + w < len(dates):
                    vals.append(closes[dates[i + w]] / closes[d] - 1.0)
            if not vals:
                res[w] = {"n": 0, "mean": None, "pct": None}
                continue
            res[w] = {
                "n": len(vals),
                "mean": sum(vals) / len(vals),
                "median": sorted(vals)[len(vals) // 2],
                "pct": permutation_pct(vals, all_fwd[w]),
            }
        return res

    # same-day 關係：訊號日情緒 vs 當日報酬（新聞跟著價格走？）
    same = []
    for d in win:
        s = series.get(d, {}).get("avg_score")
        if s in (None, ""):
            continue
        i = widx[d]
        if i == 0:
            continue
        same.append((float(s), closes[d] / closes[dates[i - 1]] - 1.0))
    n_same = len(same)
    ms = sum(x for x, _ in same) / n_same
    mr = sum(y for _, y in same) / n_same
    num = sum((x - ms) * (y - mr) for x, y in same)
    den = math.sqrt(sum((x - ms) ** 2 for x, _ in same)
                    * sum((y - mr) ** 2 for _, y in same))
    same_corr = num / den if den else None

    pos_stats = group_stats("pos", hi_days)
    neg_stats = group_stats("neg", lo_days)
    summary = {
        "baseline_5y": {w: {"n": base[w]["n"],
                            "mean_pct": round(base[w]["mean"] * 100, 2),
                            "median_pct": round(base[w]["median"] * 100, 2)}
                        for w in (1, 5, 10, 20, 60)},
        "extreme_cuts": {"lo_cut": lo_cut, "hi_cut": hi_cut,
                         "n_scored_days": n, "n_hi": len(hi_days),
                         "n_lo": len(lo_days)},
        "T1_extreme_pos": {w: {"n": pos_stats[w]["n"],
                               "mean_pct": (round(pos_stats[w]["mean"] * 100, 2)
                                            if pos_stats[w]["mean"] is not None else None),
                               "pct": pos_stats[w]["pct"]}
                           for w in (1, 5, 10, 20, 60)},
        "T1_extreme_neg": {w: {"n": neg_stats[w]["n"],
                               "mean_pct": (round(neg_stats[w]["mean"] * 100, 2)
                                            if neg_stats[w]["mean"] is not None else None),
                               "pct": neg_stats[w]["pct"]}
                           for w in (1, 5, 10, 20, 60)},
        "same_day_corr": round(same_corr, 3) if same_corr is not None else None,
        "same_day_n": n_same,
    }
    with open(out_summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    return summary


def known_value_checks(prices: list[dict]) -> list[tuple]:
    by_date = {p["date"]: p for p in prices}
    checks = [
        ("2026-11-02", 2330.0, 41165), ("2026-11-06", 2135.0, 110715),
        ("2026-11-09", 2235.0, 45883), ("2026-11-10", 2285.0, 36576),
        ("2026-11-11", 2395.0, 33056), ("2026-11-12", 2340.0, 34359),
        ("2026-11-13", 2350.0, 30973), ("2020-03-19", 248.0, None),
        ("2018-10-11", 227.5, None),
    ]
    out = []
    for d, c, v in checks:
        p = by_date.get(d)
        ok_c = p is not None and abs(p["close"] - c) < 0.01
        ok_v = (v is None or (p is not None
                and abs(p["volume"] - v) <= 1.0))
        out.append((d, ok_c and ok_v, p["close"] if p else None,
                    p["volume"] if p else None))
    return out


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "help"
    if cmd == "calibrate":
        days = sys.argv[2:] or ["2026-11-12", "2026-11-13", "2026-11-14"]
        res = calibrate(days)
        print(json.dumps(res, ensure_ascii=False, indent=1, default=str))
    elif cmd == "fetch":
        start = datetime.date(2021, 11, 1)
        # 窗口終點 2026-09-01（取到 08-31 當週；見報告 §2.2）：
        # 2026-07／08 週健康，2026-10／11 週確認近乎空白（2／23–31 篇），
        # 2026-09 週四次探測皆 429、無法量測——為求乾淨，截斷於 2026-08-31，
        # 9–11 月註明缺失，不以殘缺樣本混入序列。
        end = datetime.date(2026, 9, 1)
        stats = fetch_range(start, end,
                            os.path.join(WORKDIR, "news-sentiment-raw.jsonl"),
                            os.path.join(WORKDIR, "news-sentiment-fetch.log"))
        print(json.dumps(stats, ensure_ascii=False, indent=1))
    elif cmd == "aggregate":
        prices = load_prices()
        cov = build_daily_series(
            os.path.join(WORKDIR, "news-sentiment-raw.jsonl"), prices,
            os.path.join(WORKDIR, "news-sentiment-daily.csv"))
        print(json.dumps(cov, ensure_ascii=False, indent=1))
    elif cmd == "backtest":
        prices = load_prices()
        print("known-value checks:")
        for c in known_value_checks(prices):
            print(" ", c)
        s = backtest(os.path.join(WORKDIR, "news-sentiment-daily.csv"),
                     prices,
                     os.path.join(WORKDIR, "news-sentiment-events.csv"),
                     os.path.join(WORKDIR, "news-sentiment-summary.json"))
        print(json.dumps(s, ensure_ascii=False, indent=1))
    else:
        print("usage: calibrate [days...] | fetch | aggregate | backtest")
