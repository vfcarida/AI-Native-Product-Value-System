"""Pact Specification v3.0.0 consumer DSL, matchers, and contract transports (W2-03).

Provides ``Like``, ``EachLike``, and ``Term`` matcher builders that compile standard
Pact v3 ``matchingRules`` (``type``, ``min``, ``regex``) alongside concrete example
bodies, verify unmodified async ``httpx`` adapters (and ``BedrockAdapter``'s injected
boto3 Converse client), and emit sanitized, deterministic Pact v3 JSON files under
``tests/contracts/pacts/ProductValueSystem-<Provider>.json``.

When optional ``pact-python>=2.2.0`` is installed (``pip install -e ".[integration-test]"``),
:func:`create_native_pact` also constructs a native ``pact.Consumer`` handle sharing
the same output directory.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx

CONTRACTS_ROOT = Path(__file__).resolve().parent
PACTS_DIR = CONTRACTS_ROOT / "pacts"
BASELINES_DIR = CONTRACTS_ROOT / "baselines"
MATRIX_PATH = CONTRACTS_ROOT / "compatibility_matrix.json"

SENSITIVE_HEADER_PREFIXES: dict[str, str] = {
    "authorization": "Bearer REDACTED",
    "x-api-key": "REDACTED",
    "x-goog-api-key": "REDACTED",
    "api-key": "REDACTED",
}


@dataclass(frozen=True, slots=True)
class Like:
    """Pact v3 type-based matcher (``{"match": "type"}``)."""

    value: Any


@dataclass(frozen=True, slots=True)
class EachLike:
    """Pact v3 array element type matcher with optional ``minimum`` cardinality."""

    template: Any
    minimum: int = 1


@dataclass(frozen=True, slots=True)
class Term:
    """Pact v3 regular-expression matcher (``{"match": "regex", "regex": ...}``)."""

    matcher: str
    generate: str


def like(value: Any) -> Like:
    """Lowercase factory alias for :class:`Like`."""
    return Like(value)


def each_like(template: Any, *, minimum: int = 1) -> EachLike:
    """Lowercase factory alias for :class:`EachLike`."""
    return EachLike(template=template, minimum=minimum)


def term(matcher: str, generate: str) -> Term:
    """Lowercase factory alias for :class:`Term`."""
    return Term(matcher=matcher, generate=generate)


def compile_matchers(
    spec: Any,
    path: str = "$",
    rules: dict[str, dict[str, Any]] | None = None,
) -> tuple[Any, dict[str, dict[str, Any]]]:
    """Strip matcher wrappers into concrete example JSON and Pact v3 ``matchingRules``."""
    collected: dict[str, dict[str, Any]] = {} if rules is None else rules

    if isinstance(spec, Term):
        collected[path] = {"matchers": [{"match": "regex", "regex": spec.matcher}]}
        return spec.generate, collected

    if isinstance(spec, Like):
        collected[path] = {"matchers": [{"match": "type"}]}
        example, _ = compile_matchers(spec.value, path, collected)
        return example, collected

    if isinstance(spec, EachLike):
        collected[path] = {"matchers": [{"match": "type", "min": spec.minimum}]}
        elem_example, _ = compile_matchers(spec.template, f"{path}[*]", collected)
        return [elem_example], collected

    if isinstance(spec, dict):
        out_dict: dict[str, Any] = {}
        for key, val in spec.items():
            out_dict[key], _ = compile_matchers(val, f"{path}.{key}", collected)
        return out_dict, collected

    if isinstance(spec, list):
        out_list: list[Any] = []
        for idx, item in enumerate(spec):
            compiled_item, _ = compile_matchers(item, f"{path}[{idx}]", collected)
            out_list.append(compiled_item)
        return out_list, collected

    return spec, collected


def _lookup_rule(path: str, rules: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    if path in rules:
        return rules[path]
    wildcard = re.sub(r"\[\d+\]", "[*]", path)
    return rules.get(wildcard)


def _same_json_type(expected: Any, actual: Any) -> bool:
    if expected is None:
        return actual is None
    if isinstance(expected, bool):
        return isinstance(actual, bool)
    if isinstance(expected, (int, float)):
        return isinstance(actual, (int, float)) and not isinstance(actual, bool)
    return type(expected) is type(actual)


def assert_matches_pact_body(
    expected: Any,
    actual: Any,
    body_rules: dict[str, dict[str, Any]] | None = None,
    path: str = "$",
) -> None:
    """Validate ``actual`` JSON payload against ``expected`` shape and Pact v3 ``matchingRules``."""
    rules = body_rules or {}
    rule = _lookup_rule(path, rules)
    matchers = (rule or {}).get("matchers") or []

    for matcher in matchers:
        kind = matcher.get("match")
        if kind == "regex":
            pattern = str(matcher["regex"])
            assert isinstance(actual, str) and re.search(pattern, actual), (
                f"{path}: value {actual!r} does not match regex {pattern!r}"
            )
            return
        if kind == "type":
            assert _same_json_type(expected, actual), (
                f"{path}: type mismatch (expected {type(expected).__name__}, "
                f"got {type(actual).__name__}: {actual!r})"
            )
            min_len = matcher.get("min")
            if isinstance(actual, list) and isinstance(min_len, int):
                assert len(actual) >= min_len, (
                    f"{path}: array length {len(actual)} below minimum {min_len}"
                )
                if expected:
                    for idx, elem in enumerate(actual):
                        assert_matches_pact_body(expected[0], elem, rules, f"{path}[{idx}]")
                return
            if not isinstance(expected, dict):
                return

    if isinstance(expected, dict):
        assert isinstance(actual, dict), f"{path}: expected object, got {type(actual).__name__}"
        for key, exp_val in expected.items():
            assert key in actual, f"{path}: missing required key {key!r}"
            assert_matches_pact_body(exp_val, actual[key], rules, f"{path}.{key}")
    elif isinstance(expected, list):
        assert isinstance(actual, list), f"{path}: expected array, got {type(actual).__name__}"
        if expected:
            assert len(actual) >= 1, f"{path}: expected non-empty array"
            assert_matches_pact_body(expected[0], actual[0], rules, f"{path}[0]")
    else:
        assert _same_json_type(expected, actual), (
            f"{path}: expected {type(expected).__name__} ({expected!r}), "
            f"got {type(actual).__name__} ({actual!r})"
        )
        if expected is not None and not rule:
            assert actual == expected, f"{path}: expected {expected!r}, got {actual!r}"


def _sanitize_contract_headers(headers: dict[str, Any]) -> tuple[dict[str, str], dict[str, Any]]:
    sanitized: dict[str, str] = {}
    header_rules: dict[str, Any] = {}
    for key, val in headers.items():
        lower = key.lower()
        if isinstance(val, Term):
            sanitized[key] = SENSITIVE_HEADER_PREFIXES.get(lower, val.generate)
            header_rules[lower] = {"matchers": [{"match": "regex", "regex": val.matcher}]}
        elif lower in SENSITIVE_HEADER_PREFIXES:
            sentinel = SENSITIVE_HEADER_PREFIXES[lower]
            sanitized[key] = sentinel
            regex = r"^Bearer .+$" if sentinel.startswith("Bearer ") else r"^.+$"
            header_rules[lower] = {"matchers": [{"match": "regex", "regex": regex}]}
        else:
            sanitized[key] = str(val)
    return sanitized, header_rules


def _verify_headers(
    expected_headers: dict[str, str],
    header_rules: dict[str, Any],
    actual_headers: dict[str, str],
) -> None:
    lowered_actual = {k.lower(): v for k, v in actual_headers.items()}
    for key, exp_val in expected_headers.items():
        key_l = key.lower()
        assert key_l in lowered_actual, f"Missing required header {key!r}"
        actual_val = lowered_actual[key_l]
        rule = header_rules.get(key_l)
        if rule:
            for matcher in rule.get("matchers", []):
                if matcher.get("match") == "regex":
                    assert re.search(str(matcher["regex"]), actual_val), (
                        f"Header {key!r} failed regex rule {matcher['regex']!r}"
                    )
        else:
            assert actual_val.lower().startswith(exp_val.lower()), (
                f"Header {key!r}: got {actual_val!r}, expected prefix {exp_val!r}"
            )


class PactHttpTransport(httpx.AsyncBaseTransport):
    """Async ``httpx`` consumer-contract mock transport verifying one Pact v3 interaction."""

    def __init__(self, interaction: dict[str, Any]) -> None:
        self.interaction = interaction
        self.verified = False

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        exp_req = self.interaction["request"]
        assert request.method.upper() == exp_req["method"].upper(), (
            f"Method mismatch: got {request.method}, expected {exp_req['method']}"
        )
        assert request.url.path == exp_req["path"], (
            f"Path mismatch: got {request.url.path}, expected {exp_req['path']}"
        )

        actual_query = parse_qs(request.url.query.decode("utf-8"))
        assert "key" not in actual_query and "api_key" not in actual_query
        for qk, qvals in (exp_req.get("query") or {}).items():
            assert actual_query.get(qk) == qvals, (
                f"Query param {qk!r}: got {actual_query.get(qk)}, expected {qvals}"
            )

        matching = exp_req.get("matchingRules") or {}
        _verify_headers(
            exp_req.get("headers") or {},
            matching.get("header") or {},
            dict(request.headers.items()),
        )

        if "body" in exp_req:
            raw_body = (await request.aread()).decode("utf-8")
            actual_body = json.loads(raw_body)
            assert_matches_pact_body(exp_req["body"], actual_body, matching.get("body"))

        self.verified = True
        exp_resp = self.interaction["response"]
        resp_body = exp_resp.get("body", "")
        content = (
            json.dumps(resp_body, ensure_ascii=False).encode("utf-8")
            if isinstance(resp_body, (dict, list))
            else str(resp_body).encode("utf-8")
        )
        return httpx.Response(
            status_code=int(exp_resp["status"]),
            headers=exp_resp.get("headers") or {},
            content=content,
            request=request,
        )


class BedrockServiceError(Exception):
    """Lightweight botocore ``ClientError``-shaped error with ``.response['Error']['Code']``."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"An error occurred ({code}): {message}")
        self.response = {"Error": {"Code": code, "Message": message}}


class PactBedrockClient:
    """Fake boto3 ``bedrock-runtime`` client enforcing a Pact v3 Converse interaction."""

    def __init__(self, interaction: dict[str, Any]) -> None:
        self.interaction = interaction
        self.verified = False

    def _check_request(self, operation_suffix: str, kwargs: dict[str, Any]) -> dict[str, Any]:
        exp_req = self.interaction["request"]
        assert exp_req["path"].endswith(operation_suffix), (
            f"Contract path {exp_req['path']!r} does not end with {operation_suffix!r}"
        )
        body_rules = (exp_req.get("matchingRules") or {}).get("body")
        assert_matches_pact_body(exp_req["body"], kwargs, body_rules)
        self.verified = True
        exp_resp = self.interaction["response"]
        status = int(exp_resp["status"])
        body = dict(exp_resp["body"])
        if status >= 400:
            err = body.get("Error") or {}
            raise BedrockServiceError(str(err.get("Code", "ModelError")), str(err.get("Message")))
        return body

    def converse(self, **kwargs: Any) -> dict[str, Any]:
        return self._check_request("/converse", kwargs)

    def converse_stream(self, **kwargs: Any) -> dict[str, Any]:
        return self._check_request("/converse-stream", kwargs)


@dataclass
class InteractionSpec:
    """Fluent builder for a single Pact Specification v3.0.0 interaction."""

    parent: PactBuilder
    provider_states: list[dict[str, str]] = field(default_factory=list)
    description: str = ""
    request: dict[str, Any] = field(default_factory=dict)
    response: dict[str, Any] = field(default_factory=dict)

    def given(self, state: str) -> InteractionSpec:
        self.provider_states.append({"name": state})
        return self

    def upon_receiving(self, description: str) -> InteractionSpec:
        self.description = description
        return self

    def with_request(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, Any] | None = None,
        query: dict[str, list[str] | str] | None = None,
        body: Any = ...,
    ) -> InteractionSpec:
        req: dict[str, Any] = {"method": method.upper(), "path": path}
        matching_rules: dict[str, Any] = {}
        if query:
            req["query"] = {k: (v if isinstance(v, list) else [v]) for k, v in query.items()}
        if headers:
            clean_hdrs, hdr_rules = _sanitize_contract_headers(headers)
            req["headers"] = clean_hdrs
            if hdr_rules:
                matching_rules["header"] = hdr_rules
        if body is not ...:
            compiled, body_rules = compile_matchers(body)
            req["body"] = compiled
            if body_rules:
                matching_rules["body"] = body_rules
        if matching_rules:
            req["matchingRules"] = matching_rules
        self.request = req
        return self

    def will_respond_with(
        self,
        status: int,
        *,
        headers: dict[str, str] | None = None,
        body: Any = ...,
    ) -> dict[str, Any]:
        resp: dict[str, Any] = {"status": int(status)}
        if headers:
            resp["headers"] = dict(headers)
        if body is not ...:
            compiled, body_rules = compile_matchers(body)
            resp["body"] = compiled
            if body_rules:
                resp["matchingRules"] = {"body": body_rules}
        self.response = resp
        record: dict[str, Any] = {
            "description": self.description,
            "providerStates": self.provider_states,
            "request": self.request,
            "response": self.response,
        }
        self.parent.register_interaction(record)
        return record


class PactBuilder:
    """Collects verified interactions and persists a deterministic Pact v3 JSON file."""

    def __init__(
        self,
        consumer: str,
        provider: str,
        *,
        pact_dir: str | Path = PACTS_DIR,
        contract_version: str = "1.0.0",
        adapter_class: str = "",
        api_version: str = "v1",
        base_url: str = "",
    ) -> None:
        self.consumer = consumer
        self.provider = provider
        self.pact_dir = Path(pact_dir)
        self.contract_version = contract_version
        self.adapter_class = adapter_class
        self.api_version = api_version
        self.base_url = base_url
        self._interactions: dict[str, dict[str, Any]] = {}

    @property
    def output_path(self) -> Path:
        return self.pact_dir / f"{self.consumer}-{self.provider}.json"

    def given(self, state: str) -> InteractionSpec:
        return InteractionSpec(parent=self).given(state)

    def register_interaction(self, interaction: dict[str, Any]) -> None:
        self._interactions[interaction["description"]] = interaction

    def build_document(self) -> dict[str, Any]:
        ordered = [self._interactions[k] for k in sorted(self._interactions)]
        return {
            "consumer": {"name": self.consumer},
            "provider": {"name": self.provider},
            "interactions": ordered,
            "metadata": {
                "pactSpecification": {"version": "3.0.0"},
                "contractVersion": self.contract_version,
                "adapterClass": self.adapter_class,
                "apiVersion": self.api_version,
                "baseUrl": self.base_url,
            },
        }

    def write(self) -> Path:
        """Write contract JSON only when content differs (keeps Git tree clean on replay)."""
        if not self._interactions:
            return self.output_path
        self.pact_dir.mkdir(parents=True, exist_ok=True)
        # Preserve already-persisted interactions when running a single filtered test (`-k`)
        doc = self.build_document()
        if self.output_path.is_file():
            existing = json.loads(self.output_path.read_text(encoding="utf-8"))
            merged = {i["description"]: i for i in existing.get("interactions", [])}
            merged.update(self._interactions)
            doc["interactions"] = [merged[k] for k in sorted(merged)]
        rendered = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
        if not self.output_path.is_file() or (
            self.output_path.read_text(encoding="utf-8") != rendered
        ):
            self.output_path.write_text(rendered, encoding="utf-8", newline="\n")
        return self.output_path


def create_native_pact(consumer: str, provider: str, pact_dir: str | Path = PACTS_DIR) -> Any:
    """Create a native ``pact-python`` handle when the optional extra is installed."""
    from pact import Consumer, Provider

    return Consumer(consumer).has_pact_with(Provider(provider), pact_dir=str(pact_dir))
