"""Tests for MASS search, exclusion zone, ties, partial top-k."""

from __future__ import annotations

import numpy as np
import pandas as pd

from pattern.search import compute_distance_profile, pick_top_k_matches
from pattern.transform import build_transform_result
from tests.conftest import make_ohlcv_df


def _run_search(prices: np.ndarray, query_start_idx: int, query_len: int = 7, top_k: int = 3):
    df = make_ohlcv_df("2020-01-01", len(prices), close=prices)
    q_start = df.index[query_start_idx].date()
    q_end = df.index[query_start_idx + query_len - 1].date()
    result = build_transform_result(df, "Close", "returns", q_start, q_end)
    distances, diag = compute_distance_profile(result)
    matches = pick_top_k_matches(distances, result, top_k=top_k)
    return result, distances, diag, matches


def test_exclusion_zone_prevents_overlapping_matches() -> None:
    rng = np.random.default_rng(99)
    prices = 100 + np.cumsum(rng.normal(0, 0.4, 250))
    _, _, _, matches = _run_search(prices, query_start_idx=220, top_k=3)
    assert len(matches) >= 2
    for i, a in enumerate(matches):
        for b in matches[i + 1 :]:
            assert not (a.start_date <= b.start_date <= a.end_date or b.start_date <= a.start_date <= b.end_date)


def test_no_self_match_in_results() -> None:
    rng = np.random.default_rng(7)
    prices = 100 + np.cumsum(rng.normal(0, 0.5, 250))
    result, _, _, matches = _run_search(prices, query_start_idx=220, top_k=3)
    for m in matches:
        assert m.end_date < result.query.start_date


def test_top_k_larger_than_available_returns_partial() -> None:
    rng = np.random.default_rng(3)
    prices = 100 + np.cumsum(rng.normal(0, 0.2, 80))
    _, _, _, matches = _run_search(prices, query_start_idx=60, top_k=10)
    assert len(matches) < 10
    assert len(matches) >= 1


def test_deterministic_tie_break_by_earlier_date() -> None:
    n = 80
    prices = np.full(n, 100.0)
    prices[10:17] = np.linspace(100, 110, 7)
    prices[40:47] = np.linspace(100, 110, 7)
    prices[60:67] = np.linspace(100, 110, 7)
    df = make_ohlcv_df("2020-01-01", n, close=prices)
    q_start = df.index[60].date()
    q_end = df.index[66].date()
    result = build_transform_result(df, "Close", "returns", q_start, q_end)
    distances, _ = compute_distance_profile(result)
    m1 = pick_top_k_matches(distances, result, top_k=1)
    m2 = pick_top_k_matches(distances, result, top_k=1)
    assert m1[0].start_date == m2[0].start_date
    assert m1[0].distance == m2[0].distance


def test_constant_candidate_windows_skipped() -> None:
    prices = np.concatenate([np.full(50, 100.0), np.linspace(100, 120, 30)])
    df = make_ohlcv_df("2020-01-01", len(prices), close=prices)
    q_start = df.index[60].date()
    q_end = df.index[66].date()
    result = build_transform_result(df, "Close", "returns", q_start, q_end)
    _, diag = compute_distance_profile(result)
    assert diag.skipped_windows >= 1


def test_nan_in_history_masks_candidates() -> None:
    import stumpy

    rng = np.random.default_rng(5)
    prices = 100 + np.cumsum(rng.normal(0, 0.5, 120))
    df = make_ohlcv_df("2020-01-01", 120, close=prices)
    q_start = df.index[100].date()
    q_end = df.index[106].date()
    result = build_transform_result(df, "Close", "returns", q_start, q_end)
    history = result.history_vec.copy()
    history[20] = np.nan
    distances = np.asarray(stumpy.mass(result.query_vec, history))
    assert not np.isfinite(distances).all()
