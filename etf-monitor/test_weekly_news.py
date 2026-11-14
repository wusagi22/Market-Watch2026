"""Offline tests for weekly_news.py (no network, no files except tmp)."""
import datetime
import json

import weekly_news as wn


def tw_headline(title, score, source="鉅亨網・台股"):
    return {"title": title, "url": "https://example.com/x", "source": source,
            "score": score, "topics": []}


def us_headline(title, score, source="Benzinga"):
    return {"title": title, "titleZh": "", "url": "https://example.com/us",
            "source": source, "publisher": "", "score": score, "engine": "finbert", "topics": []}


def payload(tw_titles_scores, tw_topics=None, hot=None, chain=None,
            us_topics=None, fear=None, us_count=10, us_headlines=None, us_tickers=None):
    return {
        "headlineCount": us_count,
        "fearGreed": {"value": fear} if fear is not None else {},
        "topTopics": us_topics or [],
        "headlines": [us_headline(t, s) for t, s in (us_headlines or [])],
        "hotTickers": us_tickers or [],
        "taiwan": {
            "headlineCount": len(tw_titles_scores),
            "headlines": [tw_headline(t, s) for t, s in tw_titles_scores],
            "topTopics": tw_topics or [],
            "hotStocks": hot or [],
            "aiChain": chain or [],
        },
    }


def test_week_monday_friday():
    sat = datetime.date(2026, 11, 14)
    assert wn.week_monday_friday(sat) == (datetime.date(2026, 11, 9), datetime.date(2026, 11, 13))
    sun = datetime.date(2026, 11, 15)
    assert wn.week_monday_friday(sun) == (datetime.date(2026, 11, 9), datetime.date(2026, 11, 13))
    fri = datetime.date(2026, 11, 13)
    assert wn.week_monday_friday(fri) == (datetime.date(2026, 11, 9), datetime.date(2026, 11, 13))
    mon = datetime.date(2026, 11, 16)
    assert wn.week_monday_friday(mon) == (datetime.date(2026, 11, 9), datetime.date(2026, 11, 13))


def test_summarize_day_counts():
    p = payload([("大漲", 0.5), ("小漲", 0.1), ("平盤", 0.0), ("大跌", -0.2)], fear=39)
    d = wn.summarize_day(p, "2026-11-13")
    assert d["tw"] == {"count": 4, "bull": 2, "neu": 1, "bear": 1, "avg": 0.1}
    assert d["us"] == {"count": 10, "fearGreed": 39}


def test_build_weekly_summary_aggregates_and_dedups():
    mon = payload([("台積電創新高", 0.6), ("外資大賣", -0.4)],
                  tw_topics=[{"name": "📊 大盤 / 指數", "count": 10, "avgScore": 0.2}],
                  hot=[{"name": "台積電", "code": "2330", "count": 5}],
                  chain=[{"name": "台積電", "code": "2330", "role": "晶圓代工", "bottleneck": True,
                          "count": 4, "avgScore": 0.3}],
                  us_topics=[{"name": "AI", "count": 7, "avgScore": -0.1}], fear=39,
                  us_headlines=[("NVDA sinks on CEO exit", -0.8), ("AMD jumps 5%", 0.7)],
                  us_tickers=[{"symbol": "NVDA", "count": 7}, {"symbol": "AMD", "count": 4}])
    fri = payload([("台積電創新高", 0.5), ("記憶體續強", 0.3)],  # 同標題去重，留 |score| 大者
                  tw_topics=[{"name": "📊 大盤 / 指數", "count": 6, "avgScore": -0.1}],
                  hot=[{"name": "台積電", "code": "2330", "count": 3}],
                  chain=[{"name": "台積電", "code": "2330", "role": "晶圓代工", "bottleneck": True,
                          "count": 2, "avgScore": 0.1}],
                  us_topics=[{"name": "AI", "count": 5, "avgScore": 0.2}], fear=42,
                  us_headlines=[("NVDA sinks on CEO exit", -0.6), ("Bitcoin crashes", -0.9)],
                  us_tickers=[{"symbol": "NVDA", "count": 3}, {"symbol": "BTC", "count": 2}])
    s = wn.build_weekly_summary([("2026-11-09", mon), ("2026-11-13", fri)])
    assert s is not None
    assert s["weekStart"] == "2026-11-09" and s["weekEnd"] == "2026-11-13"
    assert s["totals"]["twCount"] == 4
    assert (s["totals"]["twBull"], s["totals"]["twNeu"], s["totals"]["twBear"]) == (3, 0, 1)
    topic = s["topTopicsTw"][0]
    assert topic["name"] == "📊 大盤 / 指數" and topic["count"] == 16
    assert abs(topic["avgScore"] - 0.09) < 0.01  # (10*0.2 + 6*(-0.1)) / 16
    assert s["hotStocks"][0] == {"code": "2330", "name": "台積電", "count": 8}
    assert s["aiChain"][0]["count"] == 6
    assert [h["title"] for h in s["keyPositive"]] == ["台積電創新高", "記憶體續強"]
    assert s["keyPositive"][0]["score"] == 0.6  # 去重留 |score| 大者
    assert [h["title"] for h in s["keyNegative"]] == ["外資大賣"]
    assert s["fearGreedPath"] == [{"date": "2026-11-09", "value": 39},
                                  {"date": "2026-11-13", "value": 42}]
    assert s["topTopicsUs"][0]["count"] == 12
    # 美股卡片用的欄位：總則數、最常提到的代號、正／負最強標題（同標題去重）
    assert s["totals"]["usCount"] == 20
    assert s["hotTickersUs"][0] == {"symbol": "NVDA", "count": 10}
    assert [h["title"] for h in s["keyPositiveUs"]] == ["AMD jumps 5%"]
    assert [h["title"] for h in s["keyNegativeUs"]] == ["Bitcoin crashes", "NVDA sinks on CEO exit"]
    assert s["keyNegativeUs"][1]["score"] == -0.8  # 去重留 |score| 大者（週一 -0.8 勝週五 -0.6）


def test_build_weekly_summary_needs_two_tw_days():
    one = payload([("只有一天", 0.5)])
    assert wn.build_weekly_summary([("2026-11-09", one)]) is None
    empty_tw = payload([])
    assert wn.build_weekly_summary([("2026-11-09", one), ("2026-11-10", empty_tw)]) is None


def test_build_from_reports_dir_skips_missing_days(tmp_path):
    d1 = payload([("週一新聞", 0.4)], fear=40)
    d2 = payload([("週三新聞", -0.3)], fear=38)
    (tmp_path / "market-buzz-2026-11-09.json").write_text(json.dumps(d1), encoding="utf-8")
    (tmp_path / "market-buzz-2026-11-11.json").write_text(json.dumps(d2), encoding="utf-8")
    (tmp_path / "market-buzz-2026-11-12.json").write_text("{broken json", encoding="utf-8")
    s = wn.build_from_reports_dir(tmp_path, datetime.date(2026, 11, 9), datetime.date(2026, 11, 13))
    assert s is not None
    assert [x["date"] for x in s["days"]] == ["2026-11-09", "2026-11-11"]
    assert s["weekStart"] == "2026-11-09" and s["weekEnd"] == "2026-11-13"
