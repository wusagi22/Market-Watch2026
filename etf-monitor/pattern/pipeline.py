"""Pattern search orchestration."""

from __future__ import annotations

from datetime import date
from typing import Any

from pattern.errors import PatternSearchError
from pattern.fetch import fetch_ohlcv
from pattern.response import build_error_response, build_success_response
from pattern.search import compute_distance_profile, pick_top_k_matches
from pattern.transform import build_transform_result
from pattern.types import SearchConfig
from pattern.validate import (
    check_variance,
    history_start_date,
    validate_config,
    validate_transformed_lengths,
)


def find_similar_patterns(config: SearchConfig) -> dict[str, Any]:
    """Run full pipeline; returns public JSON (success or structured error)."""
    try:
        validate_config(config)

        hist_start = history_start_date(config.query_start, config.history_years)
        full_df = fetch_ohlcv(config.symbol, hist_start, config.query_end)

        query_dates = full_df.index.date
        if config.query_start not in query_dates:
            raise PatternSearchError(
                code="INVALID_QUERY_DATES",
                message="query_start is not a trading day in fetched history.",
                error_field="query",
                details={"queryStart": config.query_start.isoformat()},
            )
        if config.query_end not in query_dates:
            raise PatternSearchError(
                code="INVALID_QUERY_DATES",
                message="query_end is not a trading day in fetched history.",
                error_field="query",
                details={"queryEnd": config.query_end.isoformat()},
            )

        result = build_transform_result(
            full_df,
            config.input_series,
            config.transform,
            config.query_start,
            config.query_end,
        )
        validate_transformed_lengths(result, config.top_k)
        check_variance(result.query_vec, context="Query")

        distances, diagnostics = compute_distance_profile(result)
        if diagnostics.valid_candidate_count == 0:
            raise PatternSearchError(
                code="INSUFFICIENT_CANDIDATES",
                message="No valid candidate windows after NaN/variance filtering.",
                field="history",
                details={"skippedWindows": diagnostics.skipped_windows},
            )

        matches = pick_top_k_matches(distances, result, config.top_k)
        return build_success_response(config, result, distances, diagnostics, matches)

    except PatternSearchError as exc:
        return build_error_response(exc)


def parse_date(value: str) -> date:
    return date.fromisoformat(value)
