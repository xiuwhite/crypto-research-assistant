#!/usr/bin/env python3
"""Collect public Binance klines into a hashed, canonical market snapshot."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import statistics
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

MAX_RESPONSE_BYTES = 10 * 1024 * 1024
API_ORIGIN = "https://api.binance.com"
PUBLIC_ORIGINS = ("api.binance.com", "data-api.binance.vision")
KLINES_PATH = "/api/v3/klines"
SYMBOL_PATTERN = re.compile(r"^[A-Z0-9]{5,20}$")
INTERVALS = {
    "1m": 60_000,
    "3m": 180_000,
    "5m": 300_000,
    "15m": 900_000,
    "30m": 1_800_000,
    "1h": 3_600_000,
    "2h": 7_200_000,
    "4h": 14_400_000,
    "6h": 21_600_000,
    "8h": 28_800_000,
    "12h": 43_200_000,
    "1d": 86_400_000,
    "3d": 259_200_000,
    "1w": 604_800_000,
    "1M": None,
}


def parse_time(value: str) -> int:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"invalid ISO-8601 time: {value}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.timestamp() * 1000)


def build_url(
    symbol: str,
    interval: str,
    start_ms: int,
    end_ms: int,
    limit: int = 1000,
    origin: str = API_ORIGIN,
) -> str:
    if not SYMBOL_PATTERN.fullmatch(symbol):
        raise ValueError("symbol must contain 5-20 uppercase letters or digits")
    if interval not in INTERVALS:
        raise ValueError(f"unsupported interval: {interval}")
    parsed_origin = urllib.parse.urlparse(origin)
    if parsed_origin.scheme != "https" or parsed_origin.netloc not in PUBLIC_ORIGINS:
        raise ValueError("origin must be an allowlisted Binance public HTTPS host")
    if not 1 <= limit <= 1000:
        raise ValueError("limit must be between 1 and 1000")
    if end_ms <= start_ms:
        raise ValueError("end must be later than start")
    query = urllib.parse.urlencode(
        {
            "symbol": symbol,
            "interval": interval,
            "startTime": start_ms,
            "endTime": end_ms,
            "limit": limit,
        }
    )
    return f"{origin}{KLINES_PATH}?{query}"


def fetch(url: str, timeout: float = 30.0) -> bytes:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.netloc not in PUBLIC_ORIGINS:
        raise ValueError("only allowlisted Binance public HTTPS origins are allowed")
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "crypto-research-assistant/0.3 (research-only)"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        final = urllib.parse.urlparse(response.geturl())
        if final.scheme != "https" or final.netloc != parsed.netloc:
            raise ValueError("provider redirected outside the fixed Binance origin")
        data = response.read(MAX_RESPONSE_BYTES + 1)
    if len(data) > MAX_RESPONSE_BYTES:
        raise ValueError("provider response exceeds 10 MiB limit")
    return data


def _float(value: object, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid {label}") from exc
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{label} must be finite and positive")
    return number


def normalize_klines(
    payloads: list[list], *, retrieved_ms: int, interval: str
) -> tuple[list[tuple[str, float, float, float, float, float]], int]:
    if interval not in INTERVALS:
        raise ValueError(f"unsupported interval: {interval}")
    rows: dict[int, tuple[str, float, float, float, float, float, int]] = {}
    excluded_open = 0
    for payload in payloads:
        if not isinstance(payload, list):
            raise ValueError("Binance response must be an array")
        for index, item in enumerate(payload):
            if not isinstance(item, list) or len(item) < 7:
                raise ValueError(f"kline[{index}] is shorter than expected")
            try:
                open_ms = int(item[0])
                close_ms = int(item[6])
            except (TypeError, ValueError) as exc:
                raise ValueError(f"kline[{index}] contains invalid timestamps") from exc
            if open_ms <= 0 or close_ms < open_ms:
                raise ValueError(f"kline[{index}] contains an invalid time range")
            if close_ms >= retrieved_ms:
                excluded_open += 1
                continue
            row = (
                datetime.fromtimestamp(open_ms / 1000, tz=timezone.utc).isoformat(),
                _float(item[1], "open"),
                _float(item[2], "high"),
                _float(item[3], "low"),
                _float(item[4], "close"),
                _float(item[5], "volume"),
                close_ms,
            )
            existing = rows.get(open_ms)
            if existing is not None and existing != row:
                raise ValueError(f"conflicting duplicate kline at {open_ms}")
            rows[open_ms] = row
    if len(rows) < 2:
        raise ValueError("provider response contains fewer than two closed klines")
    normalized = [
        (timestamp, open_, high, low, close, volume)
        for timestamp, open_, high, low, close, volume, _ in (rows[key] for key in sorted(rows))
    ]
    return normalized, excluded_open


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def collect_snapshot(
    symbol: str,
    interval: str,
    start: str,
    end: str,
    output_dir: str | Path,
    *,
    timeout: float = 30.0,
    input_json: str | Path | None = None,
    origin: str = API_ORIGIN,
) -> dict:
    start_ms = parse_time(start)
    end_ms = parse_time(end)
    if end_ms <= start_ms:
        raise ValueError("end must be later than start")
    output = Path(output_dir)
    if output.exists() and any(output.iterdir()):
        raise FileExistsError(f"snapshot directory is not empty: {output}")

    requests: list[str] = []
    responses: list[list] = []
    if input_json is not None:
        try:
            payload = json.loads(Path(input_json).read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError("offline Binance fixture is not valid JSON") from exc
        requests.append(f"offline:{Path(input_json).name}")
        responses.append(payload)
        provider = "offline-binance-fixture"
    else:
        cursor = start_ms
        interval_ms = INTERVALS[interval]
        while cursor < end_ms:
            url = build_url(symbol, interval, cursor, end_ms, limit=1000, origin=origin)
            raw = fetch(url, timeout)
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError("Binance response is not valid JSON") from exc
            requests.append(url)
            responses.append(payload)
            if not payload:
                break
            try:
                last_open = int(payload[-1][0])
            except (IndexError, TypeError, ValueError) as exc:
                raise ValueError("Binance response has no valid last open time") from exc
            next_cursor = last_open + (interval_ms or 1)
            if next_cursor <= cursor:
                raise ValueError("Binance pagination did not advance")
            cursor = next_cursor
            if len(payload) < 1000:
                break
        provider = "binance-public-market-api"

    retrieved_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    rows, excluded_open = normalize_klines(
        responses, retrieved_ms=retrieved_ms, interval=interval
    )
    epochs = [datetime.fromisoformat(row[0]).timestamp() for row in rows]
    observed_interval = statistics.median(
        current - previous for previous, current in zip(epochs, epochs[1:])
    )
    output.mkdir(parents=True, exist_ok=True)
    raw_path = output / "raw.json"
    csv_path = output / "market.csv"
    manifest_path = output / "manifest.json"
    raw = json.dumps(
        {
            "provider": provider,
            "provider_origin": origin,
            "retrieved_at": datetime.fromtimestamp(retrieved_ms / 1000, tz=timezone.utc).isoformat(),
            "requests": requests,
            "responses": responses,
        },
        ensure_ascii=False,
        indent=2,
    ).encode("utf-8")
    raw_path.write_bytes(raw + b"\n")
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("timestamp", "open", "high", "low", "close", "volume"))
        writer.writerows(rows)
    csv_bytes = csv_path.read_bytes()
    manifest = {
        "schema_version": "1.0",
        "provider": provider,
        "provider_origin": origin,
        "symbol": symbol,
        "interval": interval,
        "requested_start": start,
        "requested_end": end,
        "retrieved_at": datetime.fromtimestamp(retrieved_ms / 1000, tz=timezone.utc).isoformat(),
        "rows": len(rows),
        "excluded_open_klines": excluded_open,
        "start": rows[0][0],
        "end": rows[-1][0],
        "observed_interval_seconds": observed_interval,
        "request_count": len(requests),
        "files": {
            "raw.json": {"sha256": digest(raw + b"\n"), "bytes": len(raw) + 1},
            "market.csv": {"sha256": digest(csv_bytes), "bytes": len(csv_bytes)},
        },
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--interval", default="1d", choices=sorted(INTERVALS))
    parser.add_argument("--start", required=True, help="ISO-8601 start")
    parser.add_argument("--end", required=True, help="ISO-8601 end")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--input-json", help="offline Binance kline fixture; disables network")
    parser.add_argument(
        "--origin",
        default=API_ORIGIN,
        choices=(API_ORIGIN, "https://data-api.binance.vision"),
        help="allowlisted Binance public market-data origin",
    )
    args = parser.parse_args()
    try:
        manifest = collect_snapshot(
            args.symbol.upper(),
            args.interval,
            args.start,
            args.end,
            args.output_dir,
            timeout=args.timeout,
            input_json=args.input_json,
            origin=args.origin,
        )
    except (OSError, ValueError, FileExistsError, urllib.error.URLError) as exc:
        parser.error(str(exc))
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
