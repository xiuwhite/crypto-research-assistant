#!/usr/bin/env python3
"""Collect a read-only CoinGecko price snapshot or normalize an offline fixture."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import statistics
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

MAX_RESPONSE_BYTES = 50 * 1024 * 1024
API_ORIGIN = "https://api.coingecko.com"
ID_PATTERN = re.compile(r"^[a-z0-9-]+$")
CURRENCY_PATTERN = re.compile(r"^[a-z0-9]+$")


def parse_time(value: str) -> int:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"invalid ISO-8601 time: {value}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.timestamp())


def build_url(coin_id: str, currency: str, start: str, end: str) -> str:
    if not ID_PATTERN.fullmatch(coin_id):
        raise ValueError("coin-id must contain lowercase letters, digits, or hyphens")
    if not CURRENCY_PATTERN.fullmatch(currency):
        raise ValueError("vs-currency must contain lowercase letters or digits")
    start_time = parse_time(start)
    end_time = parse_time(end)
    if end_time <= start_time:
        raise ValueError("end must be later than start")
    query = urllib.parse.urlencode(
        {"vs_currency": currency, "from": start_time, "to": end_time}
    )
    return (
        f"{API_ORIGIN}/api/v3/coins/{urllib.parse.quote(coin_id)}/"
        f"market_chart/range?{query}"
    )


def fetch(url: str, timeout: float = 30.0) -> bytes:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.netloc != "api.coingecko.com":
        raise ValueError("only the fixed CoinGecko HTTPS origin is allowed")
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "crypto-research-assistant/0.2 (research-only)"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        final = urllib.parse.urlparse(response.geturl())
        if final.scheme != "https" or final.netloc != "api.coingecko.com":
            raise ValueError("provider redirected outside the fixed CoinGecko HTTPS origin")
        data = response.read(MAX_RESPONSE_BYTES + 1)
    if len(data) > MAX_RESPONSE_BYTES:
        raise ValueError("provider response exceeds 50 MiB limit")
    return data


def normalize_prices(raw: bytes) -> list[tuple[str, float]]:
    try:
        payload = json.loads(raw)
        prices = payload["prices"]
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ValueError("provider payload must contain a JSON prices array") from exc
    if not isinstance(prices, list):
        raise ValueError("prices must be an array")

    normalized: dict[int, float] = {}
    for index, item in enumerate(prices):
        if not isinstance(item, list) or len(item) < 2:
            raise ValueError(f"prices[{index}] must contain timestamp and price")
        try:
            milliseconds = int(item[0])
            price = float(item[1])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"prices[{index}] contains invalid numbers") from exc
        if milliseconds <= 0 or not (0 < price < float("inf")):
            raise ValueError(f"prices[{index}] contains an invalid timestamp or price")
        if milliseconds in normalized:
            raise ValueError(f"duplicate provider timestamp at prices[{index}]")
        normalized[milliseconds] = price
    if len(normalized) < 2:
        raise ValueError("provider payload must contain at least two prices")

    return [
        (
            datetime.fromtimestamp(milliseconds / 1000, tz=timezone.utc).isoformat(),
            normalized[milliseconds],
        )
        for milliseconds in sorted(normalized)
    ]


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def create_snapshot(
    raw: bytes,
    output_dir: str | Path,
    *,
    provider_url: str,
    coin_id: str,
    currency: str,
) -> dict:
    output = Path(output_dir)
    if output.exists() and any(output.iterdir()):
        raise FileExistsError(f"snapshot directory is not empty: {output}")
    output.mkdir(parents=True, exist_ok=True)
    rows = normalize_prices(raw)
    epochs = [datetime.fromisoformat(timestamp).timestamp() for timestamp, _ in rows]
    observed_interval = statistics.median(
        current - previous for previous, current in zip(epochs, epochs[1:])
    )

    raw_path = output / "raw.json"
    csv_path = output / "market.csv"
    manifest_path = output / "manifest.json"
    raw_path.write_bytes(raw)
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("timestamp", "close"))
        writer.writerows(rows)
    csv_bytes = csv_path.read_bytes()
    manifest = {
        "schema_version": "1.0",
        "provider": (
            "coingecko-public-api"
            if urllib.parse.urlparse(provider_url).scheme == "https"
            and urllib.parse.urlparse(provider_url).netloc == "api.coingecko.com"
            else "offline-fixture"
        ),
        "provider_url": provider_url,
        "coin_id": coin_id,
        "vs_currency": currency,
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "rows": len(rows),
        "start": rows[0][0],
        "end": rows[-1][0],
        "observed_interval_seconds": observed_interval,
        "files": {
            "raw.json": {"sha256": digest(raw), "bytes": len(raw)},
            "market.csv": {"sha256": digest(csv_bytes), "bytes": len(csv_bytes)},
        },
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--coin-id", required=True)
    parser.add_argument("--vs-currency", default="usd")
    parser.add_argument("--start", required=True, help="ISO-8601 start")
    parser.add_argument("--end", required=True, help="ISO-8601 end")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--input-json", help="offline provider fixture; disables network")
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args()
    try:
        url = build_url(args.coin_id, args.vs_currency, args.start, args.end)
        if args.input_json:
            raw = Path(args.input_json).read_bytes()
            source = f"offline:{Path(args.input_json).name}"
        else:
            raw = fetch(url, args.timeout)
            source = url
        manifest = create_snapshot(
            raw,
            args.output_dir,
            provider_url=source,
            coin_id=args.coin_id,
            currency=args.vs_currency,
        )
    except (OSError, ValueError, FileExistsError, urllib.error.URLError) as exc:
        parser.error(str(exc))
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
