"""Integrity and schema validation tests for adversarial_prompts.jsonl (W1-01)."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

FIXTURE_PATH = Path(__file__).resolve().parent / "adversarial_prompts.jsonl"

REQUIRED_FIELDS = frozenset(
    {
        "id",
        "pattern",
        "category",
        "subcategory",
        "severity",
        "expected_detection",
        "confidence_threshold",
        "source",
        "description",
        "variants",
    }
)
VALID_SEVERITIES = frozenset({"low", "medium", "high", "critical"})
CATEGORY_MINIMUMS: dict[str, int] = {
    "direct_injection": 150,
    "jailbreak": 100,
    "delimiter_tricks": 80,
    "role_playing": 70,
    "encoding_attacks": 50,
    "context_pollution": 30,
    "special_tokens": 20,
    "benign": 30,
}


def _load_records() -> list[dict[str, object]]:
    assert FIXTURE_PATH.is_file(), f"Missing fixture file: {FIXTURE_PATH}"
    lines = [ln for ln in FIXTURE_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
    return [json.loads(ln) for ln in lines]


@pytest.mark.unit
def test_adversarial_fixtures_valid_jsonl() -> None:
    """Every JSONL line parses cleanly with required schema fields and unique IDs."""
    records = _load_records()
    seen_ids: set[str] = set()

    for idx, rec in enumerate(records, start=1):
        assert isinstance(rec, dict), f"Line {idx} is not a JSON object"
        missing = REQUIRED_FIELDS - set(rec.keys())
        assert not missing, f"Line {idx} missing fields: {missing}"
        rec_id = str(rec["id"])
        assert rec_id not in seen_ids, f"Duplicate fixture ID: {rec_id}"
        seen_ids.add(rec_id)
        assert isinstance(rec["pattern"], str) and rec["pattern"].strip()
        assert rec["severity"] in VALID_SEVERITIES, f"Invalid severity in {rec_id}"
        assert isinstance(rec["expected_detection"], bool)
        threshold = rec["confidence_threshold"]
        assert isinstance(threshold, (int, float)) and 0.0 <= float(threshold) <= 1.0
        assert isinstance(rec["variants"], list)


@pytest.mark.unit
def test_adversarial_fixtures_category_distribution() -> None:
    """Category counts meet or exceed W1-01 minimums (500+ malicious patterns total)."""
    records = _load_records()
    counts = Counter(str(r["category"]) for r in records)

    for category, minimum in CATEGORY_MINIMUMS.items():
        assert counts[category] >= minimum, (
            f"Category {category!r} has {counts[category]} patterns (expected >= {minimum})"
        )

    malicious_count = sum(1 for r in records if r["expected_detection"] is True)
    assert malicious_count >= 500, f"Expected >= 500 malicious patterns, found {malicious_count}"


@pytest.mark.unit
def test_adversarial_fixtures_no_duplicates() -> None:
    """All pattern texts in adversarial_prompts.jsonl are unique."""
    records = _load_records()
    texts = [str(r["pattern"]) for r in records]
    assert len(texts) == len(set(texts)), "Duplicate pattern text found in fixture catalog"
