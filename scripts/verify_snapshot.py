#!/usr/bin/env python3
"""Verify a public data snapshot manifest and canonical market CSV."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from research_core import DataValidationError, load_bars

EXPECTED_FILES = {"raw.json", "market.csv"}


def digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def verify(directory: str | Path) -> dict:
    root = Path(directory)
    manifest_path = root / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        files = manifest["files"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ValueError(f"invalid snapshot manifest: {exc}") from exc
    if set(files) != EXPECTED_FILES:
        raise ValueError("manifest must describe exactly raw.json and market.csv")

    verified = {}
    for name in sorted(EXPECTED_FILES):
        path = root / name
        expected = files[name]
        actual_size = path.stat().st_size
        actual_digest = digest(path)
        if actual_size != expected.get("bytes"):
            raise ValueError(f"size mismatch for {name}")
        if actual_digest != expected.get("sha256"):
            raise ValueError(f"SHA-256 mismatch for {name}")
        verified[name] = {"bytes": actual_size, "sha256": actual_digest}

    bars = load_bars(root / "market.csv")
    if len(bars) != manifest.get("rows"):
        raise ValueError("manifest row count does not match market.csv")
    if bars[0].timestamp != manifest.get("start") or bars[-1].timestamp != manifest.get("end"):
        raise ValueError("manifest period does not match market.csv")
    return {
        "valid": True,
        "provider": manifest.get("provider"),
        "rows": len(bars),
        "start": bars[0].timestamp,
        "end": bars[-1].timestamp,
        "verified_files": verified,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot_dir")
    args = parser.parse_args()
    try:
        result = verify(args.snapshot_dir)
    except (OSError, ValueError, DataValidationError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

