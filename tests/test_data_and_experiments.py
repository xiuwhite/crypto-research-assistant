import csv
import json
import tempfile
import unittest
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from collect_public_data import build_url, create_snapshot
from collect_binance_data import (
    build_url as build_binance_url,
    collect_snapshot as collect_binance_snapshot,
    normalize_klines,
)
from analyze_research import make_opinion
from run_experiment import create_experiment
from verify_snapshot import verify


class DataAndExperimentTests(unittest.TestCase):
    def test_binance_url_is_public_market_only(self):
        url = build_binance_url("BTCUSDT", "1d", 1_760_000_000_000, 1_760_086_400_000)
        self.assertTrue(url.startswith("https://api.binance.com/api/v3/klines?"))
        self.assertIn("symbol=BTCUSDT", url)
        vision_url = build_binance_url(
            "BTCUSDT", "1d", 1_760_000_000_000, 1_760_086_400_000,
            origin="https://data-api.binance.vision",
        )
        self.assertTrue(vision_url.startswith("https://data-api.binance.vision/api/v3/klines?"))

    def test_binance_normalization_excludes_open_kline(self):
        payload = [
            [1767225600000, "100", "104", "99", "103", "1200", 1767311999999],
            [1767312000000, "103", "105", "101", "102", "1250", 1767398399999],
            [1767398400000, "102", "106", "102", "105", "1400", 1767484799999],
        ]
        rows, excluded = normalize_klines(
            [payload], retrieved_ms=1767400000000, interval="1d"
        )
        self.assertEqual(len(rows), 2)
        self.assertEqual(excluded, 1)

    def test_binance_offline_snapshot_verifies(self):
        fixture = Path(__file__).resolve().parents[1] / "examples" / "binance_klines_fixture.json"
        with tempfile.TemporaryDirectory() as directory:
            snapshot = Path(directory) / "snapshot"
            manifest = collect_binance_snapshot(
                "BTCUSDT",
                "1d",
                "2026-01-01",
                "2026-01-05",
                snapshot,
                input_json=fixture,
            )
            self.assertEqual(manifest["provider"], "offline-binance-fixture")
            self.assertTrue(verify(snapshot)["valid"])

    def test_public_url_is_fixed_and_encoded(self):
        url = build_url("bitcoin", "usd", "2026-01-01", "2026-01-03")
        self.assertTrue(url.startswith("https://api.coingecko.com/api/v3/coins/bitcoin/"))
        self.assertIn("vs_currency=usd", url)

    def test_offline_snapshot_has_matching_hashes(self):
        raw = json.dumps({"prices": [[1767225600000, 100], [1767312000000, 101]]}).encode()
        with tempfile.TemporaryDirectory() as directory:
            manifest = create_snapshot(
                raw,
                Path(directory) / "snapshot",
                provider_url="offline:test.json",
                coin_id="bitcoin",
                currency="usd",
            )
            snapshot = Path(directory) / "snapshot"
            self.assertEqual(manifest["rows"], 2)
            self.assertTrue((snapshot / "raw.json").exists())
            self.assertTrue((snapshot / "market.csv").exists())
            self.assertEqual(manifest["provider"], "offline-fixture")
            self.assertTrue(verify(snapshot)["valid"])

    def test_snapshot_verification_detects_tampering(self):
        raw = json.dumps({"prices": [[1767225600000, 100], [1767312000000, 101]]}).encode()
        with tempfile.TemporaryDirectory() as directory:
            snapshot = Path(directory) / "snapshot"
            create_snapshot(
                raw,
                snapshot,
                provider_url="offline:test.json",
                coin_id="bitcoin",
                currency="usd",
            )
            with (snapshot / "market.csv").open("a", encoding="utf-8") as handle:
                handle.write("tampered\n")
            with self.assertRaises(ValueError):
                verify(snapshot)

    def make_market_csv(self, path: Path, rows: int = 120):
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(("timestamp", "close"))
            for day in range(rows):
                writer.writerow((1_760_000_000 + day * 86_400, 100 + day * 0.2 + (day % 7)))

    def test_experiment_is_content_addressed_and_immutable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "market.csv"
            registry = root / "experiments"
            self.make_market_csv(source)
            destination, record = create_experiment(
                source,
                registry,
                asset="TEST-USD",
                hypothesis="trend persists",
                invalidation="test does not beat benchmark",
                strategy="ma-cross",
                fast=3,
                slow=10,
            )
            self.assertEqual(destination.name, record["experiment_id"])
            self.assertTrue((destination / "data_snapshot.csv").exists())
            self.assertTrue((destination / "test_result.json").exists())
            with self.assertRaises(FileExistsError):
                create_experiment(
                    source,
                    registry,
                    asset="TEST-USD",
                    hypothesis="trend persists",
                    invalidation="test does not beat benchmark",
                    strategy="ma-cross",
                    fast=3,
                    slow=10,
                )

    def test_plain_language_opinion_is_not_a_trade_instruction(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "market.csv"
            self.make_market_csv(source, rows=180)
            result = make_opinion(
                source,
                asset="TEST-USD",
                short_window=30,
                long_window=90,
                return_window=30,
            )
            self.assertIn("观察", result["opinion"]["rating"])
            self.assertIn("不形成真实交易指令", result["opinion"]["simulation_status"])


if __name__ == "__main__":
    unittest.main()
