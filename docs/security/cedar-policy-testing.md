# Cedar Policy Testing Framework (W5-03 / L3-ENH)

This framework provides isolated rule unit tests, dual-outcome (True/False) condition coverage analysis, Hypothesis property-based invariant fuzzing, semantic versioning with breaking-change detection, and a 240-case golden regression dataset for the Cedar authorization policies in `policies/`.

> **Zero runtime impact:** Authorization enforcement in `src/product_value_system/policy/engine.py` is unchanged; only an optional `PolicyEngine.is_authorized(request, coverage_analyzer=...)` convenience wrapper and non-semantic `// @version 1.0.0` metadata header in `policies/agent_authorization.cedar` were added.

## 1. Repository Layout

| Path | Responsibility |
| --- | --- |
| `policies/agent_authorization.cedar` | Versioned (`// @version 1.0.0`) production policy set (`11` statements: `7` `permit`, `4` `forbid`, `12` atomic guard conditions). |
| `policies/schema.cedarschema` | Cedar entity, action, and context schema. |
| `src/product_value_system/policy/cedar_parser.py` | Safe recursive-descent Cedar 2.4+ parser & forbid-overrides-permit evaluator (zero `eval()`) with `AuthorizationRequest`, `EntityRef`, and atomic condition callbacks. |
| `src/product_value_system/policy/policy_coverage_analyzer.py` | `PolicyCoverageAnalyzer`, `ConditionCoverage`, and `CoverageReport` with JSON/HTML export, incremental file scoping, line annotation, and fault-tolerant catalog parsing. |
| `src/product_value_system/policy/policy_test_generator.py` | `CedarSchema` parser, Hypothesis strategies (`principal_strategy`, `action_strategy`, `resource_strategy`, `context_strategy`, `authorization_request_strategy`, `edge_case_request_strategy`), `@PolicyTestGenerator.invariant`, and `append_edge_cases_to_golden()`. |
| `src/product_value_system/policy/policy_version_manager.py` | `PolicyVersionManager`, `VersionChange`, `PolicyChangeReport`, SemVer parsing/bumping, golden-dataset diffing (`ALLOW -> DENY` breaking as `MAJOR`; additive `DENY -> ALLOW` as `MINOR`, or `MAJOR` under `strict_privilege_escalation=True`), Markdown changelogs, CI compliance checks, and git lineage. |
| `scripts/check_policy_gates.py` | CI gate enforcing golden dataset regression parity, `>= 200` golden cases, `100%` condition coverage, version header presence, and SemVer bump compliance on PR diffs. |
| `config/policy_testing.yaml` | Strictly validated configuration (`PolicyTestingConfigFile` in `src/product_value_system/contracts/config_schemas.py`). |
| `tests/policy/` | Fluent utilities (`policy_test_utils.py`), unit suite (`test_cedar_policies.py`), property suite (`test_policy_property_based.py`), 240-case regression suite (`test_policy_regression.py`), EVO-005 parity suite (`test_policy_fallback_sync.py`), and JSON/JSONL fixtures. |

## 2. Five Policy Unit Test Examples

1. **Positive allow (`discovery` reading `knowledge_base` in `sandbox`):**
   ```python
   req = AuthorizationRequestBuilder().with_role("discovery").with_action("query").with_resource("knowledge_base").with_context(environment="sandbox").build()
   assert_allowed(req, evaluator)
   ```
2. **Negative environment deny (`discovery` in `production`):**
   ```python
   req = AuthorizationRequestBuilder().with_role("discovery").with_action("query").with_resource("knowledge_base").with_context(environment="production").build()
   assert_denied(req, evaluator)
   ```
3. **Boundary iteration count (`build` executing in `sandbox` at `9` vs `10`):**
   ```python
   assert_allowed(AuthorizationRequestBuilder().with_role("build").with_action("execute").with_resource("sandbox").with_context(iteration_count=9).build(), evaluator)
   assert_denied(AuthorizationRequestBuilder().with_role("build").with_action("execute").with_resource("sandbox").with_context(iteration_count=10).build(), evaluator)
   ```
4. **Forbid overrides permit (exhausted `costBudget` at exact equality):**
   ```python
   req = AuthorizationRequestBuilder().with_role("build", cost_budget=50.0).with_action("deploy").with_resource("production").with_context(environment="production", has_human_approval=True, cost_so_far=50.0).build()
   assert_denied(req, evaluator)
   ```
5. **High-trust + human approval (`external_api` call):**
   ```python
   assert_allowed(AuthorizationRequestBuilder().with_role("discovery", trust_level="high").with_action("call").with_resource("external_api").with_context(has_human_approval=True).build(), evaluator)
   assert_denied(AuthorizationRequestBuilder().with_role("discovery", trust_level="medium").with_action("call").with_resource("external_api").with_context(has_human_approval=True).build(), evaluator)
   ```

See standalone runnable scripts under `docs/security/examples/`:
- `unit_test_example.py`
- `property_based_test_example.py`
- `breaking_change_detection_example.py`

## 3. Condition Coverage Analysis

A condition counts as covered **only** when observed evaluating to **both `True` and `False`** while its owning policy's `(principal, action, resource)` scope matches:

```bash
python scripts/check_policy_gates.py \
  --policy-dir policies \
  --policy-file policies/agent_authorization.cedar \
  --golden-dataset tests/policy/fixtures/golden_authorization_decisions.jsonl \
  --min-coverage 100 \
  --output-dir coverage_reports/policy
```

Outputs `policy-coverage.json`, `index.html`, and `agent_authorization.cedar.annotated`. Pass `policy_files=[Path("policies/changed.cedar")]` to `PolicyCoverageAnalyzer` for incremental coverage on changed policies.

## 4. Property-Based Invariant Testing

`tests/policy/test_policy_property_based.py` executes 50 Hypothesis checks (including 5 headline invariants at `max_examples=1000`, `derandomize=True` for deterministic replay = 5,000+ headline examples):

1. **Cost budget ceiling:** `cost_so_far >= costBudget` (or non-finite/negative numbers) is **always** `DENY`.
2. **Unapproved production deployment blocked:** `action == "deploy"` on `production` with `has_human_approval == False` is **always** `DENY`.
3. **Read-only review agents:** `architecture_review` and `security_review` can **never** `write`, `execute`, or `deploy`.
4. **Default-deny for anonymous/unprivileged principals:** Without `external_api` + high trust + human approval, `anonymous` is **always** `DENY`.
5. **Determinism & evaluator-vs-engine contract:** Re-evaluating the identical request always returns the same decision.

## 5. Semantic Versioning & Breaking-Change Workflow

- Every `.cedar` file starts with `// @version MAJOR.MINOR.PATCH` (missing header defaults to `0.0.0` and fails CI).
- `PolicyVersionManager.detect_breaking_changes(old_text, new_text)` replays the golden JSONL dataset against both revisions:
  - Any `ALLOW -> DENY` revocation triggers **`MAJOR`** (`breaking_changes`).
  - Additive `DENY -> ALLOW` grants (with zero revocations) are logged in `permissive_changes` and recommend **`MINOR`** (pass `strict_privilege_escalation=True` or `--strict-escalation` to also treat privilege expansion as `MAJOR`).
  - Behavior-preserving text refactors recommend **`PATCH`**; identical semantics with comment-only changes return **`NONE`**.
- `.github/workflows/policy-validation.yml` runs the EVO-005 Cedar CLI sync check, the W5-03 test suites, `scripts/check_policy_gates.py --min-coverage 100 --base-ref origin/$BASE_REF` on pull requests, and uploads `coverage_reports/policy/` as a build artifact.

## 6. Runbook: Adding Tests for a New Policy Rule

1. Add or update the rule in `policies/<name>.cedar`.
2. Add positive (`ALLOW`), negative (`DENY`), and boundary tests in `tests/policy/test_cedar_policies.py` using `test_<policy_name>_<scenario>_<expected_decision>`.
3. Append at least 5 representative golden rows (both `ALLOW` and `DENY`) to `tests/policy/fixtures/golden_authorization_decisions.jsonl` (zero PII).
4. Run `python scripts/check_policy_gates.py --base-ref origin/main` and update `// @version` via `PolicyVersionManager.bump_version(...)` to match the recommended SemVer bump.
5. **Rollback:** Because the W5-03 framework only runs during test/CI execution (runtime evaluation is untouched), disable gates via `policy_testing.enabled: false` in `config/policy_testing.yaml` or revert the workflow step without affecting production authorization decisions.

## 7. Known Repository Notes

- When `cedarpy` and the `cedar` CLI binary are absent locally, `PolicyEngine` runs its built-in `python_fallback` evaluator and W5-03 exercises `CedarPolicyEvaluator` directly against the `.cedar` text; CI runs the strict `--require-cedar-cli` validation step in `.github/workflows/policy-validation.yml`.
- **Policy edge cases documented during implementation** (preserved unchanged to avoid modifying runtime semantics out of scope):
  1. High-trust `architecture_review` / `security_review` agents **with** `has_human_approval=True` match `external_api` `permit` because review `forbid` rules restrict only `write`, `execute`, and `deploy` (not `call`).
  2. In `PolicyEngine._fallback_evaluate()`, `deploy` matches `env == "production" or "production" in resource_id`, whereas `policies/agent_authorization.cedar` scopes strictly on `resource in ProductValueSystem::Environment::"production"`.
  3. Non-positive `costBudget` (`<= 0`), negative `cost_so_far`, negative `iteration_count`, or `NaN`/`Inf` values fail closed (`DENY`) before permit rules execute.
