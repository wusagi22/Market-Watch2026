"""Tests for schema, metadata, and response structure (Req #12–#14)."""

from __future__ import annotations

import numpy as np

from pattern.config import SCHEMA_VERSION
from pattern.response import build_success_response
from pattern.search import compute_distance_profile, pick_top_k_matches
from pattern.transform import build_transform_result
from pattern.types import SearchConfig, SearchDiagnostics
from tests.conftest import make_ohlcv_df


def test_schema_version_and_metadata_fields() -> None:
    rng = np.random.default_rng(2)
    prices = 100 + np.cumsum(rng.normal(0, 0.4, 200))
    df = make_ohlcv_df("2023-01-01", 200, close=prices)
    q_start = df.index[160].date()
    q_end = df.index[166].date()
    result = build_transform_result(df, "Close", "returns", q_start, q_end)
    distances, diag = compute_distance_profile(result)
    matches = pick_top_k_matches(distances, result, top_k=2)

    cfg = SearchConfig(symbol="VOO", query_start=q_start, query_end=q_end, transform="returns")
    out = build_success_response(cfg, result, distances, diag, matches)

    assert out["schemaVersion"] == SCHEMA_VERSION
    assert out["ok"] is True
    meta = out["metadata"]
    assert meta["engine"] == "stumpy.mass"
    assert meta["transform"] == "returns"
    assert meta["inputSeries"] == "Close"
    assert meta["useReturns"] is True
    assert meta["adjustedPrices"] is True
    assert meta["dimensionWeightPolicy"] == "equal"
    assert "engineVersion" in meta
    assert "seriesType" not in out["query"]
    assert out["query"]["inputSeries"] == "Close"
    assert out["query"]["transform"] == "returns"


def test_distance_stats_include_percentiles() -> None:
    rng = np.random.default_rng(4)
    prices = 100 + np.cumsum(rng.normal(0, 0.3, 180))
    df = make_ohlcv_df("2023-06-01", 180, close=prices)
    q_start = df.index[140].date()
    q_end = df.index[146].date()
    result = build_transform_result(df, "Close", "returns", q_start, q_end)
    distances, diag = compute_distance_profile(result)
    matches = pick_top_k_matches(distances, result, top_k=1)

    cfg = SearchConfig(symbol="X", query_start=q_start, query_end=q_end)
    out = build_success_response(cfg, result, distances, diag, matches)
    stats = out["distanceStats"]
    for key in ("min", "median", "max", "p10", "p25", "candidateCount", "validCandidateCount", "skippedWindows"):
        assert key in stats
    if matches:
        assert "betterThanPct" in out["matches"][0]
        assert "percentileRank" in out["matches"][0]


def test_error_response_schema() -> None:
    from pattern.errors import validation_error
    from pattern.response import build_error_response

    err = validation_error("QUERY_TOO_SHORT", "too short", field="query", tradingDays=3)
    out = build_error_response(err)
    assert out["schemaVersion"] == SCHEMA_VERSION
    assert out["ok"] is False
    assert out["error"]["code"] == "QUERY_TOO_SHORT"
