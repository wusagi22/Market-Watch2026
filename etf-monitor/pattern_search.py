#!/usr/bin/env python3
"""CLI for stock pattern similarity search (STUMPY MASS)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pattern.pipeline import find_similar_patterns, parse_date
from pattern.types import SearchConfig


def _default_output_path() -> Path:
    return Path(__file__).resolve().parent.parent / "docs" / "reports" / "pattern-matches.json"


def main() -> int:
    parser = argparse.ArgumentParser(description="Find similar historical price/return patterns.")
    parser.add_argument("--symbol", required=True, help="Ticker e.g. VOO, 0050.TW")
    parser.add_argument("--query-start", required=True, help="Query start date YYYY-MM-DD")
    parser.add_argument("--query-end", required=True, help="Query end date YYYY-MM-DD")
    parser.add_argument("--name", default=None, help="Display name (optional)")
    parser.add_argument(
        "--transform",
        choices=["returns", "price"],
        default="returns",
        help="returns=日報酬率型態 (default); price=調整後收盤價形狀",
    )
    parser.add_argument("--input-series", default="Close", help="v1: Close only")
    parser.add_argument("--history-years", type=int, default=5)
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="JSON output path (default: docs/reports/pattern-matches.json)",
    )
    args = parser.parse_args()

    config = SearchConfig(
        symbol=args.symbol,
        query_start=parse_date(args.query_start),
        query_end=parse_date(args.query_end),
        name=args.name,
        input_series="Close",
        transform=args.transform,
        history_years=args.history_years,
        top_k=args.top_k,
    )

    result = find_similar_patterns(config)
    out_path = args.output or _default_output_path()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
