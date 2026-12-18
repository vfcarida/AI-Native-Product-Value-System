# RFC Template (`[RFC] <Short Title>`)

Copy this template into a new **GitHub Discussion** prefixed with `[RFC]` for breaking changes, new platform layers, or major architectural proposals (see [.github/GOVERNANCE.md](../../.github/GOVERNANCE.md)).

```markdown
# [RFC] <Title>

- **Author(s)**: @github-handle
- **Status**: Draft | Under Review | Accepted | Rejected | Superseded
- **Created**: YYYY-MM-DD
- **Target Layer**: Core | Orchestration | Adapters | Security | Evaluation | Observability | DevX

## 1. Motivation & Problem Statement
What problem does this solve? Include concrete links to issues, benchmarks, or user pain points.

## 2. Proposed Design
Describe APIs, schemas, configuration contracts, and architectural boundaries.

## 3. Security, Complexity & FinOps Impact
- OWASP LLM / Cedar policy implications
- Expected McCabe complexity (`<= 15`) and test/mutation coverage plan
- Token / latency / infrastructure cost impact

## 4. Backward Compatibility & Migration Path
Is this a breaking change? Provide exact migration steps or deprecation timeline.

## 5. Alternatives Considered
Why were simpler or competing approaches rejected?

## 6. Open Questions & Rollout Plan
List unresolved decisions and phased delivery milestones.
```

Back to [Community Hub](index.md).
