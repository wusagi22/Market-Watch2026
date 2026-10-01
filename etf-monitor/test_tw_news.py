"""Offline tests for tw_news.py (no network, no LLM)."""
from datetime import datetime, timedelta

import tw_news as tn

NOW = datetime(2026, 10, 1, 18, 0, tzinfo=tn.TZ_TW)


def item(title, hours_ago=1, source="鉅亨網・台股", stocks=None):
    return {"title": title, "summary": "", "url": "https://example.com", "source": source,
            "published": NOW - timedelta(hours=hours_ago), "stocks": stocks or []}


def fake_cnyes(cat):
    if cat == "tw_stock":
        return [item("台股再創新高收48353點 台積電衝上2510元", stocks=["2330"]),
                item("外資大賣超 記憶體族群重挫"),
                item("舊聞：三天前的新聞", hours_ago=72)]
    if cat == "headline":
        return [item("台股再創新高收48353點　台積電衝上2510元", source="鉅亨網・頭條")]   # 全形空白的重複
    return []


def fake_yahoo():
    return [item("國巨(2327)營收年增三成 股價亮燈", source="Yahoo奇摩股市")]


def test_build_with_lexicon():
    tw = tn.build(NOW, cnyes=fake_cnyes, yahoo=fake_yahoo, llm=lambda t: None, brief_fn=lambda *a: None, names=lambda: {})
    titles = [h["title"] for h in tw["headlines"]]
    assert len(titles) == 3, titles                       # 去重 + 排除 30 小時前的舊聞
    assert tw["sentimentEngine"] == "lexicon"
    sc = lambda prefix: next(h["score"] for h in tw["headlines"] if h["title"].startswith(prefix))  # noqa: E731
    assert sc("台股再創新高") > 0 and sc("外資大賣超") < 0 and sc("國巨") > 0
    codes = {x["code"] for x in tw["hotStocks"]}
    assert {"2330", "2327"} <= codes
    names = {t["name"] for t in tw["topTopics"]}
    assert "📊 大盤 / 指數" in names and "💰 法人 / 資金" in names
    assert tw["errors"] == []
    assert any("台股市場討論" in line for line in tn.markdown(tw))


def test_llm_scores_used_and_source_failure_isolated():
    def boom():
        raise RuntimeError("down")
    tw = tn.build(NOW, cnyes=fake_cnyes, yahoo=boom, llm=lambda t: [0.5] * len(t), brief_fn=lambda *a: "## 今日台股主軸", names=lambda: {})
    assert tw["sentimentEngine"] == "llm" and all(h["score"] == 0.5 for h in tw["headlines"])
    assert len(tw["errors"]) == 1 and tw["brief"]


def test_batched_llm_with_partial_failure():
    items = [item(f"台股新聞 {i} 上漲") for i in range(60)]
    calls = []
    def llm(titles):
        calls.append(len(titles))
        return None if len(calls) == 2 else [0.3] * len(titles)   # 第 2 批失敗
    engine = tn.score(items, llm)
    assert calls == [25, 25, 10]
    assert sum(1 for x in items if x["engine"] == "llm") == 35 and engine == "llm"
    assert all(x["engine"] == "lexicon" for x in items[25:50])


def test_names_filled_for_unknown_codes():
    its = [item("某公司", stocks=["2033"]), item("台積電大漲", stocks=["2330"])]
    for x in its:
        x["score"] = 0
    out = tn.hot_stocks(its, names=lambda: {"2033": "佳大"})
    assert {"code": "2033", "name": "佳大", "count": 1} in out


def test_lexicon_examples():
    assert tn.lexicon_score("台股大漲創新高") > 0.5
    assert tn.lexicon_score("台股重挫 跌破月線") < -0.5
    assert abs(tn.lexicon_score("台積電法說會今天登場")) < 0.05


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
    print("ALL TESTS PASSED")
