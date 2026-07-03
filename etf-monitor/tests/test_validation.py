"""Tests for input validation and limits (Req #5, #10)."""

from __future__ import annotations

import pytest

from pattern.errors import PatternSearchError
from pattern.types import SearchConfig
from pattern.validate import validate_config, validate_transformed_lengths
from pattern.transform import build_transform_result
from tests.conftest import make_ohlcv_df


def test_invalid_top_k() -> None:
    cfg = SearchConfig(
        symbol="X",
        query_start=__import__("datetime").date(2024, 1, 2),
        query_end=__import__("datetime").date(2024, 1, 10),
        top_k=0,
    )
    with pytest.raises(PatternSearchError) as exc:
        validate_config(cfg)
    assert exc.value.code == "INVALID_TOP_K"


def test_query_start_after_end() -> None:
    cfg = SearchConfig(
        symbol="X",
        query_start=__import__("datetime").date(2024, 2, 1),
        query_end=__import__("datetime").date(2024, 1, 1),
    )
    with pytest.raises(PatternSearchError) as exc:
        validate_config(cfg)
    assert exc.value.code == "INVALID_QUERY_DATES"


def test_insufficient_history_ratio() -> None:
    df = make_ohlcv_df("2024-01-01", 27)
    q_start = df.index[20].date()
    q_end = df.index[26].date()
    result = build_transform_result(df, "Close", "returns", q_start, q_end)
    with pytest.raises(PatternSearchError) as exc:
        validate_transformed_lengths(result, top_k=3)
    assert exc.value.code == "INSUFFICIENT_HISTORY"


def test_price_mode_seven_day_minimum() -> None:
    df = make_ohlcv_df("2024-01-01", 100)
    q_start = df.index[80].date()
    q_end = df.index[86].date()
    result = build_transform_result(df, "Close", "price", q_start, q_end)
    validate_transformed_lengths(result, top_k=3)
    assert result.effective_m == 7
