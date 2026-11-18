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
                item("台股再創新高收48353點　台積電衝上2510元", stocks=["2330"]),  # 全形空白的重複
                item("外資大賣超 記憶體族群重挫"),
                item("舊聞：三天前的新聞", hours_ago=72)]
    if cat == "tw_macro":
        return [item("央行利率決策牽動台股資金", source="鉅亨網・總經")]
    return []


def test_cnyes_categories_are_tw_only():
    # 台股分頁只抓台股＋總經：頭條／國際股以美股新聞為主，已移除（美股新聞在美國市場分頁）
    assert set(tn.CNYES_CATS) == {"tw_stock", "tw_macro"}


def fake_yahoo():
    return [item("國巨(2327)營收年增三成 股價亮燈", source="Yahoo奇摩股市")]


def test_build_with_lexicon():
    called = []

    def recording_cnyes(cat):
        called.append(cat)
        return fake_cnyes(cat)

    tw = tn.build(NOW, cnyes=recording_cnyes, yahoo=fake_yahoo, llm=lambda t: None, brief_fn=lambda *a: None, names=lambda: {},
                  extra=lambda: [], twse=lambda: [])
    titles = [h["title"] for h in tw["headlines"]]
    assert called == ["tw_stock", "tw_macro"], called  # 不再叫頭條／國際股
    assert len(titles) == 4, titles                       # 去重 + 排除 30 小時前的舊聞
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
    tw = tn.build(NOW, cnyes=fake_cnyes, yahoo=boom, llm=lambda t: [0.5] * len(t), brief_fn=lambda *a: "## 今日台股主軸", names=lambda: {},
                  extra=lambda: [], twse=lambda: [])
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


def test_restricted_sources_never_sent_to_llm_and_ai_chain():
    def extra():
        return [item("欣興ABF載板滿載 漲停", source="經濟日報・證券"), item("鴻海營收創新高", source="工商時報・證券")]
    def twse():
        return [item("台積電（2330）重大訊息：董事會決議資本預算", source="證交所重大訊息", stocks=["2330"])]
    sent = []
    def llm(titles):
        sent.extend(titles); return [0.4] * len(titles)
    captured = {}
    def brief_fn(items, topics, stocks, chain):
        captured["chain"] = chain; return "ok"
    tw = tn.build(NOW, cnyes=fake_cnyes, yahoo=fake_yahoo, llm=llm, brief_fn=brief_fn, names=lambda: {}, extra=extra, twse=twse)
    assert not any("欣興" in t or "鴻海" in t for t in sent)                    # 經濟日報、工商時報不送 LLM
    assert any("國巨" in t for t in sent)                                        # Yahoo 照舊送 LLM
    assert any("重大訊息" in t for t in sent)                                    # 證交所可以
    assert set(tw["noLlmSources"]) == {"經濟日報・證券", "工商時報・證券"}
    by = {r["code"]: r for r in tw["aiChain"]}
    assert "3037" in by and by["3037"]["bottleneck"] and by["3037"]["role"] == "ABF 載板"
    assert "2330" in by and by["2330"]["count"] >= 2
    assert "2317" not in {x["code"] for x in tw["hotStocks"]} and "2317" not in by    # 不看鴻海
    assert captured["chain"] == tw["aiChain"]
    assert all(h.get("published") == "10-01 17:00" for r in tw["aiChain"] for h in r["headlines"])  # AI 供應鏈標題帶發布日期時間


def test_twse_material_parse(monkeypatch=None):
    class R:
        def raise_for_status(self): pass
        def json(self):
            return [{"公司代號": "3711", "公司名稱": "日月光投控", "主旨 ": "代子公司公告\r\n取得設備", "發言日期": "1151105", "發言時間": "65311"},
                    {"公司代號": "7827", "公司名稱": "漢康-KY創", "主旨 ": "新藥", "發言日期": "1151105", "發言時間": "65311"}]
    orig = tn.requests.get
    tn.requests.get = lambda *a, **k: R()
    try:
        out = tn.fetch_twse_material()
    finally:
        tn.requests.get = orig
    assert len(out) == 1 and out[0]["stocks"] == ["3711"] and "代子公司公告 取得設備" in out[0]["title"]
    assert out[0]["published"].strftime("%Y-%m-%d %H:%M") == "2026-11-05 06:53"


def test_routine_filings_not_scored_or_briefed():
    def twse():
        return [dict(item("貿聯-KY（3665）重大訊息：公告本公司115年10月份自結合併營收", source="證交所重大訊息", stocks=["3665"]), routine=True),
                dict(item("穎崴（6515）重大訊息：澄清媒體報導", source="證交所重大訊息", stocks=["6515"]), routine=True)]
    sent = []
    tw = tn.build(NOW, cnyes=fake_cnyes, yahoo=lambda: [], llm=lambda t: (sent.extend(t), [0.6] * len(t))[1],
                  brief_fn=lambda *a: None, names=lambda: {}, extra=lambda: [], twse=twse)
    assert not any("重大訊息" in t for t in sent)
    by = {r["code"]: r for r in tw["aiChain"]}
    assert by["3665"]["count"] == 0 and by["3665"]["filings"] == 1 and by["3665"]["avgScore"] == 0
    assert all(h["score"] == 0 for h in tw["headlines"] if "重大訊息" in h["title"])
    assert tn.ROUTINE_FILING.search("公告本公司董事會通過115年第三季合併財務報告")
    assert not tn.ROUTINE_FILING.search("公告本公司與客戶簽訂重大供貨合約")


def test_llm_raising_falls_back_to_lexicon():
    # 評分函式拋錯（例如 API 超時／限流）不能拖垮整段台股新聞：改用詞典，標題照常回傳
    def boom(titles):
        raise RuntimeError("openrouter timeout")

    tw = tn.build(NOW, cnyes=fake_cnyes, yahoo=fake_yahoo, llm=boom, brief_fn=lambda *a: None, names=lambda: {},
                  extra=lambda: [], twse=lambda: [])
    assert tw["sentimentEngine"] == "lexicon"
    assert len(tw["headlines"]) == 4
    assert tw["errors"] == []


def test_llm_scores_returns_none_when_api_raises():
    # llm_scores 的文件承諾「任何失敗都回 None」：連 _openai_chat 拋錯也要守住
    import sys
    import types

    bridge = types.ModuleType("fingpt_bridge")
    bridge.fingpt_mode = lambda: "openrouter"
    bridge._openai_chat = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("429 rate limited"))
    sys.modules["fingpt_bridge"] = bridge
    try:
        assert tn.llm_scores(["台股上漲", "外資賣超"]) is None
    finally:
        del sys.modules["fingpt_bridge"]


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
    print("ALL TESTS PASSED")
