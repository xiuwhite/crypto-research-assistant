#!/usr/bin/env python3
"""Dependency-free data validation and conservative backtest primitives."""

from __future__ import annotations

import csv
import json
import math
import statistics
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Sequence


@dataclass(frozen=True)
class Bar:
    timestamp: str
    close: float
    open: float | None = None
    high: float | None = None
    low: float | None = None
    volume: float | None = None


class DataValidationError(ValueError):
    """Raised when market data cannot be safely analyzed."""


def _number(row: dict[str, str], key: str, line: int) -> float | None:
    raw = row.get(key, "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError as exc:
        raise DataValidationError(f"line {line}: {key} is not numeric") from exc
    if not math.isfinite(value):
        raise DataValidationError(f"line {line}: {key} must be finite")
    return value


def _timestamp_key(raw: str, line: int) -> float:
    value = raw.strip()
    if not value:
        raise DataValidationError(f"line {line}: timestamp is empty")
    try:
        return float(value)
    except ValueError:
        pass
    try:
        normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
        parsed = datetime.fromisoformat(normalized)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    except ValueError as exc:
        raise DataValidationError(
            f"line {line}: timestamp must be Unix time or ISO-8601"
        ) from exc


def load_bars(path: str | Path) -> list[Bar]:
    source = Path(path)
    with source.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fields = set(reader.fieldnames or [])
        missing = {"timestamp", "close"} - fields
        if missing:
            raise DataValidationError(
                "missing required columns: " + ", ".join(sorted(missing))
            )

        bars: list[Bar] = []
        previous_key: float | None = None
        for line, row in enumerate(reader, start=2):
            timestamp = row.get("timestamp", "").strip()
            key = _timestamp_key(timestamp, line)
            if previous_key is not None and key <= previous_key:
                raise DataValidationError(
                    f"line {line}: timestamps must be strictly increasing"
                )
            previous_key = key

            close = _number(row, "close", line)
            if close is None or close <= 0:
                raise DataValidationError(f"line {line}: close must be positive")
            open_ = _number(row, "open", line)
            high = _number(row, "high", line)
            low = _number(row, "low", line)
            volume = _number(row, "volume", line)
            for name, value in (("open", open_), ("high", high), ("low", low)):
                if value is not None and value <= 0:
                    raise DataValidationError(f"line {line}: {name} must be positive")
            if volume is not None and volume < 0:
                raise DataValidationError(f"line {line}: volume cannot be negative")
            present = [value for value in (open_, close, low) if value is not None]
            if high is not None and present and high < max(present):
                raise DataValidationError(f"line {line}: high is below OHLC values")
            present = [value for value in (open_, close, high) if value is not None]
            if low is not None and present and low > min(present):
                raise DataValidationError(f"line {line}: low is above OHLC values")
            bars.append(Bar(timestamp, close, open_, high, low, volume))

    if len(bars) < 2:
        raise DataValidationError("at least two data rows are required")
    return bars


def strategy_function(
    name: str, *, fast: int, slow: int, lookback: int
) -> Callable[[Sequence[float]], float]:
    if name == "buy-and-hold":
        return lambda closes: 1.0
    if name == "ma-cross":
        if fast < 1 or slow < 2 or fast >= slow:
            raise ValueError("ma-cross requires 1 <= fast < slow")

        def ma_cross(closes: Sequence[float]) -> float:
            if len(closes) < slow:
                return 0.0
            fast_mean = statistics.fmean(closes[-fast:])
            slow_mean = statistics.fmean(closes[-slow:])
            return float(fast_mean > slow_mean)

        return ma_cross
    if name == "momentum":
        if lookback < 1:
            raise ValueError("momentum lookback must be positive")

        def momentum(closes: Sequence[float]) -> float:
            if len(closes) <= lookback:
                return 0.0
            return float(closes[-1] > closes[-lookback - 1])

        return momentum
    raise ValueError(f"unsupported strategy: {name}")


def infer_periods_per_year(bars: Sequence[Bar]) -> int:
    intervals = [
        _timestamp_key(current.timestamp, index + 2)
        - _timestamp_key(previous.timestamp, index + 1)
        for index, (previous, current) in enumerate(zip(bars, bars[1:]))
    ]
    median_seconds = statistics.median(intervals)
    if median_seconds <= 0:
        raise ValueError("cannot infer annualization from non-positive intervals")
    return max(1, round(365.25 * 24 * 60 * 60 / median_seconds))


def _max_drawdown(equity: Sequence[float]) -> float:
    peak = equity[0]
    worst = 0.0
    for value in equity:
        peak = max(peak, value)
        worst = min(worst, value / peak - 1.0)
    return worst


def run_backtest(
    bars: Sequence[Bar],
    *,
    strategy: str,
    fast: int = 7,
    slow: int = 30,
    lookback: int = 14,
    fee_bps: float = 10.0,
    slippage_bps: float = 5.0,
    periods_per_year: int | None = None,
) -> dict:
    if fee_bps < 0 or slippage_bps < 0:
        raise ValueError("fees and slippage cannot be negative")
    if fee_bps + slippage_bps >= 10_000:
        raise ValueError("combined fees and slippage must be below 10000 bps")
    annualization_source = "explicit" if periods_per_year is not None else "inferred-from-median-interval"
    if periods_per_year is None:
        periods_per_year = infer_periods_per_year(bars)
    if periods_per_year < 1:
        raise ValueError("periods_per_year must be positive")

    decide = strategy_function(strategy, fast=fast, slow=slow, lookback=lookback)
    cost_rate = (fee_bps + slippage_bps) / 10_000.0
    equity = 1.0
    position = 0.0
    turnover = 0.0
    trades = 0
    closes: list[float] = []
    curve: list[dict] = []
    period_returns: list[float] = []

    for index, bar in enumerate(bars):
        before = equity
        if index:
            equity *= 1.0 + position * (bar.close / bars[index - 1].close - 1.0)
        closes.append(bar.close)
        desired = decide(closes)
        change = abs(desired - position)
        if change:
            equity *= 1.0 - change * cost_rate
            turnover += change
            trades += 1
        position = desired
        period_returns.append(equity / before - 1.0)
        curve.append(
            {
                "timestamp": bar.timestamp,
                "close": bar.close,
                "position": position,
                "equity": equity,
            }
        )

    elapsed = max(len(bars) - 1, 1)
    total_return = equity - 1.0
    annualized_return = equity ** (periods_per_year / elapsed) - 1.0
    usable_returns = period_returns[1:]
    volatility = (
        statistics.stdev(usable_returns) * math.sqrt(periods_per_year)
        if len(usable_returns) >= 2
        else 0.0
    )
    mean_return = statistics.fmean(usable_returns) if usable_returns else 0.0
    period_std = statistics.stdev(usable_returns) if len(usable_returns) >= 2 else 0.0
    sharpe = mean_return / period_std * math.sqrt(periods_per_year) if period_std else None

    return {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "data": {
            "start": bars[0].timestamp,
            "end": bars[-1].timestamp,
            "rows": len(bars),
        },
        "strategy": {
            "name": strategy,
            "fast": fast if strategy == "ma-cross" else None,
            "slow": slow if strategy == "ma-cross" else None,
            "lookback": lookback if strategy == "momentum" else None,
            "positioning": "long-or-cash; signal at close applies to next interval",
        },
        "assumptions": {
            "fee_bps": fee_bps,
            "slippage_bps": slippage_bps,
            "periods_per_year": periods_per_year,
            "periods_per_year_source": annualization_source,
            "initial_equity": 1.0,
            "leverage": 1.0,
        },
        "metrics": {
            "ending_equity": equity,
            "total_return": total_return,
            "annualized_return": annualized_return,
            "annualized_volatility": volatility,
            "sharpe_zero_rate": sharpe,
            "max_drawdown": _max_drawdown([point["equity"] for point in curve]),
            "trades": trades,
            "turnover": turnover,
        },
        "equity_curve": curve,
    }


def write_json(result: dict, path: str | Path) -> None:
    Path(path).write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def validation_summary(bars: Sequence[Bar]) -> dict:
    complete_ohlcv = sum(
        all(value is not None for value in (bar.open, bar.high, bar.low, bar.volume))
        for bar in bars
    )
    return {
        "valid": True,
        "rows": len(bars),
        "start": bars[0].timestamp,
        "end": bars[-1].timestamp,
        "complete_ohlcv_rows": complete_ohlcv,
        "first_bar": asdict(bars[0]),
        "last_bar": asdict(bars[-1]),
    }
