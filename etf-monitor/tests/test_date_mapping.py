"""Tests for public date mapping (Req #3) — internal indices must not leak."""

from __future__ import annotations

import numpy as np

from pattern.search import pick_top_k_matches, _profile_index_to_dates
from pattern.types import QueryWindow, TransformResult
from tests.conftest import make_ohlcv_df


def test_public_dates_use_original_query_calendar() -> None:
    df = make_ohlcv_df("2024-01-01", 120)
    q_start = df.index[100].date()
    q_end = df.index[106].date()

    from pattern.transform import build_transform_result

    result = build_transform_result(df, "Close", "returns", q_start, q_end)
    assert result.query.start_date == q_start
    assert result.query.end_date == q_end


def test_returns_mode_match_spans_query_trading_days() -> None:
    """Match dates cover n price days while internal m = n-1 returns."""
    df = make_ohlcv_df("2024-01-01", 120)
    q_start = df.index[100].date()
    q_end = df.index[106].date()

    from pattern.transform import build_transform_result
    from pattern.search import compute_distance_profile

    result = build_transform_result(df, "Close", "returns", q_start, q_end)
    distances, _ = compute_distance_profile(result)
    matches = pick_top_k_matches(distances, result, top_k=1)

    assert len(matches) == 1
    m = matches[0]
    n_days = (m.end_date - m.start_date).days
    assert result.query.trading_days == 7
    assert m.start_date < q_start
    assert m.end_date < q_start


def test_profile_index_maps_to_inclusive_price_dates() -> None:
    df = make_ohlcv_df("2024-01-01", 50)
    search_dates = df.index[:30].values
    start, end = _profile_index_to_dates(5, search_dates, query_trading_days=7)
    assert start == df.index[5].date()
    assert end == df.index[11].date()


def test_response_json_has_no_internal_indices() -> None:
    from pattern.pipeline import find_similar_patterns
    from pattern.types import SearchConfig

    rng = np.random.default_rng(1)
    prices = 100 + np.cumsum(rng.normal(0, 0.3, 200))
    df = make_ohlcv_df("2023-01-01", 200, close=prices)

    # Monkeypatch pipeline path via direct module calls instead of network
    from pattern import pipeline as pl

    original_fetch = pl.fetch_ohlcv
    pl.fetch_ohlcv = lambda sym, s, e: df  # type: ignore[assignment]

    try:
        cfg = SearchConfig(
            symbol="TEST",
            query_start=df.index[170].date(),
            query_end=df.index[176].date(),
            transform="returns",
            top_k=2,
        )
        out = find_similar_patterns(cfg)
    finally:
        pl.fetch_ohlcv = original_fetch

    assert out["ok"] is True
    blob = str(out)
    assert "profileIndex" not in blob
    assert "profile_index" not in blob
    for m in out["matches"]:
        assert "startDate" in m
        assert "endDate" in m
        assert set(m.keys()) <= {"rank", "startDate", "endDate", "distance", "betterThanPct", "percentileRank"}
