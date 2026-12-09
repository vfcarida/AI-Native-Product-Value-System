# Targeting Rules Reference (W3-03)

`FlagEvaluator` evaluates rules deterministically in the exact order below (first match wins):

1. **Soft delete**: If `deleted_at` is set, returns `enabled=False` (`flag_deleted`).
2. **Master kill switch**: If `enabled` is `False`, returns `enabled=False` (`flag_disabled_globally`).
3. **User whitelist**: If `context.user_id` is in `user_whitelist`, returns `enabled=True` (`user_whitelist_match`).
4. **User blacklist**: If `context.user_id` is in `user_blacklist`, returns `enabled=False` (`user_blacklist_match`).
5. **Cohort attribute rules**: Non-empty `cohort_rules` combined with `cohort_logic` (`"and"` or `"or"`). Empty lists evaluate to `False` so flags do not leak at `0%` rollout.
6. **Custom rule groups**: Nested compound objects (`{"logic": "and" | "or", "rules": [...]}`).
7. **Percentage rollout**: SHA-256 consistent bucketing across `10,000` slots (`0%` to `100%`).
8. **Default value**: Returns `flag.default_value` (`default_value`).

## Supported Operators

| Operator | Alias | Expected Value Type | Semantics |
| :--- | :--- | :--- | :--- |
| `equals` | `eq` | scalar | Exact equality |
| `not_equals` | `neq` | scalar | Inequality (requires attribute presence) |
| `in` | — | JSON array | Membership check |
| `not_in` | — | JSON array | Non-membership check (requires attribute presence) |
| `contains` | — | string | Substring inclusion |
| `not_contains` | — | string | Substring exclusion |
| `starts_with` | — | string | Prefix match |
| `ends_with` | — | string | Suffix match |
| `gt` / `gte` / `lt` / `lte` | — | number | Numeric comparison (booleans excluded) |
| `exists` | — | boolean | Presence check on `context.attributes` |
| `regex` | — | string (`<= 200` chars) | Python `re.search`; invalid or oversized patterns safely return `False` |

## Embedded vs. Relational Format

`normalize_targeting()` accepts both the nested `targeting` object and relational
`flag_targeting_rules` rows stored in PostgreSQL (ordered by `priority DESC`):

```json
{
  "targeting": {
    "user_whitelist": ["staff-eng-1", "qa-bot"],
    "user_blacklist": ["sandbox-blocked"],
    "cohort_logic": "and",
    "cohort_rules": [
      {"attribute": "region", "operator": "equals", "value": "US"},
      {"attribute": "tier", "operator": "in", "value": ["premium", "enterprise"]}
    ],
    "custom_rules": [
      {
        "logic": "or",
        "rules": [
          {"attribute": "beta_opt_in", "operator": "equals", "value": true},
          {
            "logic": "and",
            "rules": [
              {"attribute": "region", "operator": "equals", "value": "BR"},
              {"attribute": "account_age_days", "operator": "gte", "value": 90}
            ]
          }
        ]
      }
    ]
  }
}
```

## Variant Allocation

When a flag evaluates to `enabled=True`, variants are assigned via consistent hashing on
`f"{flag_key}:{user_id}:variant"` modulo the sum of variant weights, preserving stable A/B cohorts
across requests and returning attached `metadata` in `FlagEvaluation.metadata`.
