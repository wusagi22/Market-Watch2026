#!/usr/bin/env python3
"""weekly_news.py — 週末本週新聞摘要（擷取式，無 LLM）

讀取本週一～週五的 market-buzz dated 存檔（docs/reports/market-buzz-YYYY-MM-DD.json），
彙整成 docs/reports/weekly-news-summary.json，供 market-buzz.html 在週末顯示。

只做加總與排序，不寫新判斷、不改分數門檻、不碰任何交易規則。
情緒正負面門檻與 market_buzz.py、market-buzz.html 相同：score > +0.05 偏多、< -0.05 偏空。

執行方式（由 market_buzz.py 在週六／週日呼叫；也可單獨跑）：
    python etf-monitor/weekly_news.py [reports_dir]
"""
from __future__ import annotations

import datetime
import json
from collections import Counter
from pathlib import Path

TH = 0.05  # 正負面門檻，與 market_buzz.py、market-buzz.html 相同
WEEKDAY_ZH = ["一", "二", "三", "四", "五", "六", "日"]


def cls(score: float) -> str:
    return "bull" if score > TH else "bear" if score < -TH else "neu"


def taipei_now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))


def week_monday_friday(today: datetime.date) -> tuple[datetime.date, datetime.date]:
    """最近一個已結束的週一～週五（今天是週六／週日就是本週；平日則是上週）。"""
    friday = today - datetime.timedelta(days=(today.weekday() - 4) % 7)
    return friday - datetime.timedelta(days=4), friday


def week_label(monday: datetime.date, friday: datetime.date) -> str:
    return (
        f"{monday.isoformat()}（{WEEKDAY_ZH[monday.weekday()]}）"
        f"～{friday.isoformat()}（{WEEKDAY_ZH[friday.weekday()]}）"
    )


def summarize_day(payload: dict, date_str: str) -> dict:
    """單日摘要：台股多／中／空則數與均分、美股則數與 Fear & Greed。"""
    tw = payload.get("taiwan") or {}
    tw_h = tw.get("headlines") or []
    cnt = Counter(cls(float(h.get("score") or 0)) for h in tw_h)
    scores = [float(h.get("score") or 0) for h in tw_h]
    fg = payload.get("fearGreed") or {}
    return {
        "date": date_str,
        "tw": {
            "count": len(tw_h),
            "bull": cnt.get("bull", 0),
            "neu": cnt.get("neu", 0),
            "bear": cnt.get("bear", 0),
            "avg": round(sum(scores) / len(scores), 2) if scores else None,
        },
        "us": {
            "count": int(payload.get("headlineCount") or len(payload.get("headlines") or [])),
            "fearGreed": fg.get("value"),
        },
    }


def _agg_topics(day_payloads: list[tuple[str, dict]], where: str) -> list[dict]:
    """彙整主題：同名加總則數、以則數加權平均分數，取前 8 名。"""
    agg: dict[str, dict] = {}
    for _d, p in day_payloads:
        src = (p.get("taiwan") or {}) if where == "tw" else p
        for t in src.get("topTopics") or []:
            name = t.get("name")
            if not name:
                continue
            c = int(t.get("count") or 0)
            a = agg.setdefault(name, {"name": name, "count": 0, "wsum": 0.0})
            a["count"] += c
            a["wsum"] += c * float(t.get("avgScore") or 0)
    out = [
        {"name": a["name"], "count": a["count"],
         "avgScore": round(a["wsum"] / a["count"], 2) if a["count"] else 0.0,
         "sentiment": cls(a["wsum"] / a["count"]) if a["count"] else "neu"}
        for a in agg.values()
    ]
    return sorted(out, key=lambda x: (-x["count"], x["name"]))[:8]


def _agg_stocks(day_payloads: list[tuple[str, dict]]) -> list[dict]:
    agg: dict[str, dict] = {}
    for _d, p in day_payloads:
        for s in ((p.get("taiwan") or {}).get("hotStocks") or []):
            code = s.get("code")
            if not code:
                continue
            a = agg.setdefault(code, {"code": code, "name": s.get("name") or code, "count": 0})
            a["count"] += int(s.get("count") or 0)
    return sorted(agg.values(), key=lambda x: (-x["count"], x["code"]))[:8]


def _agg_chain(day_payloads: list[tuple[str, dict]]) -> list[dict]:
    agg: dict[str, dict] = {}
    for _d, p in day_payloads:
        for r in ((p.get("taiwan") or {}).get("aiChain") or []):
            code = r.get("code")
            if not code:
                continue
            c = int(r.get("count") or 0)
            a = agg.setdefault(code, {"code": code, "name": r.get("name") or code,
                                      "role": r.get("role") or "",
                                      "bottleneck": bool(r.get("bottleneck")),
                                      "count": 0, "wsum": 0.0})
            a["count"] += c
            a["wsum"] += c * float(r.get("avgScore") or 0)
    out = [
        {"code": a["code"], "name": a["name"], "role": a["role"],
         "bottleneck": a["bottleneck"], "count": a["count"],
         "avgScore": round(a["wsum"] / a["count"], 2) if a["count"] else 0.0}
        for a in agg.values()
    ]
    return sorted(out, key=lambda x: (-x["count"], x["code"]))[:8]


def _agg_us_tickers(day_payloads: list[tuple[str, dict]]) -> list[dict]:
    """美股最常提到的代號：按 symbol 加總，取前 8 名。"""
    agg: dict[str, dict] = {}
    for _d, p in day_payloads:
        for t in p.get("hotTickers") or []:
            sym = t.get("symbol")
            if not sym:
                continue
            a = agg.setdefault(sym, {"symbol": sym, "count": 0})
            a["count"] += int(t.get("count") or 0)
    return sorted(agg.values(), key=lambda x: (-x["count"], x["symbol"]))[:8]


def _key_headlines(day_payloads: list[tuple[str, dict]], positive: bool, where: str = "tw") -> list[dict]:
    """情緒最強的標題：同標題去重（留 |score| 最大者），正／負各取 5 則。where: tw 台股 / us 美股。"""
    seen: dict[str, dict] = {}
    for d, p in day_payloads:
        heads = ((p.get("taiwan") or {}).get("headlines") or []) if where == "tw" else (p.get("headlines") or [])
        for h in heads:
            title = (h.get("title") or "").strip()
            if not title:
                continue
            item = {"title": title, "url": h.get("url") or "", "source": h.get("source") or "",
                    "date": d, "score": round(float(h.get("score") or 0), 2)}
            prev = seen.get(title)
            if prev is None or abs(item["score"]) > abs(prev["score"]):
                seen[title] = item
    items = [v for v in seen.values() if (v["score"] > TH if positive else v["score"] < -TH)]
    items.sort(key=lambda x: -x["score"] if positive else x["score"])
    return items[:5]


def build_weekly_summary(day_payloads: list[tuple[str, dict]],
                         monday: datetime.date | None = None,
                         friday: datetime.date | None = None) -> dict | None:
    """day_payloads：[(YYYY-MM-DD, market-buzz payload)]，依日期排序。
    台股有標題的日子少於 2 天就不寫摘要（回傳 None）。
    weekStart/weekEnd 用該週的週一／週五（缺日不影響週區間）。"""
    days = [summarize_day(p, d) for d, p in sorted(day_payloads)]
    tw_days = [x for x in days if x["tw"]["count"] > 0]
    if len(tw_days) < 2:
        return None
    last = datetime.date.fromisoformat(days[-1]["date"])
    if monday is None or friday is None:
        monday, friday = week_monday_friday(last)
    tw_total = sum(x["tw"]["count"] for x in days)
    tw_wsum = sum((x["tw"]["avg"] or 0) * x["tw"]["count"] for x in days)
    fg_path = [{"date": x["date"], "value": x["us"]["fearGreed"]}
               for x in days if x["us"]["fearGreed"] is not None]
    return {
        "version": 1,
        "weekStart": monday.isoformat(),
        "weekEnd": friday.isoformat(),
        "weekLabel": week_label(monday, friday),
        "generatedAt": taipei_now().strftime("%Y-%m-%d %H:%M"),
        "days": days,
        "totals": {
            "twCount": tw_total,
            "twBull": sum(x["tw"]["bull"] for x in days),
            "twNeu": sum(x["tw"]["neu"] for x in days),
            "twBear": sum(x["tw"]["bear"] for x in days),
            "twAvg": round(tw_wsum / tw_total, 2) if tw_total else None,
            "usCount": sum(x["us"]["count"] for x in days),
        },
        "topTopicsTw": _agg_topics(day_payloads, "tw"),
        "topTopicsUs": _agg_topics(day_payloads, "us")[:5],
        "hotStocks": _agg_stocks(day_payloads),
        "hotTickersUs": _agg_us_tickers(day_payloads),
        "aiChain": _agg_chain(day_payloads),
        "keyPositive": _key_headlines(day_payloads, positive=True),
        "keyNegative": _key_headlines(day_payloads, positive=False),
        "keyPositiveUs": _key_headlines(day_payloads, positive=True, where="us"),
        "keyNegativeUs": _key_headlines(day_payloads, positive=False, where="us"),
        "fearGreedPath": fg_path,
    }


def build_from_reports_dir(reports_dir: Path, monday: datetime.date,
                           friday: datetime.date) -> dict | None:
    """讀 reports_dir 裡週一～週五的 dated 存檔，彙整成摘要（缺日略過）。"""
    day_payloads: list[tuple[str, dict]] = []
    d = monday
    while d <= friday:
        path = reports_dir / f"market-buzz-{d.isoformat()}.json"
        if path.exists():
            try:
                day_payloads.append((d.isoformat(), json.loads(path.read_text(encoding="utf-8"))))
            except (OSError, ValueError):
                pass  # 壞檔略過，不讓摘要失敗
        d += datetime.timedelta(days=1)
    return build_weekly_summary(day_payloads, monday=monday, friday=friday)


if __name__ == "__main__":
    import sys

    reports = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "docs" / "reports"
    today = taipei_now().date()
    mon, fri = week_monday_friday(today)
    summary = build_from_reports_dir(reports, mon, fri)
    if summary is None:
        print(f"📅 本週摘要：{week_label(mon, fri)} 存檔不足 2 天，略過")
        raise SystemExit(0)
    out = reports / "weekly-news-summary.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"📅 本週摘要已寫入 {out}（{summary['weekLabel']}，{len(summary['days'])} 天）")
