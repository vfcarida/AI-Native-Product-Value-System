# Feature Flags API Reference (W3-03)

FastAPI entrypoint: `product_value_system.api.feature_flags_api:app` (factory:
`create_feature_flags_app()`).

## Authentication, RBAC, and Rate Limiting

- Supply the key via `Authorization: Bearer <key>` or `X-API-Key: <key>` (constant-time comparison).
- Optionally include `X-Actor: <identity>` to populate `flag_audit_log.changed_by`.
- **Roles**:
  - `admin` (`FEATURE_FLAG_API_KEY`): full read/write access.
  - `viewer` (`FEATURE_FLAG_VIEWER_API_KEY`): read-only access to `GET` endpoints and batch
    evaluation ingestion; mutation routes return `403 Forbidden`.
- Unconfigured keys fail closed with `401 Unauthorized` unless `allow_anonymous_dev=True` is passed
  explicitly in local code.
- Sliding-window rate limit defaults to **1,000 requests/minute** per credential class (`429 Too Many
  Requests` with `Retry-After` header).

## REST Endpoints

| Method | Path | Role | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | Public | Liveness/readiness status and active WebSocket count (`200` / `503`) |
| `GET` | `/metrics` | Viewer / Admin | Prometheus text exposition for evaluations and variant outcomes |
| `GET` | `/api/flags` | Viewer / Admin | List active flags (`?tag=`, `?enabled=`, `?search=`) |
| `GET` | `/api/flags/{flag_key}` | Viewer / Admin | Get flag definition, targeting, rollout, variants, and analytics |
| `POST` | `/api/flags` | Admin | Create flag (`201 Created`, initial rollout defaults to `0%`) |
| `PUT` | `/api/flags/{flag_key}` | Admin | Update metadata, `rollout_percentage` (`0..100`), targeting, or variants |
| `DELETE` | `/api/flags/{flag_key}` | Admin | Soft-delete flag (`deleted_at = NOW()`, `enabled = false`) |
| `POST` | `/api/flags/{flag_key}/toggle` | Admin | Kill switch (`{"enabled": false, "reason": "..."}` or `?enabled=false`) |
| `POST` | `/api/flags/{flag_key}/targeting-rules` | Admin | Atomically replace relational targeting rules |
| `GET` | `/api/flags/{flag_key}/evaluate` | Viewer / Admin | Evaluate for `?user_id=...&attributes=<json>&record=true` |
| `GET` | `/api/flags/{flag_key}/analytics` | Viewer / Admin | Aggregated counts, safe `enabled_rate`, variant split (`?start_date=&end_date=`) |
| `POST` | `/api/flags/{flag_key}/evaluations` | Viewer / Admin | Ingest batched SDK evaluation events (`202 Accepted`) |
| `GET` | `/api/flags/{flag_key}/audit` | Viewer / Admin | Retrieve newest-first audit log entries (`?limit=100`) |

## Example Requests

```bash
# Create flag
curl -sS -X POST http://localhost:8000/api/flags \
  -H "Authorization: Bearer ${FEATURE_FLAG_API_KEY}" \
  -H "Content-Type: application/json" \
  -d '{"key":"enable_claude_opus","name":"Enable Claude Opus","enabled":false,"rollout_percentage":0}'

# Emergency kill switch
curl -sS -X POST http://localhost:8000/api/flags/enable_claude_opus/toggle \
  -H "Authorization: Bearer ${FEATURE_FLAG_API_KEY}" \
  -H "Content-Type: application/json" \
  -d '{"enabled":false,"reason":"SLO latency spike"}'

# Evaluate for user
curl -sS "http://localhost:8000/api/flags/enable_claude_opus/evaluate?user_id=user-123" \
  -H "Authorization: Bearer ${FEATURE_FLAG_API_KEY}"
```

## WebSocket Protocol (`WS /ws/flags`)

Authenticate via `Authorization: Bearer <key>`, `X-API-Key: <key>`, or `?token=<key>` (browser
clients). Unauthorized sockets close with code `4401`.

```json
{"type": "flag_created", "flag_key": "enable_claude_opus", "timestamp": "2026-12-09T18:00:00Z"}
{"type": "flag_updated", "flag_key": "enable_claude_opus", "timestamp": "2026-12-09T18:05:00Z"}
{"type": "flag_deleted", "flag_key": "enable_claude_opus", "timestamp": "2026-12-09T18:10:00Z"}
{"type": "ping"}
{"type": "pong"}
```

## Error Codes

- `400 Bad Request`: Validation failure, malformed `flag_key`, duplicate key, invalid JSON `attributes`, or inverted date window.
- `401 Unauthorized`: Missing or invalid API key.
- `403 Forbidden`: Viewer credential attempting an admin write endpoint.
- `404 Not Found`: Flag does not exist or has been soft-deleted.
- `429 Too Many Requests`: Per-key sliding-window quota exceeded.
- `503 Service Unavailable`: Backing PostgreSQL repository unavailable or timed out.
