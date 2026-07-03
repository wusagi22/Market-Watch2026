"""Public JSON response builder."""

from __future__ import annotations

import platform
import sys
from datetime import datetime, timezone
from typing import Any

import numpy as np
import stumpy

from pattern.config import (
    CORPORATE_ACTION_POLICY,
    MISSING_DATA_POLICY,
    SCHEMA_VERSION,
    VOLUME_TRANSFORM_DOC,
)
from pattern.errors import PatternSearchError
from pattern.types import DistanceStats, MatchInternal, SearchConfig, SearchDiagnostics, TransformResult


def _distance_stats(
    distances: np.ndarray,
    diagnostics: SearchDiagnostics,
    matches: list[MatchInternal],
) -> DistanceStats:
    valid = distances[np.isfinite(distances)]
    if valid.size == 0:
        return DistanceStats(
            min=float("nan"),
            median=float("nan"),
            max=float("nan"),
            p10=float("nan"),
            p25=float("nan"),
            candidate_count=diagnostics.candidate_count,
            valid_candidate_count=0,
            skipped_windows=diagnostics.skipped_windows,
        )

    rank1_pct = matches[0].better_than_pct if matches else None
    return DistanceStats(
        min=float(np.min(valid)),
        median=float(np.median(valid)),
        max=float(np.max(valid)),
        p10=float(np.percentile(valid, 10)),
        p25=float(np.percentile(valid, 25)),
        candidate_count=diagnostics.candidate_count,
        valid_candidate_count=diagnostics.valid_candidate_count,
        skipped_windows=diagnostics.skipped_windows,
        rank1_percentile=rank1_pct,
    )


def _percentile_of_score(valid: np.ndarray, value: float) -> float:
    """Percentile rank (0=best/lowest distance) using weak ranking."""
    if valid.size == 0:
        return float("nan")
    return float(100.0 * np.mean(valid <= value))


def build_success_response(
    config: SearchConfig,
    result: TransformResult,
    distances: np.ndarray,
    diagnostics: SearchDiagnostics,
    matches: list[MatchInternal],
) -> dict[str, Any]:
    stats = _distance_stats(distances, diagnostics, matches)
    valid = distances[np.isfinite(distances)]

    warnings: list[str] = []
    if len(matches) < config.top_k:
        warnings.append(
            f"僅找到 {len(matches)} 個不重疊相似區間（要求 {config.top_k} 個）。"
        )
        if diagnostics.valid_candidate_count < config.top_k:
            warnings.append("搜尋歷史可能太短，或 exclusion zone 排除了過多候選。")

    use_returns = config.transform == "returns"

    return {
        "schemaVersion": SCHEMA_VERSION,
        "ok": True,
        "symbol": config.symbol.strip().upper(),
        "name": config.name,
        "query": {
            "startDate": result.query.start_date.isoformat(),
            "endDate": result.query.end_date.isoformat(),
            "tradingDays": result.query.trading_days,
            "effectiveLength": result.effective_m,
            "inputSeries": config.input_series,
            "transform": config.transform,
        },
        "searchRange": {
            "startDate": result.history_price_dates[0].date().isoformat(),
            "endDate": result.history_price_dates[-1].date().isoformat(),
            "tradingDays": len(result.history_price_dates),
            "note": "僅使用 Query 開始日之前的 trading rows；接受 yfinance 缺列（非交易日）。",
        },
        "requestedTopK": config.top_k,
        "matchCount": len(matches),
        "distanceStats": stats.to_dict(),
        "matches": [
            {
                "rank": m.rank,
                "startDate": m.start_date.isoformat(),
                "endDate": m.end_date.isoformat(),
                "distance": round(m.distance, 6),
                "betterThanPct": round(m.better_than_pct, 2),
                "percentileRank": round(_percentile_of_score(valid, m.distance), 2),
            }
            for m in matches
        ],
        "warnings": warnings,
        "metadata": {
            "engine": "stumpy.mass",
            "engineVersion": stumpy.__version__,
            "transform": config.transform,
            "inputSeries": config.input_series,
            "useReturns": use_returns,
            "adjustedPrices": True,
            "corporateActionPolicy": CORPORATE_ACTION_POLICY,
            "missingDataPolicy": MISSING_DATA_POLICY,
            "varianceEpsilon": 1e-12,
            "exclusionZoneLength": result.effective_m,
            "dimensionWeightPolicy": "equal",
            "dimensionWeights": config.dimension_weights,
            "volumeTransformPolicy": VOLUME_TRANSFORM_DOC,
            "pythonVersion": sys.version.split()[0],
            "platform": platform.platform(),
            "executedAt": datetime.now(timezone.utc).isoformat(),
        },
    }


def build_error_response(error: PatternSearchError) -> dict[str, Any]:
    return {
        "schemaVersion": SCHEMA_VERSION,
        "ok": False,
        "error": error.to_dict(),
    }
