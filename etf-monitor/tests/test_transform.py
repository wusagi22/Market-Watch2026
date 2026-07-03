"""Tests for transform and effective window length (Req #1, #2)."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from pattern.errors import PatternSearchError
from pattern.transform import apply_transform, build_transform_result
from pattern.validate import check_variance, validate_query_trading_days
from tests.conftest import make_ohlcv_df


def test_returns_effective_length_is_trading_days_minus_one(sample_full_df: pd.DataFrame) -> None:
    q_start = sample_full_df.index[250].date()
    q_end = sample_full_df.index[256].date()  # 7 trading days
    result = build_transform_result(sample_full_df, "Close", "returns", q_start, q_end)
    assert result.query.trading_days == 7
    assert result.effective_m == 6
    assert len(result.query_vec) == 6


def test_price_effective_length_equals_trading_days(sample_full_df: pd.DataFrame) -> None:
    q_start = sample_full_df.index[250].date()
    q_end = sample_full_df.index[256].date()
    result = build_transform_result(sample_full_df, "Close", "price", q_start, q_end)
    assert result.query.trading_days == 7
    assert result.effective_m == 7


def test_pct_change_drops_only_initial_nan() -> None:
    s = pd.Series([10.0, 11.0, 10.5, 12.0])
    out = apply_transform(s, "returns")
    assert len(out) == 3
    assert not out.isna().any()


def test_query_shorter_than_seven_trading_days_rejected() -> None:
    with pytest.raises(PatternSearchError) as exc:
        validate_query_trading_days(6, "returns")
    assert exc.value.code == "QUERY_TOO_SHORT"


def test_constant_query_rejected() -> None:
    with pytest.raises(PatternSearchError) as exc:
        check_variance(np.full(6, 5.0), context="Query")
    assert exc.value.code == "QUERY_VARIANCE_TOO_SMALL"


def test_nan_in_query_after_transform_rejected() -> None:
    s = pd.Series([1.0, np.nan, 3.0])
    with pytest.raises(PatternSearchError) as exc:
        apply_transform(s, "returns")
    assert exc.value.code == "NAN_IN_SERIES"


def test_search_history_excludes_query_period(sample_full_df: pd.DataFrame) -> None:
    q_start = sample_full_df.index[250].date()
    q_end = sample_full_df.index[256].date()
    result = build_transform_result(sample_full_df, "Close", "returns", q_start, q_end)
    assert result.history_price_dates[-1].date() < q_start


def test_missing_trading_rows_accepted() -> None:
    """Non-trading days absent (no row) — only actual rows used."""
    idx = pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05",
                          "2024-01-08", "2024-01-09", "2024-01-10",
                          "2024-01-11", "2024-01-12", "2024-01-16",
                          "2024-01-17", "2024-01-18", "2024-01-19", "2024-01-22",
                          "2024-01-23", "2024-01-24", "2024-01-25", "2024-01-26",
                          "2024-01-29", "2024-01-30", "2024-01-31", "2024-02-01",
                          "2024-02-02", "2024-02-05", "2024-02-06", "2024-02-07",
                          "2024-02-08", "2024-02-09", "2024-02-12", "2024-02-13"])
    close = np.linspace(100, 130, len(idx))
    df = pd.DataFrame(
        {"Open": close, "High": close, "Low": close, "Close": close, "Volume": 1e6},
        index=idx,
    )
    q_start = date(2024, 1, 29)
    q_end = date(2024, 2, 6)
    result = build_transform_result(df, "Close", "returns", q_start, q_end)
    assert result.query.trading_days == 7
