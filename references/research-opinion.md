# Plain-Language Research Opinion

Use the opinion generator to make quantitative output easier to understand without turning it into an order recommendation.

## Output categories

- `证据不足`: the sample is too short for the configured windows.
- `继续观察（价格趋势偏积极）`: at least three of four price-trend conditions are positive.
- `谨慎观察（价格趋势偏弱）`: at least three of four price-trend conditions are negative.
- `继续观察（信号混合）`: the conditions disagree.

The four conditions are latest close versus the short moving average, short moving average versus the long moving average, return-window performance, and long-window performance.

## Interpretation

- Treat the rating as a price-history summary, not a buy or sell signal.
- State confidence as low or medium because price history alone cannot establish a complete investment thesis.
- Preserve supporting and contrary evidence.
- Add fundamental, on-chain, liquidity, custody, token-supply, and regulatory evidence before increasing confidence.
- Use `simulation_status` only for a paper watchlist.
- Never derive a personalized position, entry, exit, stop, or leverage instruction from the rating.

