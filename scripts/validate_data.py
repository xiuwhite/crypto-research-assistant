#!/usr/bin/env python3
"""Validate canonical crypto market CSV data."""

import argparse
import json

from research_core import DataValidationError, load_bars, validation_summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", help="CSV with timestamp and close columns")
    args = parser.parse_args()
    try:
        summary = validation_summary(load_bars(args.csv))
    except (OSError, DataValidationError) as exc:
        print(json.dumps({"valid": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

