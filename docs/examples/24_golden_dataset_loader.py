"""Example 24: Load the curated product value golden dataset JSONL fixture."""

from __future__ import annotations

import json
from pathlib import Path


def main() -> None:
    """Verify golden dataset JSONL records load cleanly."""
    path = Path("tests/fixtures/golden_datasets/product_value_v1.jsonl")
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    assert len(records) >= 250
    print(f"Loaded {len(records)} golden dataset records from {path}")


if __name__ == "__main__":
    main()
