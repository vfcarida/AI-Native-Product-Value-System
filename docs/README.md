# Documentation Hub — AI-Native Product Value System (v4.1.0)

Organized following the **Diátaxis** documentation framework (Tutorials, How-To Guides, Reference, and Architecture/Explanations).

## 1. Getting Started & Tutorials
- [Repository Overview & Quick Start](../README.md)
- [Zero-Cost Showcases ($0 FinOps, Brownfield, DevX)](../examples/showcases/README.md)
- [Golden Datasets & Evaluation Guide](../golden_datasets/README.md)
- [Product Value Golden Dataset Guide (W2-01, 260 samples)](testing/golden-dataset-guide.md)
- [CI/CD Evaluation Gate Integration](testing/eval-gate-integration.md)
- [Statistical Regression Detection Methodology](testing/regression-detection.md)
- [Real Integration Tests Guide (W2-02, OpenAI / Anthropic / Gemini)](testing/real-integration-tests-guide.md)
- [VCR.py Cassette Management](testing/vcr-cassette-management.md)
- [Contract Testing Guide — All 6 LLM Adapters (Pact v3, W2-03)](testing/contract-testing-guide.md)
- [Pact Broker Setup Guide (Docker Compose & PactFlow)](testing/pact-broker-setup.md)
- [Contract Versioning Strategy & Compatibility Matrix](testing/contract-versioning-strategy.md)
- [Contract Breaking-Change Detection Guide](testing/breaking-change-detection.md)
- [API Key Setup & Security](testing/api-key-setup.md)
- [Test Suite & 4-Tier Verification Guide](../tests/README.md)

## 2. Architecture & Design Decisions
- [System Architecture](ARCHITECTURE.md)
- [C4, Sequence & Trust-Boundary Diagrams](architecture/DIAGRAMS.md)
- [Architecture Decision Records (`ADR-0001`–`ADR-0006`)](adr/README.md)
- [Empirical Benchmarks ($0 Reproducible Suite)](BENCHMARKS.md)

## 3. How-To Guides
- [How-To Index](howto/README.md)
- [Create a Custom Agent](howto/create-custom-agent.md)
- [Define Cedar Authorization Policies](howto/define-policies.md)
- [Write Calibrated Evaluations](howto/write-evaluations.md)
- [Integrate a New Model Provider](howto/integrate-model-provider.md)
- [Anthropic Claude Adapter & Extended Context Caching](adapters/anthropic.md)
- [ADR-008: Anthropic Extended Context Caching](architecture/decisions/ADR-008-anthropic-caching.md)
- [Comprehensive AWS Deployment Guide — ECS Fargate & EKS (W2-04)](DEPLOYMENT.md)
- [ECS Fargate Terraform Stack (`infrastructure/terraform/`)](../infrastructure/terraform/README.md)
- [Deployment Runbooks: Initial](runbooks/deployment/01-initial-deployment.md) · [Upgrade](runbooks/deployment/02-upgrade-deployment.md) · [Rollback](runbooks/deployment/03-rollback-deployment.md) · [Disaster Recovery](runbooks/deployment/04-disaster-recovery.md) · [Scaling](runbooks/deployment/05-scaling.md) · [Security Hardening](runbooks/deployment/06-security-hardening.md) · [Monitoring](runbooks/deployment/monitoring-setup.md) · [Troubleshooting](runbooks/deployment/troubleshooting.md)
- [AWS EKS Production Bootstrap & Deployment Guide](operations/eks-bootstrap-and-deploy.md)
- [Terraform AWS EKS Modules (VPC PrivateLink, Aurora, Redis, IRSA, ESO)](../deploy/terraform/README.md)
- [Kubernetes & AWS EKS Helm Deployment](../deploy/helm/product-value-system/README.md)
- [Progressive Delivery — Istio & Flagger Canary (W3-02)](deployment/progressive-delivery-guide.md) · [Rollback Playbook](deployment/rollback-playbook.md) · [Canary Configuration](deployment/canary-configuration.md)

## 4. Reference
- [API, Package & Contract Reference Index](reference/README.md)
- [All 25 `pvs` CLI Commands](reference/cli/commands.md)
- [Environment Variables Reference](reference/configuration/environment-variables.md)

## 5. Security, Governance & Compliance
- [Security Policy & Hardening Posture](SECURITY.md)
- [Threat Model (OWASP LLM & Agentic Top 10)](THREAT_MODEL.md)
- [SOC2 Compliance Controls](compliance/soc2-controls.md)
- [GDPR Compliance & Data Subject Rights](compliance/gdpr-compliance.md)
- [Cedar Policy Sync Verification](POLICY_SYNC.md)
- [Vulnerability Management & SBOM](security/vulnerability-management.md)
- [Secret Detection (Hybrid Regex + ML)](security/secret-detection.md)
- [Custom Presidio Recognizers Guide](security/custom-recognizers.md)
- [Adversarial Prompt Injection Testing (OWASP LLM01)](security/prompt-injection-testing.md)
- [HashiCorp Vault Integration](security/vault-integration.md)

## 6. Operations, SRE & FinOps
- [Production SLOs & Alerting](operations/slos.md)
- [15-SLO Monitoring Guide (W3-01)](monitoring/slo-guide.md) · [Error Budget Policy](monitoring/error-budget.md) · [AlertManager Routing](monitoring/alerting.md) · [Grafana SLO Dashboards](monitoring/grafana-dashboards.md)
- [Feature Flags Quickstart (W3-03)](feature_flags/quickstart.md) · [Admin UI Guide](feature_flags/admin-ui-guide.md) · [Gradual Rollout Guide](feature_flags/gradual-rollout-guide.md) · [Targeting Rules](feature_flags/targeting-rules.md) · [API Reference](feature_flags/api-reference.md)
- [Trajectory Evaluation Framework (W4-01)](evaluation/trajectory-evaluation.md)
- [Cognitive Reasoning Pattern Library — ReAct, Reflexion & ToT (W4-02)](agents/pattern-library.md)
- [Enhanced Agent Harness — Checkpoint/Restore, Memory & Quality (W4-03)](orchestration/enhanced-harness.md)
- [Behavioral Agent Evaluation (W4-04)](evaluation/behavioral-evaluation.md) · [Optimization Playbook](evaluation/optimization-playbook.md)
- [Saga Pattern Architecture (W5-01 / ADR-009)](architecture/saga-pattern.md) · [Compensation Handbook](architecture/compensation-handbook.md) · [Saga Recovery Runbook](operations/saga-recovery-runbook.md)
- [High Availability Architecture](operations/ha-architecture.md)
- [Disaster Recovery Plan](operations/disaster-recovery-plan.md)
- [Chaos GameDay Scenarios (15)](operations/gameday-scenarios/README.md)
- [On-Call Quick Reference (20 Runbooks)](runbooks/oncall-quick-reference.md)
- [FinOps Cost Management](COST_MANAGEMENT.md)
- [Non-Punitive SPACE & DORA DevX Metrics](devx-metrics.md)
