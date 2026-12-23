# Testing Guide: AI-Native Product Value System (`v7.0.0`)

## Overview

The **AI-Native Product Value System** enforces deterministic, zero-cost (`$0`) verification across Python backend layers, architectural import boundaries, Cedar policy parity, PostgreSQL 16 `FORCE RLS`, Next.js 15 BFF unit tests, and Chromium Playwright E2E suites.

| Suite | Location | Scope | Cost |
|---|---|---|---|
| **Unit** | `tests/unit/` | Isolated contracts, routers, caches, FinOps, visual proof, docs truth, Makefile & Helm parity | `$0` |
| **Architecture** | `tests/architecture/` | Import boundaries (`security/` & `policy/` outer-layer guard), pure-stdlib `core/ports.py`, cycle ratchet (`<= 13`), MADR 4.0 validation | `$0` |
| **Security** | `tests/security/` | OWASP LLM 10/10, prompt injection, CaMeL taint guard, DNS SSRF, secret detection, AST anti-shortcut & assertion integrity | `$0` |
| **Policy Sync** | `tests/policy/` | `25/25` Cedar ↔ Python fallback parity (`scripts/validate-policy-sync.py`), 100% rule coverage & 240 golden decisions | `$0` |
| **Persistence & RLS** | `tests/persistence/`, `tests/integration/test_postgres_rls_live.py` | SQLite WAL, unified `asyncpg` stores, `51`-table PostgreSQL 16 `FORCE RLS` (`NOBYPASSRLS`) & Redis Lua/pub-sub | `$0` |
| **AI Evals** | `tests/eval/`, `tests/e2e/` | Real `src/` agent CI eval gate (`Discovery`, `Spec`, `ArchReview`, `SecReview`), binary calibrated judges, RAG IR metrics, 260-sample golden regression | `$0` |
| **Contracts** | `tests/contracts/` | Consumer-driven Pact v3 contracts across all 6 LLM adapters (OpenAI, Anthropic, Gemini, Bedrock, Azure OpenAI, Ollama) | `$0` |
| **Community & Docs** | `tests/community/`, `tests/docs/` | CFF 1.2.0 citation, governance, community health, Sphinx `-W` builds & 52 executable examples | `$0` |
| **Web Unit (Vitest)** | `web/src/__tests__/` | Zero-Token AEAD session cookies, fail-closed BFF proxy, strict CSRF, OIDC JWKS, API client, i18n parity & UI components | `$0` |
| **Web E2E (Playwright)** | `web/e2e/` | 17 local Chromium scenarios (`platform.spec.ts`) + real Dex OIDC PKCE flow (`oidc.spec.ts`) | `$0` |
| **Real Integration** | `tests/integration_real/` | Opt-in live OpenAI/Anthropic APIs, Docker/gVisor sandboxes & Cedar CLI (`RUN_REAL_INTEGRATION_TESTS=1`) | Cap `$0.50` |

---

## Quick Commands

### Backend (Python 3.12+)

```bash
# Fast core & security suites ($0)
pytest -q tests/unit/ tests/architecture/ tests/security/ tests/policy/ tests/persistence/

# Real src/ agent CI eval gate ($0)
pytest -q tests/eval/test_src_agent_eval_gate.py tests/eval/test_task06_evals_otel_dora_gates.py

# Coverage with enforced branch floors (>=75% repo-wide, >=85% critical security/policy/auth)
make test-coverage

# Static analysis, docstrings, complexity (CC <= 15), Cedar sync & OpenAPI parity
ruff check --line-length 100 src tests
mypy src/product_value_system
interrogate -v -f 90 src/product_value_system
python scripts/validate-policy-sync.py
python scripts/export-openapi.py --out web/openapi.json --check
python scripts/bump-version.py --check
python scripts/day2-ops-verify.py --repo-root .
```

### Web Portal (`web/` — Node.js 24+)

```bash
npm --prefix web run typecheck
npm --prefix web run lint
npm --prefix web test
npm --prefix web run build
npm --prefix web run test:e2e
npm --prefix web run test:e2e:oidc
```

### Opt-In Live Integration Tests

```bash
export RUN_REAL_INTEGRATION_TESTS=1
export OPENAI_API_KEY="sk-..."
export ANTHROPIC_API_KEY="sk-ant-..."
pytest tests/integration_real/ -v -s
```

Hard cost ceilings (`$0.05/test`, `$0.50/run`) are enforced automatically in `tests/integration_real/conftest.py`.

---

## Key Quality & Security Invariants

1. **No Weakening or Skipping**: Never add `@pytest.mark.skip`, `assert True`, or `# noqa` to bypass a failing test (`VerificationGuardSuite` detects assertion weakening in CI).
2. **Slim ASGI Boot**: Creating the FastAPI app must never eagerly import `numpy`, `pandas`, `scipy`, `sklearn`, `spacy`, or `presidio_analyzer`.
3. **Zero-Token Browser**: `document.cookie` must never contain OIDC bearer tokens, refresh tokens, or API keys.
4. **Pre-Commit Secret Scanning**: `.git/hooks/pre-commit` runs `HybridSecretDetector(use_ml=False)` on staged diffs; construct synthetic test credentials dynamically rather than embedding high-entropy literals.
5. **Strict Pytest Markers**: All markers are registered in [pytest.ini](../pytest.ini) with `--strict-markers`.

---

## Related Documentation

- [Main README](../README.md)
- [2-Minute Quickstart](../docs/tutorials/quickstart.md)
- [Security Policy](../SECURITY.md)
- [Cedar Policy Sync](../docs/POLICY_SYNC.md)
- [Contributing Guide](../CONTRIBUTING.md)
