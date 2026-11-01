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
    """日報接線用：永不拋出例外，失敗時回傳「未取得」行。"""
    try:
        items, errors = fetch_reuters_items()
        return render_reuters_markdown(items, errors)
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
