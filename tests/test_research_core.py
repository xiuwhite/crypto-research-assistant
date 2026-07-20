import csv
import tempfile
import unittest
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from research_core import DataValidationError, infer_periods_per_year, load_bars, run_backtest


class ResearchCoreTests(unittest.TestCase):
    def make_csv(self, rows):
        handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="", delete=False)
        with handle:
            writer = csv.DictWriter(handle, fieldnames=["timestamp", "close"])
            writer.writeheader()
            writer.writerows(rows)
        self.addCleanup(Path(handle.name).unlink, missing_ok=True)
        return handle.name

    def test_rejects_non_increasing_timestamps(self):
        path = self.make_csv(
            [
                {"timestamp": "2026-01-02", "close": "100"},
                {"timestamp": "2026-01-01", "close": "101"},
            ]
        )
        with self.assertRaises(DataValidationError):
            load_bars(path)

    def test_buy_and_hold_uses_next_interval_and_cost(self):
        path = self.make_csv(
            [
                {"timestamp": "2026-01-01", "close": "100"},
                {"timestamp": "2026-01-02", "close": "110"},
                {"timestamp": "2026-01-03", "close": "99"},
            ]
        )
        result = run_backtest(
            load_bars(path),
            strategy="buy-and-hold",
            fee_bps=10,
            slippage_bps=0,
        )
        self.assertAlmostEqual(result["metrics"]["ending_equity"], 0.98901, places=8)
        self.assertEqual(result["metrics"]["trades"], 1)
        self.assertEqual(result["equity_curve"][0]["position"], 1.0)

    def test_ma_cross_stays_cash_until_slow_window_exists(self):
        path = self.make_csv(
            [
                {"timestamp": f"2026-01-{day:02d}", "close": str(100 + day)}
                for day in range(1, 7)
            ]
        )
        result = run_backtest(
            load_bars(path),
            strategy="ma-cross",
            fast=2,
            slow=4,
            fee_bps=0,
            slippage_bps=0,
        )
        self.assertEqual([p["position"] for p in result["equity_curve"][:3]], [0.0, 0.0, 0.0])
        self.assertEqual(result["equity_curve"][3]["position"], 1.0)

    def test_rejects_cost_that_can_make_equity_negative(self):
        path = self.make_csv(
            [
                {"timestamp": "2026-01-01", "close": "100"},
                {"timestamp": "2026-01-02", "close": "101"},
            ]
        )
        with self.assertRaises(ValueError):
            run_backtest(
                load_bars(path),
                strategy="buy-and-hold",
                fee_bps=10_000,
                slippage_bps=0,
            )

    def test_infers_hourly_annualization(self):
        path = self.make_csv(
            [
                {"timestamp": 1_760_000_000 + hour * 3_600, "close": 100 + hour}
                for hour in range(4)
            ]
        )
        self.assertEqual(infer_periods_per_year(load_bars(path)), 8766)


if __name__ == "__main__":
    unittest.main()
