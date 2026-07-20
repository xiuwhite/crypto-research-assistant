# Backtest Methodology

## Canonical input

Use UTF-8 CSV with required `timestamp,close` columns and optional `open,high,low,volume`. Timestamps must be strictly increasing ISO-8601 values or Unix times. Prices must be finite and positive. Volume must be non-negative.

## Execution model

- Hold either 0% cash exposure or 100% long exposure.
- Compute the signal using data through the current close.
- Apply the new position only to the following bar-to-bar return.
- Charge `fee_bps + slippage_bps` for every unit of position change.
- Charge one unit of turnover when changing between cash and fully long.
- Use no leverage, shorting, funding, liquidation, or interest.

This convention prevents using the current closing signal to capture the return that produced that signal.

## Metrics

- Total return: ending equity minus initial equity.
- Annualized return: geometric extrapolation using periods per year. Infer it from the median timestamp interval unless the user explicitly supplies a correct value.
- Annualized volatility: sample standard deviation of periodic net returns times the square root of periods per year.
- Sharpe: mean periodic net return divided by sample standard deviation, annualized, with zero risk-free rate.
- Maximum drawdown: worst decline from a previous equity peak.
- Turnover: sum of absolute desired-position changes.

Annualized values are unstable for short samples and must not be emphasized without sufficient data. Typical factors are approximately 365 for daily data and 8766 for hourly data; verify the observed interval instead of assuming either.

## Required robustness checks

1. Compare with buy-and-hold using identical dates and costs.
2. Reserve an untouched sample for forward validation.
3. Test nearby parameters rather than reporting only the best one.
4. Test higher fees and slippage.
5. Inspect missing periods, extreme returns, and asset survivorship.
6. Record every attempted experiment, including failures.
