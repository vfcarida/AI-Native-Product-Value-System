# AI-Native Product Value System - Makefile (EVO-033)
# Portable, self-documenting developer workflow commands (GNU Make & BSD Make).
# Run `make` or `make help` to list all available targets.

.PHONY: help install dev-setup test test-unit test-integration \
	test-integration-real test-all test-coverage test-platform watch-test lint format type-check \
	validate-policies version-check security-check security-scan security-scan-trivy \
	security-scan-snyk generate-sbom security-report license-check clean demo \
	demo-greenfield demo-brownfield demo-custom docker-check docker-build \
	docker-build-web docker-build-sandbox docker-run env-check build publish-test publish \
	update-deps docs-serve benchmark load-test-smoke load-test-greenfield \
	load-test-brownfield load-test-stress load-test-soak load-test-spike \
	capacity-plan platform-info serve worker openapi-export openapi-check \
	web-install web-dev web-typecheck web-lint web-test web-build web-e2e \
	platform-up platform-down tf-fmt tf-validate

# Default target shows self-documented help
.DEFAULT_GOAL := help

# Cross-platform Python detection (prefers python3, falls back to python)
PYTHON := $(shell command -v python3 2>/dev/null || command -v python 2>/dev/null || echo python)

# Operating system detection (Linux, Darwin, or Windows/Git Bash/WSL)
UNAME_S := $(shell uname -s 2>/dev/null || echo Unknown)

# Optional ANSI output colors (disabled automatically when NO_COLOR is set)
ifndef NO_COLOR
BLUE   := \033[0;34m
GREEN  := \033[0;32m
YELLOW := \033[0;33m
RED    := \033[0;31m
NC     := \033[0m
else
BLUE   :=
GREEN  :=
YELLOW :=
RED    :=
NC     :=
endif

help: ## Show this help message with all available targets
	@printf "$(BLUE)AI-Native Product Value System - Available Commands$(NC)\n\n"
	@awk 'BEGIN {FS = ":[^#]*## "} /^[a-zA-Z0-9_-]+:[^#]*## / {printf "  $(GREEN)%-24s$(NC) %s\n", $$1, $$2}' $(MAKEFILE_LIST)
	@printf "\n$(YELLOW)Quick Start:$(NC)\n"
	@printf "  1. make dev-setup               # Install dependencies & create .env\n"
	@printf "  2. make demo USE_MOCK=1         # Run offline greenfield demo ($$0)\n"
	@printf "  3. make demo                    # Run greenfield demo with API key\n"
	@printf "  4. make test                    # Run standard test suite\n\n"

# ------------------------------------------------------------------------------
# Setup & Dependency Management
# ------------------------------------------------------------------------------

install: ## Install package and development dependencies (idempotent)
	@printf "$(BLUE)Installing dependencies with $(PYTHON)...$(NC)\n"
	@$(PYTHON) -m pip install --upgrade pip
	@$(PYTHON) -m pip install -e ".[dev]"
	@printf "$(GREEN)✓ Installation complete$(NC)\n"

dev-setup: install ## Complete local development setup (install + .env + git hooks)
	@printf "$(BLUE)Setting up development environment...$(NC)\n"
	@if [ ! -f .env ] && [ -f .env.example ]; then \
		cp .env.example .env; \
		printf "$(YELLOW)Created .env from .env.example — edit .env to add API keys.$(NC)\n"; \
	fi
	@if [ -x scripts/install-git-hooks.sh ]; then \
		./scripts/install-git-hooks.sh || true; \
	fi
	@printf "$(GREEN)✓ Development setup complete$(NC)\n"

update-deps: ## Upgrade pip and installed dependencies from requirements.txt
	@printf "$(BLUE)Updating dependencies...$(NC)\n"
	@$(PYTHON) -m pip install --upgrade pip
	@$(PYTHON) -m pip install --upgrade -r requirements.txt
	@printf "$(GREEN)✓ Dependencies updated$(NC)\n"

# ------------------------------------------------------------------------------
# Testing & Quality Checks
# ------------------------------------------------------------------------------

test: ## Run standard test suite (all non-live tests, $0)
	@printf "$(BLUE)Running standard test suite...$(NC)\n"
	@$(PYTHON) -m pytest -m "not integration_real" -v
	@printf "$(GREEN)✓ Tests passed$(NC)\n"

test-unit: ## Run unit tests only
	@printf "$(BLUE)Running unit tests...$(NC)\n"
	@$(PYTHON) -m pytest tests/unit/ -v

test-integration: ## Run mocked integration tests
	@printf "$(BLUE)Running mocked integration tests...$(NC)\n"
	@$(PYTHON) -m pytest tests/integration/ -m "not integration_real" -v

test-integration-real: docker-check env-check ## Run live integration tests (requires Docker + API key)
	@printf "$(BLUE)Running live integration tests...$(NC)\n"
	@RUN_REAL_INTEGRATION_TESTS=1 $(PYTHON) -m pytest tests/integration_real/ -v -s

test-all: ## Run all test tiers including opt-in live integration tests
	@printf "$(BLUE)Running full test suite...$(NC)\n"
	@RUN_REAL_INTEGRATION_TESTS=1 $(PYTHON) -m pytest tests/ -v

test-coverage: ## Run tests with branch coverage gate (>=75%) and HTML/terminal report
	@printf "$(BLUE)Running tests with branch coverage...$(NC)\n"
	@$(PYTHON) -m pytest -m "not integration_real" --cov=product_value_system --cov-branch --cov-fail-under=75 --cov-report=html --cov-report=term-missing
	@printf "$(GREEN)✓ Coverage report generated in htmlcov/index.html$(NC)\n"

watch-test: ## Re-run unit tests on source/test changes (uses watchfiles if installed, else pytest --looponfail)
	@printf "$(BLUE)Watching tests for changes...$(NC)\n"
	@if $(PYTHON) -c "import watchfiles" 2>/dev/null; then \
		$(PYTHON) -m watchfiles "$(PYTHON) -m pytest tests/unit/ -q" src tests; \
	else \
		printf "$(YELLOW)Tip: install watchfiles (`pip install watchfiles`) for live reload; running single pass.$(NC)\n"; \
		$(PYTHON) -m pytest tests/unit/ -q; \
	fi

lint: ## Run static linting (ruff --line-length 100) and type checking (mypy)
	@printf "$(BLUE)Running linters (ruff + mypy)...$(NC)\n"
	@$(PYTHON) -m ruff check --line-length 100 src/ tests/ scripts/
	@$(PYTHON) -m mypy src/
	@printf "$(GREEN)✓ Linting and type checks passed$(NC)\n"

version-check: ## Verify SemVer parity across pyproject, package.json, Helm Chart, and CITATION.cff
	@$(PYTHON) scripts/bump-version.py --check

format: ## Format Python code using ruff
	@printf "$(BLUE)Formatting code...$(NC)\n"
	@$(PYTHON) -m ruff format src/ tests/ scripts/
	@printf "$(GREEN)✓ Code formatted$(NC)\n"

type-check: ## Run static type checker (mypy)
	@printf "$(BLUE)Running mypy type checks...$(NC)\n"
	@$(PYTHON) -m mypy src/
	@printf "$(GREEN)✓ Type checking passed$(NC)\n"

validate-policies: ## Validate Cedar policy synchronization with Python fallback
	@printf "$(BLUE)Validating Cedar policies...$(NC)\n"
	@$(PYTHON) scripts/validate-policy-sync.py --verbose
	@$(PYTHON) -m pytest tests/policy/test_policy_fallback_sync.py -v
	@printf "$(GREEN)✓ Policy validation passed$(NC)\n"

security-check: ## Run hybrid ML secret scan and adversarial security tests
	@printf "$(BLUE)Running security checks...$(NC)\n"
	@$(PYTHON) -m product_value_system.security.detect_secrets src/ config/ deploy/ prompts/ .github/ web/src/
	@$(PYTHON) -m pytest tests/security/ -m "not integration_real" -v
	@printf "$(GREEN)✓ Security checks passed$(NC)\n"

security-scan: security-scan-trivy security-scan-snyk license-check ## Run Trivy, Snyk/pip-audit & license compliance scans

security-scan-trivy: docker-check ## Scan production Docker image for HIGH/CRITICAL CVEs via Trivy
	@printf "$(BLUE)Running Trivy container vulnerability scan...$(NC)\n"
	@docker build -t product-value-system:dev .
	@trivy image --severity HIGH,CRITICAL --ignore-unfixed --trivyignores .trivyignore --format table product-value-system:dev

security-scan-snyk: ## Scan Python dependencies for vulnerabilities via Snyk or pip-audit
	@printf "$(BLUE)Running Python dependency vulnerability scan...$(NC)\n"
	@if command -v snyk >/dev/null 2>&1; then \
		snyk test --severity-threshold=high --file=requirements.lock; \
	else \
		$(PYTHON) -m pip_audit -r requirements.lock; \
	fi

generate-sbom: docker-check ## Generate CycloneDX & SPDX Software Bill of Materials (sbom/)
	@printf "$(BLUE)Generating SBOM artifacts...$(NC)\n"
	@./scripts/generate-sbom.sh product-value-system:latest sbom

security-report: docker-check ## Generate Trivy JSON scan and triage report via analyze-vulnerabilities.py
	@printf "$(BLUE)Generating vulnerability triage report...$(NC)\n"
	@trivy image --format json --output trivy-report.json product-value-system:latest
	@$(PYTHON) scripts/analyze-vulnerabilities.py trivy-report.json

license-check: ## Audit Python dependency licenses (blocks GPL/AGPL)
	@printf "$(BLUE)Checking Python dependency licenses...$(NC)\n"
	@if $(PYTHON) -c "import piplicenses" 2>/dev/null; then \
		$(PYTHON) -m piplicenses --format=markdown; \
	else \
		printf "$(RED)✗ pip-licenses is not installed. Run: $(PYTHON) -m pip install pip-licenses$(NC)\n"; \
		exit 1; \
	fi

benchmark: ## Run performance benchmark tests
	@printf "$(BLUE)Running performance benchmarks...$(NC)\n"
	@$(PYTHON) -m pytest tests/ -k "performance or benchmark" -v
	@printf "$(GREEN)✓ Benchmarks complete$(NC)\n"

load-test-smoke: ## Run 1-minute k6 smoke load test against BASE_URL
	@printf "$(BLUE)Running k6 smoke load test...$(NC)\n"
	@mkdir -p results
	@k6 run --vus 5 --duration 1m --summary-export=results/smoke-summary.json tests/load/k6-greenfield.js

load-test-greenfield: ## Run full k6 greenfield workload (100 VUs, p99 < 5s)
	@printf "$(BLUE)Running k6 greenfield load test...$(NC)\n"
	@mkdir -p results
	@k6 run --summary-export=results/greenfield-summary.json tests/load/k6-greenfield.js

load-test-brownfield: ## Run k6 brownfield modernization workload (50 VUs, p99 < 10s)
	@printf "$(BLUE)Running k6 brownfield load test...$(NC)\n"
	@mkdir -p results
	@k6 run --summary-export=results/brownfield-summary.json tests/load/k6-brownfield.js

load-test-stress: ## Run k6 stress test up to 10k req/s to identify breaking point
	@printf "$(BLUE)Running k6 stress test...$(NC)\n"
	@mkdir -p results
	@k6 run --summary-export=results/stress-summary.json tests/load/k6-stress-test.js

load-test-soak: ## Run k6 24-hour soak test (override duration via SOAK_DURATION)
	@printf "$(BLUE)Running k6 soak test...$(NC)\n"
	@mkdir -p results
	@k6 run --summary-export=results/soak-summary.json tests/load/k6-soak-test.js

load-test-spike: ## Run k6 10x sudden traffic spike test
	@printf "$(BLUE)Running k6 spike test...$(NC)\n"
	@mkdir -p results
	@k6 run --summary-export=results/spike-summary.json tests/load/k6-spike-test.js

capacity-plan: ## Project pod/node capacity and FinOps cost from results/stress-summary.json
	@printf "$(BLUE)Running capacity planning model...$(NC)\n"
	@$(PYTHON) scripts/capacity-planning.py results/stress-summary.json

# ------------------------------------------------------------------------------
# Demos & Value Stream Examples
# ------------------------------------------------------------------------------

demo: env-check ## Run value stream demo (set EXAMPLE=brownfield/legacy_api or USE_MOCK=1)
	@if [ -z "$(EXAMPLE)" ] || [ "$(EXAMPLE)" = "greenfield/payment_flow" ]; then \
		$(MAKE) demo-greenfield; \
	elif [ "$(EXAMPLE)" = "brownfield/legacy_api" ]; then \
		$(MAKE) demo-brownfield; \
	else \
		printf "$(RED)Usage: make demo EXAMPLE=<greenfield/payment_flow|brownfield/legacy_api>$(NC)\n"; \
		exit 1; \
	fi

demo-greenfield: ## Run AcmeBank greenfield payment notification demo
	@printf "$(BLUE)=== Greenfield Demo: Payment Notifications ===$(NC)\n"
	@$(PYTHON) -m product_value_system.cli.main run examples/greenfield/problem_payment_flow.yaml
	@printf "$(GREEN)✓ Greenfield demo complete (inspect with: pvs list)$(NC)\n"

demo-brownfield: ## Run AcmeBank brownfield legacy Customer API demo
	@printf "$(BLUE)=== Brownfield Demo: Legacy Customer API ===$(NC)\n"
	@$(PYTHON) -m product_value_system.cli.main run examples/brownfield/problem_document_legacy.yaml
	@printf "$(GREEN)✓ Brownfield demo complete (inspect with: pvs list)$(NC)\n"

demo-custom: env-check ## Run a custom problem YAML (prompts for file path)
	@printf "$(BLUE)Running custom value stream demo...$(NC)\n"
	@printf "Enter path to problem YAML [examples/greenfield/problem_payment_flow.yaml]: "; \
	read problem_path; \
	problem_path=$${problem_path:-examples/greenfield/problem_payment_flow.yaml}; \
	$(PYTHON) -m product_value_system.cli.main run "$$problem_path"
	@printf "$(GREEN)✓ Custom demo complete$(NC)\n"

# ------------------------------------------------------------------------------
# Environment, Docker & Packaging
# ------------------------------------------------------------------------------

docker-check: ## Verify Docker daemon is running and reachable
	@printf "$(BLUE)Checking Docker daemon...$(NC)\n"
	@docker info >/dev/null 2>&1 || \
		(printf "$(RED)✗ Docker is not running. Please start Docker Desktop or Docker Engine.$(NC)\n" && exit 1)
	@printf "$(GREEN)✓ Docker is running$(NC)\n"

env-check: ## Verify OPENAI_API_KEY or ANTHROPIC_API_KEY is set (bypass with USE_MOCK=1)
	@printf "$(BLUE)Checking environment configuration...$(NC)\n"
	@if [ "$(USE_MOCK)" = "1" ]; then \
		printf "$(YELLOW)Running with deterministic Mock adapter (USE_MOCK=1)$(NC)\n"; \
	elif [ -z "$$OPENAI_API_KEY" ] && [ -z "$$ANTHROPIC_API_KEY" ]; then \
		printf "$(RED)✗ No LLM API keys detected.$(NC)\n"; \
		printf "$(YELLOW)  Set OPENAI_API_KEY or ANTHROPIC_API_KEY (see .env.example), or pass USE_MOCK=1.$(NC)\n"; \
		exit 1; \
	else \
		printf "$(GREEN)✓ API environment configured$(NC)\n"; \
	fi

docker-build: docker-check ## Build main Product Value System Docker image
	@printf "$(BLUE)Building Docker image (pvs:local)...$(NC)\n"
	@docker build -t pvs:local .
	@printf "$(GREEN)✓ Docker image built$(NC)\n"

docker-build-sandbox: docker-check ## Build isolated agent sandbox Docker image
	@printf "$(BLUE)Building agent sandbox image (pvs/agent-sandbox:latest)...$(NC)\n"
	@docker build -t pvs/agent-sandbox:latest docker/agent-sandbox/
	@printf "$(GREEN)✓ Sandbox image built$(NC)\n"

docker-run: docker-check ## Run Product Value System inside Docker container
	@printf "$(BLUE)Running Docker container...$(NC)\n"
	@docker run --rm -it \
		-v "$(CURDIR):/workspace" \
		-e OPENAI_API_KEY \
		-e ANTHROPIC_API_KEY \
		pvs:local

build: clean ## Build sdist and wheel distribution packages
	@printf "$(BLUE)Building distribution packages...$(NC)\n"
	@$(PYTHON) -m build
	@printf "$(GREEN)✓ Build complete (dist/)$(NC)\n"

publish-test: build ## Upload distribution packages to TestPyPI
	@printf "$(BLUE)Publishing to TestPyPI...$(NC)\n"
	@$(PYTHON) -m twine upload --repository testpypi dist/*
	@printf "$(GREEN)✓ Published to TestPyPI$(NC)\n"

publish: build ## Upload distribution packages to production PyPI (with confirmation)
	@printf "$(RED)Publishing to production PyPI...$(NC)\n"
	@printf "Are you sure? (y/N): "; \
	read confirm; \
	if [ "$$confirm" = "y" ] || [ "$$confirm" = "Y" ]; then \
		$(PYTHON) -m twine upload dist/*; \
		printf "$(GREEN)✓ Published to PyPI$(NC)\n"; \
	else \
		printf "$(YELLOW)Cancelled.$(NC)\n"; \
	fi

docs-serve: ## Build and serve Sphinx project documentation locally with live reload
	@printf "$(BLUE)Serving Sphinx documentation at http://127.0.0.1:8001$(NC)\n"
	@if $(PYTHON) -c "import sphinx_autobuild" 2>/dev/null; then \
		$(PYTHON) -m sphinx_autobuild docs docs/_build/html --port 8001; \
	else \
		printf "$(RED)✗ sphinx-autobuild is not installed. Run: $(PYTHON) -m pip install -e '.[docs]'$(NC)\n"; \
		exit 1; \
	fi

clean: ## Remove build artifacts, caches, and temporary files (idempotent)
	@printf "$(BLUE)Cleaning build artifacts and caches...$(NC)\n"
	@rm -rf build/ dist/ *.egg-info src/*.egg-info .pytest_cache/ .coverage htmlcov/ .mypy_cache/ .ruff_cache/ .cache/
	@find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	@find . -type f -name "*.pyc" -delete 2>/dev/null || true
	@printf "$(GREEN)✓ Cleanup complete$(NC)\n"

platform-info: ## Display host operating system, Python, and Make versions
	@printf "$(BLUE)Platform: $(UNAME_S)$(NC)\n"
	@$(PYTHON) --version
	@$(MAKE) --version | head -n 1

# ------------------------------------------------------------------------------
# Internal Engineering Platform — Control Plane, Worker, OpenAPI & Web Portal
# ------------------------------------------------------------------------------

serve: ## Start the multi-tenant Control Plane ASGI API locally (port 8000)
	@printf "$(BLUE)Starting PVS Control Plane API on http://127.0.0.1:8000...$(NC)\n"
	@$(PYTHON) -m product_value_system serve --reload --allow-anonymous-dev

worker: ## Start the decoupled durable Value Stream worker locally
	@printf "$(BLUE)Starting PVS durable worker...$(NC)\n"
	@$(PYTHON) -m product_value_system worker --engine local --executor orchestrated

test-platform: ## Run Internal Engineering Platform (Sprints 1-5 & hardening) test suite
	@printf "$(BLUE)Running platform test suite...$(NC)\n"
	@$(PYTHON) -m pytest tests/platform/ -v

openapi-export: ## Export live FastAPI OpenAPI 3.x contract to web/openapi.json
	@$(PYTHON) scripts/export-openapi.py --out web/openapi.json

openapi-check: ## Verify web/openapi.json matches the live FastAPI OpenAPI schema
	@$(PYTHON) scripts/export-openapi.py --out web/openapi.json --check

web-install: ## Install Node.js dependencies for the Next.js web/ portal
	@npm --prefix web ci --no-audit --no-fund

web-dev: ## Start the Next.js Internal Engineering Portal in dev mode (port 3000)
	@npm --prefix web run dev

web-typecheck: ## Run strict TypeScript type checking on web/
	@npm --prefix web run typecheck

web-lint: ## Run ESLint on web/
	@npm --prefix web run lint

web-test: ## Run Vitest unit, BFF & component tests on web/
	@npm --prefix web test

web-build: ## Build production standalone Next.js bundle in web/
	@npm --prefix web run build

web-e2e: ## Run real browser Playwright E2E suite against live FastAPI + Next.js
	@npm --prefix web run test:e2e

docker-build-web: docker-check ## Build hardened non-root Next.js Engineering Portal Docker image
	@printf "$(BLUE)Building Web Portal Docker image (pvs-web:local)...$(NC)\n"
	@docker build -t pvs-web:local ./web
	@printf "$(GREEN)✓ Web Portal Docker image built$(NC)\n"

platform-up: docker-check ## Start full local platform stack (Postgres, Redis, API, Worker, Web)
	@printf "$(BLUE)Starting full local Internal Engineering Platform via Docker Compose...$(NC)\n"
	@docker compose up -d --build
	@printf "$(GREEN)✓ Platform ready: Web http://localhost:3000 | API http://localhost:8000/docs$(NC)\n"

platform-down: docker-check ## Stop local Docker Compose platform stack
	@docker compose down

tf-fmt: ## Check Terraform formatting across deploy/terraform/
	@terraform fmt -check -recursive deploy/terraform

tf-validate: ## Initialize (no backend) and validate the AWS EKS & OIDC Terraform stacks
	@terraform -chdir=deploy/terraform/environments/eks-production init -backend=false
	@terraform -chdir=deploy/terraform/environments/eks-production validate
	@terraform -chdir=deploy/terraform/environments/github-oidc-bootstrap init -backend=false
	@terraform -chdir=deploy/terraform/environments/github-oidc-bootstrap validate
