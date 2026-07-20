#!/usr/bin/env python3
"""Run a no-leverage, long-or-cash crypto strategy backtest."""

import argparse
import json

from research_core import DataValidationError, load_bars, run_backtest, write_json


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", help="validated market CSV")
    parser.add_argument(
        "--strategy",
        choices=("buy-and-hold", "ma-cross", "momentum"),
        default="buy-and-hold",
    )
    parser.add_argument("--fast", type=int, default=7)
    parser.add_argument("--slow", type=int, default=30)
    parser.add_argument("--lookback", type=int, default=14)
    parser.add_argument("--fee-bps", type=float, default=10.0)
    parser.add_argument("--slippage-bps", type=float, default=5.0)
    parser.add_argument(
        "--periods-per-year",
        type=int,
        help="annualization factor; defaults to inference from median timestamp interval",
    )
    parser.add_argument("--output", help="write full result JSON to this path")
    args = parser.parse_args()
    try:
        result = run_backtest(
            load_bars(args.csv),
            strategy=args.strategy,
            fast=args.fast,
            slow=args.slow,
            lookback=args.lookback,
            fee_bps=args.fee_bps,
            slippage_bps=args.slippage_bps,
            periods_per_year=args.periods_per_year,
        )
        if args.strategy != "buy-and-hold":
            benchmark = run_backtest(
                load_bars(args.csv),
                strategy="buy-and-hold",
                fee_bps=args.fee_bps,
                slippage_bps=args.slippage_bps,
                periods_per_year=args.periods_per_year,
            )
            result["benchmark"] = {
                "name": "buy-and-hold",
                "metrics": benchmark["metrics"],
            }
    except (OSError, DataValidationError, ValueError) as exc:
        parser.error(str(exc))
    if args.output:
        write_json(result, args.output)
    summary = {
        "data": result["data"],
        "strategy": result["strategy"],
        "assumptions": result["assumptions"],
        "metrics": result["metrics"],
        "benchmark": result.get("benchmark"),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
