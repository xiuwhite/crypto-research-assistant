# Data Provenance and Experiment Registry

## Public snapshot

Use `collect_public_data.py` only with the fixed CoinGecko public HTTPS origin. It needs no API key and must never accept exchange credentials. For deterministic testing, pass an offline provider response with `--input-json`.

Use `collect_binance_data.py` only with an official allowlisted Binance public HTTPS origin and `/api/v3/klines` endpoint. It accepts no credentials, paginates public spot klines, rejects redirects to other hosts, and excludes klines that have not closed at retrieval time. Use its offline fixture mode for deterministic tests.

Each snapshot directory contains:

- `raw.json`: exact provider response or fixture bytes.
- `market.csv`: canonical, timestamp-sorted price data.
- `manifest.json`: provider identity, retrieval time, period, observed interval, row count, and SHA-256 hashes.

Do not edit a snapshot. Create a new directory for a new retrieval or transformation. A provider timestamp is not proof of when the system retrieved the data; use both provider data and `retrieved_at`.

Run `verify_snapshot.py` before using a stored snapshot. It checks the fixed file allowlist, byte sizes, SHA-256 hashes, canonical CSV validity, row count, and period boundaries.

## Experiment registry

Use `run_experiment.py` after fixing the hypothesis, invalidation condition, strategy, parameters, and costs. The experiment ID is derived from those values plus the input file hash. A repeated ID must fail rather than overwrite earlier evidence.

Each experiment contains:

- `data_snapshot.csv`: exact input bytes copied into the experiment.
- `experiment.json`: configuration, split boundary, artifact names, and summary.
- `train_result.json`: in-sample result and benchmark.
- `test_result.json`: out-of-sample result and benchmark.

The split is chronological and each partition requires at least 30 rows by default. Strategy state warms up independently inside each partition, so early test rows may remain in cash. This is conservative but differs from a live system carrying indicators across the boundary. Let the scripts infer `periods_per_year` from the median interval or explicitly provide a verified value; never apply 365 to hourly data.

## Interpretation rules

1. Tune only on the training partition.
2. Open the test result only after fixing the experiment configuration.
3. Do not repeatedly tune against the same test partition.
4. Require performance across nearby parameters, higher costs, and multiple market regimes.
5. Treat an out-of-sample success as evidence for further forward testing, not proof of future profitability.
