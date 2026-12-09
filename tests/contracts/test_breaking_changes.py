"""Offline breaking-change gate, 0% FP tests, matrix consistency, and script CLIs (W2-03)."""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest

from product_value_system.security import detect_secrets
from tests.contracts.breaking_change_detector import (
    BreakingChangeDetector,
    detect_breaking_changes_safe,
)
from tests.contracts.breaking_change_detector import main as detector_main
from tests.contracts.pact_dsl import (
    BASELINES_DIR,
    MATRIX_PATH,
    PACTS_DIR,
    SENSITIVE_HEADER_PREFIXES,
)
from tests.contracts.provider.conftest import find_interaction, load_pact_document

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
EXPECTED_PROVIDERS = ("OpenAI", "Anthropic", "Gemini", "Bedrock", "AzureOpenAI", "Ollama")

pytestmark = [pytest.mark.contract, pytest.mark.breaking_change]


def _load_script_module(script_name: str) -> ModuleType:
    """Load ``scripts/<script_name>.py`` safely under pytest ``--import-mode=importlib``."""
    path = REPO_ROOT / "scripts" / f"{script_name}.py"
    mod_name = f"pvs_contract_script_{script_name}"
    spec = importlib.util.spec_from_file_location(mod_name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    spec.loader.exec_module(module)
    return module


def _sample_contract() -> dict[str, Any]:
    """Minimal Pact v3 fixture document containing matchers on request and response."""
    return {
        "consumer": {"name": "ProductValueSystem"},
        "provider": {"name": "SampleLLM"},
        "interactions": [
            {
                "description": "a chat completion request",
                "providerStates": [{"name": "provider API is available"}],
                "request": {
                    "method": "POST",
                    "path": "/v1/chat/completions",
                    "query": {"api-version": ["2024-10-21"]},
                    "headers": {
                        "Content-Type": "application/json",
                        "Authorization": "Bearer REDACTED",
                    },
                    "body": {
                        "model": "gpt-4o-mini",
                        "temperature": 0.2,
                        "messages": [{"role": "user", "content": "Hello"}],
                    },
                    "matchingRules": {
                        "body": {
                            "$.model": {"matchers": [{"match": "type"}]},
                            "$.messages": {"matchers": [{"match": "type", "min": 2}]},
                        }
                    },
                },
                "response": {
                    "status": 200,
                    "headers": {"Content-Type": "application/json"},
                    "body": {
                        "id": "chatcmpl-123",
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": "Hi there"},
                            }
                        ],
                        "usage": {"prompt_tokens": 5, "completion_tokens": 4},
                    },
                    "matchingRules": {
                        "body": {
                            "$.id": {"matchers": [{"match": "type"}]},
                            "$.choices": {"matchers": [{"match": "type", "min": 1}]},
                            "$.choices[*].message.content": {"matchers": [{"match": "type"}]},
                            "$.usage.prompt_tokens": {"matchers": [{"match": "type"}]},
                        }
                    },
                },
            }
        ],
        "metadata": {
            "pactSpecification": {"version": "3.0.0"},
            "contractVersion": "1.0.0",
        },
    }


def _mutate(base: dict[str, Any], fn: Any) -> dict[str, Any]:
    clone = copy.deepcopy(base)
    fn(clone)
    return clone


# ---------------------------------------------------------------------------
# 1. PR Gate: compare all 6 generated contracts against committed baselines
# ---------------------------------------------------------------------------


def test_no_breaking_changes_in_contracts() -> None:
    """All 6 Pact v3 contracts must remain backward-compatible with baseline snapshots."""
    baseline_dir = Path(os.environ.get("BASELINE_CONTRACTS_DIR", str(BASELINES_DIR)))
    report_out = os.environ.get("BREAKING_CHANGES_REPORT_OUT", "").strip()

    all_breaking: list[str] = []
    report_sections: list[str] = []

    for provider in EXPECTED_PROVIDERS:
        fname = f"ProductValueSystem-{provider}.json"
        candidate = PACTS_DIR / fname
        baseline = baseline_dir / fname
        assert candidate.is_file(), f"Missing generated Pact contract: {candidate}"

        if not baseline.is_file():
            report_sections.append(f"### {fname}\nNo baseline found (new contract).\n")
            continue

        changes = detect_breaking_changes_safe(baseline, candidate)
        detector = BreakingChangeDetector(baseline, candidate)
        report_sections.append(detector.generate_report())
        for ch in changes:
            if ch.change_type == "breaking":
                all_breaking.append(f"{fname}: {ch.description} ({ch.field_path})")

    if report_out:
        out_path = Path(report_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text("\n".join(report_sections), encoding="utf-8", newline="\n")

    assert not all_breaking, "Breaking contract changes detected:\n" + "\n".join(all_breaking)


# ---------------------------------------------------------------------------
# 2. Breaking-change positive cases (12 structural regressions)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("case_id", "mutator", "expected_fragment"),
    [
        ("removed_interaction", lambda d: d["interactions"].clear(), "removed"),
        (
            "method_changed",
            lambda d: d["interactions"][0]["request"].__setitem__("method", "PUT"),
            "Request method changed",
        ),
        (
            "path_changed",
            lambda d: d["interactions"][0]["request"].__setitem__("path", "/v2/chat/completions"),
            "Request path changed",
        ),
        (
            "removed_query_param",
            lambda d: d["interactions"][0]["request"]["query"].pop("api-version"),
            "Query parameter 'api-version' removed",
        ),
        (
            "added_required_request_header",
            lambda d: d["interactions"][0]["request"]["headers"].__setitem__(
                "X-Tenant-Required", "acme"
            ),
            "New required request header",
        ),
        (
            "status_code_changed",
            lambda d: d["interactions"][0]["response"].__setitem__("status", 201),
            "Response status changed",
        ),
        (
            "removed_top_level_response_field",
            lambda d: d["interactions"][0]["response"]["body"].pop("usage"),
            "Response field 'usage' removed",
        ),
        (
            "removed_nested_response_field",
            lambda d: d["interactions"][0]["response"]["body"]["choices"][0]["message"].pop(
                "content"
            ),
            "Response field 'content' removed",
        ),
        (
            "response_field_type_mismatch",
            lambda d: d["interactions"][0]["response"]["body"]["usage"].__setitem__(
                "prompt_tokens", "five"
            ),
            "type changed from number to string",
        ),
        (
            "null_replaces_required_response_field",
            lambda d: d["interactions"][0]["response"]["body"]["choices"][0]["message"].__setitem__(
                "content", None
            ),
            "type changed from string to null",
        ),
        (
            "empty_required_response_array",
            lambda d: d["interactions"][0]["response"]["body"].__setitem__("choices", []),
            "Response array became empty",
        ),
        (
            "stricter_request_min_cardinality",
            lambda d: d["interactions"][0]["request"]["matchingRules"]["body"]["$.messages"][
                "matchers"
            ][0].__setitem__("min", 3),
            "min cardinality changed from 2 to 3",
        ),
    ],
)
def test_detects_breaking_change(case_id: str, mutator: Any, expected_fragment: str) -> None:
    """Every breaking mutation must be flagged as ``breaking`` with context."""
    base = _sample_contract()
    mutated = _mutate(base, mutator)
    detector = BreakingChangeDetector.from_dicts(base, mutated)
    breaking = [c for c in detector.detect_changes() if c.change_type == "breaking"]
    assert detector.has_breaking_changes(), f"Failed to detect breaking case {case_id!r}"
    assert any(expected_fragment in c.description for c in breaking), (
        f"[{case_id}] expected {expected_fragment!r} in {[c.description for c in breaking]}"
    )


def test_detect_breaking_changes_safe_edge_cases(tmp_path: Path) -> None:
    """Missing baseline -> []; corrupt or malformed JSON -> breaking manual-review alert."""
    valid = tmp_path / "valid.json"
    valid.write_text(json.dumps(_sample_contract()), encoding="utf-8")

    assert detect_breaking_changes_safe(tmp_path / "missing.json", valid) == []

    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{not-valid-json", encoding="utf-8")
    corrupt_changes = detect_breaking_changes_safe(corrupt, valid)
    assert len(corrupt_changes) == 1
    assert corrupt_changes[0].change_type == "breaking"
    assert "manual review" in corrupt_changes[0].description.lower()

    missing_key = tmp_path / "no_interactions.json"
    missing_key.write_text(json.dumps({"consumer": {"name": "X"}}), encoding="utf-8")
    schema_changes = detect_breaking_changes_safe(missing_key, valid)
    assert len(schema_changes) == 1
    assert schema_changes[0].change_type == "breaking"


# ---------------------------------------------------------------------------
# 3. Non-breaking / additive cases (10 scenarios -> 0% false-positive rate)
# ---------------------------------------------------------------------------


NON_BREAKING_CASES: list[tuple[str, Any]] = [
    (
        "new_interaction_added",
        lambda d: d["interactions"].append(
            {
                "description": "a new moderation request",
                "providerStates": [{"name": "provider API is available"}],
                "request": {"method": "POST", "path": "/v1/moderations"},
                "response": {"status": 200, "body": {"flagged": False}},
            }
        ),
    ),
    (
        "new_optional_top_level_response_field",
        lambda d: d["interactions"][0]["response"]["body"].__setitem__(
            "system_fingerprint", "fp_2026"
        ),
    ),
    (
        "new_optional_nested_response_field",
        lambda d: d["interactions"][0]["response"]["body"]["usage"].__setitem__(
            "cached_tokens", 128
        ),
    ),
    (
        "new_response_header",
        lambda d: d["interactions"][0]["response"]["headers"].__setitem__(
            "x-ratelimit-remaining-requests", "99"
        ),
    ),
    (
        "removed_request_header_relaxed",
        lambda d: d["interactions"][0]["request"]["headers"].pop("Content-Type"),
    ),
    (
        "added_optional_query_param",
        lambda d: d["interactions"][0]["request"]["query"].__setitem__("tier", ["standard"]),
    ),
    (
        "added_optional_request_field",
        lambda d: d["interactions"][0]["request"]["body"].__setitem__("seed", 42),
    ),
    (
        "removed_request_field_relaxed",
        lambda d: d["interactions"][0]["request"]["body"].pop("temperature"),
    ),
    (
        "matcher_guarded_example_value_updated",
        lambda d: d["interactions"][0]["response"]["body"]["choices"][0]["message"].__setitem__(
            "content", "Updated benign greeting example"
        ),
    ),
    (
        "metadata_state_and_relaxed_min",
        lambda d: (
            d["metadata"].__setitem__("contractVersion", "1.1.0"),
            d["interactions"][0].__setitem__(
                "providerStates", [{"name": "provider API is healthy"}]
            ),
            d["interactions"][0]["request"]["matchingRules"]["body"]["$.messages"]["matchers"][
                0
            ].__setitem__("min", 1),
        ),
    ),
]


@pytest.mark.parametrize(("case_id", "mutator"), NON_BREAKING_CASES)
def test_zero_false_positives_on_non_breaking_changes(case_id: str, mutator: Any) -> None:
    """Benign and additive contract changes must never trigger a breaking failure (0% FP)."""
    base = _sample_contract()
    mutated = _mutate(base, mutator)
    detector = BreakingChangeDetector.from_dicts(base, mutated)
    changes = detector.detect_changes()
    assert len(changes) >= 1, f"[{case_id}] expected non-breaking/addition record"
    assert not detector.has_breaking_changes(), (
        f"[{case_id}] false-positive breaking change: {[c.to_dict() for c in changes]}"
    )


def test_generate_report_formatting() -> None:
    """Report renders clean summary for both identical and mutated contracts."""
    base = _sample_contract()
    clean_report = BreakingChangeDetector.from_dicts(base, copy.deepcopy(base)).generate_report()
    assert "No contract differences detected." in clean_report

    mutated = _mutate(
        base,
        lambda d: (
            d["interactions"][0]["response"].__setitem__("status", 202),
            d["interactions"][0]["response"]["body"].__setitem__("extra", True),
            d["interactions"].append(
                {
                    "description": "a health request",
                    "request": {"method": "GET", "path": "/health"},
                    "response": {"status": 200},
                }
            ),
        ),
    )
    diff_report = BreakingChangeDetector.from_dicts(base, mutated).generate_report()
    assert "BREAKING CHANGES (1):" in diff_report
    assert "Non-Breaking Changes (1):" in diff_report
    assert "Additions (1):" in diff_report


# ---------------------------------------------------------------------------
# 4. Matrix consistency, 100% adapter coverage, Pact v3 matchers, zero secrets
# ---------------------------------------------------------------------------


@pytest.mark.regression
def test_compatibility_matrix_consistency() -> None:
    """``compatibility_matrix.json`` stays strictly synchronized with all 6 Pact v3 files."""
    matrix = json.loads(MATRIX_PATH.read_text(encoding="utf-8"))
    assert matrix["pact_specification"] == "3.0.0"
    adapters = matrix["adapters"]
    assert set(adapters) == {"openai", "anthropic", "gemini", "bedrock", "azure_openai", "ollama"}

    total_interactions = 0
    for key, entry in adapters.items():
        pact_path = REPO_ROOT / entry["pact_file"]
        base_path = REPO_ROOT / entry["baseline_file"]
        assert pact_path.is_file(), f"[{key}] missing pact file {pact_path}"
        assert base_path.is_file(), f"[{key}] missing baseline file {base_path}"
        doc = json.loads(pact_path.read_text(encoding="utf-8"))
        assert doc["provider"]["name"] == entry["provider_name"]
        assert doc["metadata"]["adapterClass"] == entry["adapter_class"]
        assert doc["metadata"]["apiVersion"] == entry["current_api_version"]
        assert doc["metadata"]["contractVersion"] == entry["contract_version"]
        assert len(doc["interactions"]) == entry["interaction_count"]
        assert entry["current_api_version"] in entry["supported_api_versions"]
        assert len(entry["models"]) >= 3
        total_interactions += int(entry["interaction_count"])

    assert total_interactions == 41


def test_contracts_adapter_interface_coverage() -> None:
    """Every adapter contract covers chat, streaming, tool use, and error codes (plus embed)."""
    for provider in EXPECTED_PROVIDERS:
        doc = load_pact_document(provider, PACTS_DIR)
        interactions = doc["interactions"]
        descs = " | ".join(i["description"].lower() for i in interactions)
        statuses = {int(i["response"]["status"]) for i in interactions}

        assert any(tok in descs for tok in ("chat", "messages", "generatecontent", "converse")), (
            f"{provider}: missing chat completion interaction"
        )
        assert "stream" in descs, f"{provider}: missing streaming interaction"
        assert any(tok in descs for tok in ("tool", "function")), (
            f"{provider}: missing tool-calling interaction"
        )
        assert 429 in statuses, f"{provider}: missing 429 rate-limit/throttling error contract"
        assert statuses & {400, 404}, f"{provider}: missing 400/404 model/validation error contract"
        if provider in {"OpenAI", "Gemini"}:
            assert "embed" in descs, f"{provider}: missing embeddings contract"


def test_contracts_use_pact_v3_matchers_and_provider_selectors() -> None:
    """All Pact JSONs declare spec 3.0.0, use response body matchers, and match live selectors."""
    expected_selectors = {
        "OpenAI": ("chat completion", "embedding"),
        "Anthropic": ("a messages completion request",),
        "Gemini": ("generateContent",),
        "Bedrock": ("converse completion",),
        "AzureOpenAI": ("deployment chat completion request with api-key header",),
        "Ollama": ("non-streaming Ollama chat request",),
    }
    for provider, selectors in expected_selectors.items():
        doc = load_pact_document(provider, PACTS_DIR)
        assert doc["metadata"]["pactSpecification"]["version"] == "3.0.0"
        for sel in selectors:
            matched = find_interaction(doc, sel)
            assert int(matched["response"]["status"]) == 200
        for interaction in doc["interactions"]:
            resp = interaction["response"]
            if 200 <= int(resp["status"]) < 300 and isinstance(resp.get("body"), dict):
                rules = (resp.get("matchingRules") or {}).get("body") or {}
                assert rules, (
                    f"{provider} / {interaction['description']!r}: missing Pact v3 matchingRules"
                )


def test_contracts_contain_zero_secrets() -> None:
    """Generated Pact files and baselines redact all auth headers and pass secret scanning."""
    for directory in (PACTS_DIR, BASELINES_DIR):
        for pact_file in sorted(directory.glob("*.json")):
            doc = json.loads(pact_file.read_text(encoding="utf-8"))
            for interaction in doc["interactions"]:
                headers = interaction["request"].get("headers") or {}
                for h_key, h_val in headers.items():
                    if h_key.lower() in SENSITIVE_HEADER_PREFIXES:
                        assert "REDACTED" in str(h_val), (
                            f"{pact_file.name}: unredacted sensitive header {h_key!r}"
                        )
    rc = detect_secrets.main(["--regex-only", str(PACTS_DIR), str(BASELINES_DIR)])
    assert rc == 0, "Secret scanner flagged one or more Pact contract JSON files"


# ---------------------------------------------------------------------------
# 5. End-to-end CLI tests for detector and scripts/*.py
# ---------------------------------------------------------------------------


def test_contract_cli_scripts_offline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise breaking_change_detector and all 4 scripts offline without real broker/keys."""
    old_file = tmp_path / "old.json"
    new_file = tmp_path / "new.json"
    report_file = tmp_path / "report.txt"
    base = _sample_contract()
    broken = _mutate(base, lambda d: d["interactions"][0]["response"].__setitem__("status", 500))
    old_file.write_text(json.dumps(base), encoding="utf-8")
    new_file.write_text(json.dumps(broken), encoding="utf-8")

    assert (
        detector_main(["--old", str(old_file), "--new", str(old_file), "--fail-on-breaking"]) == 0
    )
    assert (
        detector_main(
            [
                "--old",
                str(old_file),
                "--new",
                str(new_file),
                "--out",
                str(report_file),
                "--fail-on-breaking",
            ]
        )
        == 1
    )
    assert "BREAKING CHANGES (1):" in report_file.read_text(encoding="utf-8")

    # update_compatibility_matrix.py
    update_mod = _load_script_module("update_compatibility_matrix")
    matrix_copy = tmp_path / "matrix.json"
    matrix_copy.write_text(MATRIX_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    rc = update_mod.main(
        [
            "--matrix",
            str(matrix_copy),
            "--provider",
            "openai",
            "--status",
            "verified_live",
            "--timestamp",
            "2026-12-09T15:00:00Z",
        ]
    )
    assert rc == 0
    updated = json.loads(matrix_copy.read_text(encoding="utf-8"))
    assert updated["adapters"]["openai"]["compatibility_status"] == "verified_live"
    assert updated["adapters"]["openai"]["last_live_verified"] == "2026-12-09T15:00:00Z"
    assert update_mod.main(["--matrix", str(matrix_copy), "--provider", "nonexistent"]) == 1

    # publish_contracts.py
    pub_mod = _load_script_module("publish_contracts")
    monkeypatch.delenv("PACT_BROKER_BASE_URL", raising=False)
    monkeypatch.delenv("PACT_BROKER_TOKEN", raising=False)
    assert pub_mod.main(["--pact-dir", str(PACTS_DIR)]) == 0
    assert pub_mod.main(["--pact-dir", str(PACTS_DIR), "--strict"]) == 1

    seen_puts: list[str] = []

    def _broker_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "PUT":
            seen_puts.append(request.url.path)
            return httpx.Response(201, json={"ok": True})
        if request.url.path == "/matrix":
            return httpx.Response(
                200,
                json={"summary": {"deployable": True, "reason": "All 6 providers verified"}},
            )
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(_broker_handler)) as mock_client:
        res = pub_mod.publish_pact_file(
            PACTS_DIR / "ProductValueSystem-OpenAI.json",
            broker_url="https://broker.example.test",
            consumer_version="4.9.0",
            branch="main",
            tag="v4.9.0",
            client=mock_client,
        )
        assert res["status_code"] == 201
        assert len(seen_puts) == 3

        # can_i_deploy.py
        cid_mod = _load_script_module("can_i_deploy")
        assert cid_mod.main([]) == 0
        assert cid_mod.main(["--strict"]) == 1
        deployable, reason, _ = cid_mod.check_can_i_deploy(
            broker_url="https://broker.example.test",
            pacticipant="ProductValueSystem",
            version="4.9.0",
            client=mock_client,
        )
        assert deployable is True
        assert "verified" in reason

    # verify_provider.py (--dry-run)
    ver_mod = _load_script_module("verify_provider")
    assert ver_mod.main(["--provider", "all", "--dry-run"]) == 0
    cmd = ver_mod.build_pytest_command(["bedrock"])
    assert "test_verify_bedrock.py" in cmd[3]
