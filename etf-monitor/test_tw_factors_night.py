"""台指期夜盤列：基準要用夜盤開始前的日盤結算價，不能用夜盤之後的日盤。"""
import tw_factors as tf

TX_ROWS = [
    {"date": "2026-12-04", "trading_session": "position", "contract_date": "202612",
     "close": 40650, "settlement_price": 40682, "volume": 100000},
    # FinMind 把週五晚上的夜盤標成下一個交易日 12-07
    {"date": "2026-12-07", "trading_session": "after_market", "contract_date": "202612",
     "close": 40698, "volume": 49789},
    # 盤後跑的時候，12-07 日盤已經有資料（發生在上面那個夜盤之後）
    {"date": "2026-12-07", "trading_session": "position", "contract_date": "202612",
     "close": 38886, "settlement_price": 38890, "volume": 120000},
    {"date": "2026-12-07", "trading_session": "position", "contract_date": "202612/202701",
     "close": -40, "volume": 5},
]


def _fake_finmind(dataset, data_id, start, token=None, end=None, retries=2):
    if dataset == "TaiwanFuturesDaily":
        return TX_ROWS
    raise RuntimeError("not needed in this test")


def _fail(*a, **k):
    raise RuntimeError("not needed in this test")


def test_night_row_uses_prior_day_settlement():
    tf.finmind_fetch = _fake_finmind
    tf.yahoo_closes = _fail
    tf.tsm_postmarket = lambda: None
    snap = tf.build_snapshot()
    rows = snap["rows"] if isinstance(snap, dict) else snap
    row = next(r for r in rows if r["indicator"] == "台指期夜盤收盤")
    assert row["ok"], row
    assert row["value"] == "40,698", row
    # (40698 / 40682 - 1) = +0.04%，不是對 12-07 日盤的 +4.66%
    assert row["change"].startswith("+0.04"), row
    assert "基準日盤 2026-12-04" in row["data_date"], row


if __name__ == "__main__":
    test_night_row_uses_prior_day_settlement()
    print("ALL TESTS PASSED")
