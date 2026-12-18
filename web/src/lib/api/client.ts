import type {
  AuditSearchResponse,
  AuditVerifyResponse,
  BlastRadiusResponse,
  ContextGraphQueryResponse,
  CreateRunPayload,
  DevXSummaryResponse,
  DurableRunRecord,
  FabricConfigResponse,
  FeatureFlagAnalyticsResponse,
  FeatureFlagAuditResponse,
  FeatureFlagCreateInput,
  FeatureFlagEvaluationResult,
  FeatureFlagRecord,
  FeatureFlagUpdateInput,
  FinOpsSummaryResponse,
  GrantOverridePayload,
  GreenLaneEvaluatePayload,
  GreenLaneEvaluateResponse,
  HealthReadyResponse,
  RepositoryListResponse,
  RepositoryRecord,
  RunListResponse,
  RunSSEEvent,
  SessionInfoResponse,
  SquadListResponse,
  SquadRecord,
  StreamConnectionState,
  UpsertRepositoryPayload,
  UpsertSquadPayload,
} from "./types";

export class PvsApiError extends Error {
  status: number;
  detail: string;
  code?: string;

  constructor(status: number, detail: string, code?: string) {
    super(`PVS API HTTP ${status}: ${detail}`);
    this.name = "PvsApiError";
    this.status = status;
    this.detail = detail;
    this.code = code;
  }
}

export function extractErrorDetail(body: unknown, fallback: string): {
  detail: string;
  code?: string;
} {
  if (!body || typeof body !== "object") return { detail: fallback };
  const record = body as { detail?: unknown; error?: string; message?: string };

  if (typeof record.detail === "string" && record.detail.trim()) {
    return { detail: record.detail };
  }
  if (Array.isArray(record.detail)) {
    const msgs = record.detail
      .map((item) => {
        if (!item || typeof item !== "object") return String(item);
        const rec = item as { loc?: unknown[]; msg?: string };
        const loc = Array.isArray(rec.loc)
          ? rec.loc.filter((p) => p !== "body").join(".")
          : "";
        return loc ? `${loc}: ${rec.msg ?? "invalid"}` : (rec.msg ?? "invalid");
      })
      .filter(Boolean);
    if (msgs.length > 0) return { detail: msgs.join("; "), code: "validation_error" };
  }
  if (record.detail && typeof record.detail === "object") {
    const nested = record.detail as { message?: string; error_code?: string };
    if (typeof nested.message === "string" && nested.message.trim()) {
      return { detail: nested.message, code: nested.error_code };
    }
    return { detail: JSON.stringify(record.detail), code: nested.error_code };
  }
  if (typeof record.error === "string" && record.error.trim()) {
    return { detail: record.error };
  }
  if (typeof record.message === "string" && record.message.trim()) {
    return { detail: record.message };
  }
  return { detail: fallback };
}

async function requestJson<T>(
  path: string,
  init: RequestInit = {}
): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init.headers ?? {}),
    },
    cache: "no-store",
  });

  if (!res.ok) {
    let parsed: { detail: string; code?: string } = {
      detail: res.statusText || "Request failed",
    };
    try {
      const body = (await res.json()) as unknown;
      parsed = extractErrorDetail(body, parsed.detail);
    } catch {
      // keep statusText fallback
    }
    throw new PvsApiError(res.status, parsed.detail, parsed.code);
  }

  return (await res.json()) as T;
}

export const pvsApi = {
  getSession(): Promise<SessionInfoResponse> {
    return requestJson<SessionInfoResponse>("/api/auth/session");
  },

  devLogin(payload: {
    userId: string;
    email: string;
    squadId: string;
    role: string;
    apiKey?: string;
  }): Promise<SessionInfoResponse> {
    return requestJson<SessionInfoResponse>("/api/auth/session", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  logout(): Promise<{ ok: boolean }> {
    return requestJson<{ ok: boolean }>("/api/auth/logout", {
      method: "POST",
    });
  },

  getHealthReady(): Promise<HealthReadyResponse> {
    return requestJson<HealthReadyResponse>("/api/proxy/health/ready");
  },

  listRuns(params?: { status?: string; limit?: number }): Promise<RunListResponse> {
    const qs = new URLSearchParams();
    if (params?.status) qs.set("status", params.status);
    if (params?.limit) qs.set("limit", String(params.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson<RunListResponse>(`/api/proxy/api/v1/runs${suffix}`);
  },

  getRun(runId: string): Promise<DurableRunRecord> {
    return requestJson<DurableRunRecord>(
      `/api/proxy/api/v1/runs/${encodeURIComponent(runId)}`
    );
  },

  createRun(payload: CreateRunPayload): Promise<DurableRunRecord> {
    return requestJson<DurableRunRecord>("/api/proxy/api/v1/runs", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  approveRun(runId: string, comment: string): Promise<DurableRunRecord> {
    return requestJson<DurableRunRecord>(
      `/api/proxy/api/v1/runs/${encodeURIComponent(runId)}/approve`,
      {
        method: "POST",
        body: JSON.stringify({ comment }),
      }
    );
  },

  rejectRun(runId: string, comment: string): Promise<DurableRunRecord> {
    return requestJson<DurableRunRecord>(
      `/api/proxy/api/v1/runs/${encodeURIComponent(runId)}/reject`,
      {
        method: "POST",
        body: JSON.stringify({ comment }),
      }
    );
  },

  listSquads(): Promise<SquadListResponse> {
    return requestJson<SquadListResponse>("/api/proxy/api/v1/squads");
  },

  upsertSquad(payload: UpsertSquadPayload): Promise<SquadRecord> {
    return requestJson<SquadRecord>("/api/proxy/api/v1/squads", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  listRepositories(): Promise<RepositoryListResponse> {
    return requestJson<RepositoryListResponse>("/api/proxy/api/v1/repositories");
  },

  upsertRepository(payload: UpsertRepositoryPayload): Promise<RepositoryRecord> {
    return requestJson<RepositoryRecord>("/api/proxy/api/v1/repositories", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getFinOpsSummary(squadId?: string, limit = 25): Promise<FinOpsSummaryResponse> {
    const qs = new URLSearchParams({ limit: String(limit) });
    if (squadId) qs.set("squad_id", squadId);
    return requestJson<FinOpsSummaryResponse>(
      `/api/proxy/api/v1/finops/summary?${qs.toString()}`
    );
  },

  grantFinOpsOverride(
    squadId: string,
    payload: GrantOverridePayload
  ): Promise<{ override: unknown; budget: FinOpsSummaryResponse["budget"] }> {
    return requestJson(
      `/api/proxy/api/v1/finops/squads/${encodeURIComponent(squadId)}/overrides`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  },

  searchAuditLogs(params?: {
    event_type?: string;
    resource_type?: string;
    limit?: number;
  }): Promise<AuditSearchResponse> {
    const qs = new URLSearchParams();
    if (params?.event_type) qs.set("event_type", params.event_type);
    if (params?.resource_type) qs.set("resource_type", params.resource_type);
    if (params?.limit) qs.set("limit", String(params.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson<AuditSearchResponse>(
      `/api/proxy/api/v1/audit/search${suffix}`
    );
  },

  verifyAuditIntegrity(limit = 500): Promise<AuditVerifyResponse> {
    return requestJson<AuditVerifyResponse>(
      `/api/proxy/api/v1/audit/verify?limit=${encodeURIComponent(String(limit))}`,
      { method: "POST" }
    );
  },

  getAuditExportUrl(format: "csv" | "json", resourceType?: string): string {
    const qs = new URLSearchParams({ export_format: format });
    if (resourceType) qs.set("resource_type", resourceType);
    return `/api/proxy/api/v1/audit/export?${qs.toString()}`;
  },

  getDevXSummary(): Promise<DevXSummaryResponse> {
    return requestJson<DevXSummaryResponse>("/api/proxy/devx");
  },

  listFlags(params?: {
    tag?: string;
    enabled?: boolean;
    search?: string;
  }): Promise<FeatureFlagRecord[]> {
    const qs = new URLSearchParams();
    if (params?.tag) qs.set("tag", params.tag);
    if (typeof params?.enabled === "boolean") qs.set("enabled", String(params.enabled));
    if (params?.search) qs.set("search", params.search);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson<FeatureFlagRecord[]>(`/api/proxy/api/v1/flags${suffix}`);
  },

  getFlag(flagKey: string): Promise<FeatureFlagRecord> {
    return requestJson<FeatureFlagRecord>(
      `/api/proxy/api/v1/flags/${encodeURIComponent(flagKey)}`
    );
  },

  createFlag(payload: FeatureFlagCreateInput): Promise<FeatureFlagRecord> {
    return requestJson<FeatureFlagRecord>("/api/proxy/api/v1/flags", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updateFlag(
    flagKey: string,
    payload: FeatureFlagUpdateInput
  ): Promise<{ status: string; flag: FeatureFlagRecord }> {
    return requestJson<{ status: string; flag: FeatureFlagRecord }>(
      `/api/proxy/api/v1/flags/${encodeURIComponent(flagKey)}`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
      }
    );
  },

  deleteFlag(flagKey: string, reason?: string): Promise<Record<string, unknown>> {
    const suffix = reason ? `?reason=${encodeURIComponent(reason)}` : "";
    return requestJson<Record<string, unknown>>(
      `/api/proxy/api/v1/flags/${encodeURIComponent(flagKey)}${suffix}`,
      { method: "DELETE" }
    );
  },

  toggleFlag(
    flagKey: string,
    enabled?: boolean,
    reason?: string
  ): Promise<{ status: string; flag_key: string; enabled: boolean; flag: FeatureFlagRecord }> {
    return requestJson(
      `/api/proxy/api/v1/flags/${encodeURIComponent(flagKey)}/toggle`,
      {
        method: "POST",
        body: JSON.stringify({ enabled, reason }),
      }
    );
  },

  evaluateFlag(
    flagKey: string,
    userId: string,
    attributes?: Record<string, unknown>,
    record = true
  ): Promise<FeatureFlagEvaluationResult> {
    const qs = new URLSearchParams({ user_id: userId, record: String(record) });
    if (attributes && Object.keys(attributes).length > 0) {
      qs.set("attributes", JSON.stringify(attributes));
    }
    return requestJson<FeatureFlagEvaluationResult>(
      `/api/proxy/api/v1/flags/${encodeURIComponent(flagKey)}/evaluate?${qs.toString()}`
    );
  },

  getFlagAnalytics(flagKey: string): Promise<FeatureFlagAnalyticsResponse> {
    return requestJson<FeatureFlagAnalyticsResponse>(
      `/api/proxy/api/v1/flags/${encodeURIComponent(flagKey)}/analytics`
    );
  },

  getFlagAudit(flagKey: string, limit = 50): Promise<FeatureFlagAuditResponse> {
    return requestJson<FeatureFlagAuditResponse>(
      `/api/proxy/api/v1/flags/${encodeURIComponent(flagKey)}/audit?limit=${limit}`
    );
  },

  getFabricConfig(paths?: string[]): Promise<FabricConfigResponse> {
    const suffix =
      paths && paths.length > 0 ? `?paths=${encodeURIComponent(paths.join(","))}` : "";
    return requestJson<FabricConfigResponse>(`/api/proxy/api/v1/fabric/config${suffix}`);
  },

  indexContextGraph(changedFiles?: string[]): Promise<{
    tenant_id: string;
    index_summary: Record<string, unknown>;
  }> {
    return requestJson("/api/proxy/api/v1/fabric/context/index", {
      method: "POST",
      body: JSON.stringify({ changed_files: changedFiles ?? [] }),
    });
  },

  queryContextGraph(
    q: string,
    maxTokens = 2000
  ): Promise<ContextGraphQueryResponse> {
    const qs = new URLSearchParams({ q, max_tokens: String(maxTokens) });
    return requestJson<ContextGraphQueryResponse>(
      `/api/proxy/api/v1/fabric/context/query?${qs.toString()}`
    );
  },

  computeBlastRadius(
    changedFiles: string[],
    maxHops = 2
  ): Promise<BlastRadiusResponse> {
    return requestJson<BlastRadiusResponse>(
      "/api/proxy/api/v1/fabric/context/blast-radius",
      {
        method: "POST",
        body: JSON.stringify({ changed_files: changedFiles, max_hops: maxHops }),
      }
    );
  },

  evaluateGreenLane(
    payload: GreenLaneEvaluatePayload
  ): Promise<GreenLaneEvaluateResponse> {
    return requestJson<GreenLaneEvaluateResponse>(
      "/api/proxy/api/v1/fabric/green-lane/evaluate",
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  },
};

export const KNOWN_RUN_SSE_EVENT_TYPES: readonly string[] = [
  "run.queued",
  "run.started",
  "stage.started",
  "stage.completed",
  "hitl.approval_requested",
  "hitl.approval_progress",
  "hitl.approval_resolved",
  "github.draft_pr_opened",
  "build.diff",
  "finops.budget_soft_alert",
  "finops.budget_exceeded",
  "run.completed",
  "run.failed",
  "run.cancelled",
];

/**
 * Parse a raw SSE data payload into a typed RunSSEEvent.
 * Supports both backend `created_at` (RunEvent.to_dict) and `timestamp`.
 */
export function parseRunSsePayload(
  rawData: string,
  fallbackId?: string
): RunSSEEvent | null {
  try {
    const parsed = JSON.parse(rawData) as Record<string, unknown>;
    const rawTs = parsed.created_at ?? parsed.timestamp;
    return {
      seq:
        typeof parsed.seq === "number"
          ? parsed.seq
          : Number.parseInt(fallbackId ?? "0", 10) || 0,
      event_type: String(parsed.event_type ?? "run.event"),
      stage_name: String(parsed.stage_name ?? "unknown"),
      timestamp:
        typeof rawTs === "string" && rawTs
          ? rawTs
          : new Date().toISOString(),
      payload:
        parsed.payload && typeof parsed.payload === "object"
          ? (parsed.payload as Record<string, unknown>)
          : {},
    };
  } catch {
    return null;
  }
}

/**
 * Open a browser EventSource to the authenticated BFF SSE proxy for a run.
 * Returns a cleanup callback that closes the stream cleanly.
 */
export function subscribeRunEvents(
  runId: string,
  onEvent: (event: RunSSEEvent) => void,
  onStatusChange?: (status: StreamConnectionState) => void
): () => void {
  const url = `/api/proxy/api/v1/runs/${encodeURIComponent(
    runId
  )}/events?follow=true&timeout_seconds=30`;
  onStatusChange?.("connecting");
  const es = new EventSource(url);

  es.onopen = () => {
    onStatusChange?.("live");
  };

  const handleMessage = (msg: MessageEvent<string>) => {
    const parsed = parseRunSsePayload(msg.data, msg.lastEventId);
    if (parsed) onEvent(parsed);
  };

  es.onmessage = handleMessage;
  for (const evtType of KNOWN_RUN_SSE_EVENT_TYPES) {
    es.addEventListener(evtType, handleMessage as EventListener);
  }

  es.onerror = () => {
    if (es.readyState === EventSource.CLOSED) {
      onStatusChange?.("closed");
    } else {
      onStatusChange?.("reconnecting");
    }
  };

  return () => {
    es.close();
    onStatusChange?.("closed");
  };
}
