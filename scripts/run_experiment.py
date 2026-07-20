#!/usr/bin/env python3
"""Register an immutable train/out-of-sample strategy experiment."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from research_core import (
    DataValidationError,
    infer_periods_per_year,
    load_bars,
    run_backtest,
    write_json,
)

SYSTEM_VERSION = "0.3.0"


def file_digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def create_experiment(
    csv_path: str | Path,
    registry: str | Path,
    *,
    asset: str,
    hypothesis: str,
    invalidation: str,
    strategy: str,
    train_ratio: float = 0.7,
    fast: int = 7,
    slow: int = 30,
    lookback: int = 14,
    fee_bps: float = 10.0,
    slippage_bps: float = 5.0,
    periods_per_year: int | None = None,
    min_partition_rows: int = 30,
) -> tuple[Path, dict]:
    source = Path(csv_path).resolve()
    bars = load_bars(source)
    if not 0.5 <= train_ratio <= 0.9:
        raise ValueError("train-ratio must be between 0.5 and 0.9")
    split = int(len(bars) * train_ratio)
    if min_partition_rows < 2:
        raise ValueError("min-partition-rows must be at least 2")
    strategy_minimum = slow if strategy == "ma-cross" else lookback + 1 if strategy == "momentum" else 2
    minimum = max(min_partition_rows, strategy_minimum)
    if split < minimum or len(bars) - split < minimum:
        raise ValueError(
            f"both partitions need at least {minimum} rows for strategy {strategy}"
        )
    if not asset.strip() or not hypothesis.strip() or not invalidation.strip():
        raise ValueError("asset, hypothesis, and invalidation must be non-empty")
    annualization_source = "explicit" if periods_per_year is not None else "inferred-from-median-interval"
    if periods_per_year is None:
        periods_per_year = infer_periods_per_year(bars)

    script_dir = Path(__file__).resolve().parent
    config = {
        "system_version": SYSTEM_VERSION,
        "asset": asset.strip(),
        "hypothesis": hypothesis.strip(),
        "invalidation": invalidation.strip(),
        "strategy": strategy,
        "train_ratio": train_ratio,
        "fast": fast,
        "slow": slow,
        "lookback": lookback,
        "fee_bps": fee_bps,
        "slippage_bps": slippage_bps,
        "periods_per_year": periods_per_year,
        "periods_per_year_source": annualization_source,
        "min_partition_rows": min_partition_rows,
        "data_sha256": file_digest(source),
        "code_sha256": {
            "research_core.py": file_digest(script_dir / "research_core.py"),
            "run_experiment.py": file_digest(script_dir / "run_experiment.py"),
        },
    }
    identity = hashlib.sha256(
        json.dumps(config, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    destination = Path(registry) / identity
    if destination.exists():
        raise FileExistsError(f"experiment already exists and will not be overwritten: {identity}")

    train = run_backtest(
        bars[:split],
        strategy=strategy,
        fast=fast,
        slow=slow,
        lookback=lookback,
        fee_bps=fee_bps,
        slippage_bps=slippage_bps,
        periods_per_year=periods_per_year,
    )
    test = run_backtest(
        bars[split:],
        strategy=strategy,
        fast=fast,
        slow=slow,
        lookback=lookback,
        fee_bps=fee_bps,
        slippage_bps=slippage_bps,
        periods_per_year=periods_per_year,
    )
    train_benchmark = run_backtest(
        bars[:split],
        strategy="buy-and-hold",
        fee_bps=fee_bps,
        slippage_bps=slippage_bps,
        periods_per_year=periods_per_year,
    )
    test_benchmark = run_backtest(
        bars[split:],
        strategy="buy-and-hold",
        fee_bps=fee_bps,
        slippage_bps=slippage_bps,
        periods_per_year=periods_per_year,
    )
    for result in (train, test, train_benchmark, test_benchmark):
        result["assumptions"]["periods_per_year_source"] = annualization_source
    train["benchmark"] = {"name": "buy-and-hold", "metrics": train_benchmark["metrics"]}
    test["benchmark"] = {"name": "buy-and-hold", "metrics": test_benchmark["metrics"]}

    record = {
        "schema_version": "1.0",
        "experiment_id": identity,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "config": config,
        "split": {
            "method": "chronological independent partitions",
            "index": split,
            "train_rows": split,
            "test_rows": len(bars) - split,
            "train_end": bars[split - 1].timestamp,
            "test_start": bars[split].timestamp,
            "warning": "The test partition initializes strategy state independently; its warm-up occurs inside the test period.",
        },
        "artifacts": {},
        "summary": {
            "train_total_return": train["metrics"]["total_return"],
            "train_benchmark_return": train_benchmark["metrics"]["total_return"],
            "test_total_return": test["metrics"]["total_return"],
            "test_benchmark_return": test_benchmark["metrics"]["total_return"],
            "test_excess_return": test["metrics"]["total_return"] - test_benchmark["metrics"]["total_return"],
            "test_max_drawdown": test["metrics"]["max_drawdown"],
        },
    }

    destination.mkdir(parents=True)
    shutil.copyfile(source, destination / "data_snapshot.csv")
    write_json(train, destination / "train_result.json")
    write_json(test, destination / "test_result.json")
    record["artifacts"] = {
        name: {"file": filename, "sha256": file_digest(destination / filename)}
        for name, filename in (
            ("data_snapshot", "data_snapshot.csv"),
            ("train_result", "train_result.json"),
            ("test_result", "test_result.json"),
        )
    }
    write_json(record, destination / "experiment.json")
    return destination, record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv")
    parser.add_argument("--registry", required=True)
    parser.add_argument("--asset", required=True)
    parser.add_argument("--hypothesis", required=True)
    parser.add_argument("--invalidation", required=True)
    parser.add_argument("--strategy", choices=("buy-and-hold", "ma-cross", "momentum"), required=True)
    parser.add_argument("--train-ratio", type=float, default=0.7)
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
    parser.add_argument("--min-partition-rows", type=int, default=30)
    args = parser.parse_args()
    try:
        destination, record = create_experiment(
            args.csv,
            args.registry,
            asset=args.asset,
            hypothesis=args.hypothesis,
            invalidation=args.invalidation,
            strategy=args.strategy,
            train_ratio=args.train_ratio,
            fast=args.fast,
            slow=args.slow,
            lookback=args.lookback,
            fee_bps=args.fee_bps,
            slippage_bps=args.slippage_bps,
            periods_per_year=args.periods_per_year,
            min_partition_rows=args.min_partition_rows,
        )
    except (OSError, DataValidationError, ValueError, FileExistsError) as exc:
        parser.error(str(exc))
    print(json.dumps({"directory": str(destination), **record}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
