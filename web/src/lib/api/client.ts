import type {
  AuditSearchResponse,
  CreateRunPayload,
  DevXSummaryResponse,
  DurableRunRecord,
  FinOpsSummaryResponse,
  GrantOverridePayload,
  RepositoryListResponse,
  RunListResponse,
  RunSSEEvent,
  SessionInfoResponse,
  SquadListResponse,
} from "./types";

export class PvsApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(`PVS API HTTP ${status}: ${detail}`);
    this.name = "PvsApiError";
    this.status = status;
    this.detail = detail;
  }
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
    let detail = res.statusText || "Request failed";
    try {
      const body = (await res.json()) as { detail?: unknown; error?: string };
      if (typeof body.detail === "string") {
        detail = body.detail;
      } else if (body.detail && typeof body.detail === "object") {
        detail = JSON.stringify(body.detail);
      } else if (typeof body.error === "string") {
        detail = body.error;
      }
    } catch {
      // keep statusText fallback
    }
    throw new PvsApiError(res.status, detail);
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

  listRepositories(): Promise<RepositoryListResponse> {
    return requestJson<RepositoryListResponse>("/api/proxy/api/v1/repositories");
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

  getDevXSummary(): Promise<DevXSummaryResponse> {
    return requestJson<DevXSummaryResponse>("/api/proxy/devx");
  },
};

/**
 * Parse a raw SSE data payload into a typed RunSSEEvent.
 */
export function parseRunSsePayload(
  rawData: string,
  fallbackId?: string
): RunSSEEvent | null {
  try {
    const parsed = JSON.parse(rawData) as Record<string, unknown>;
    return {
      seq:
        typeof parsed.seq === "number"
          ? parsed.seq
          : Number.parseInt(fallbackId ?? "0", 10) || 0,
      event_type: String(parsed.event_type ?? "run.event"),
      stage_name: String(parsed.stage_name ?? "unknown"),
      timestamp: String(parsed.timestamp ?? new Date().toISOString()),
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
  onError?: () => void
): () => void {
  const url = `/api/proxy/api/v1/runs/${encodeURIComponent(
    runId
  )}/events?follow=true&timeout_seconds=30`;
  const es = new EventSource(url);

  const handleMessage = (msg: MessageEvent<string>) => {
    const parsed = parseRunSsePayload(msg.data, msg.lastEventId);
    if (parsed) onEvent(parsed);
  };

  es.onmessage = handleMessage;
  const knownEventTypes = [
    "run.started",
    "stage.started",
    "stage.completed",
    "hitl.approval_requested",
    "hitl.approval_progress",
    "hitl.approved",
    "hitl.rejected",
    "pr.draft_opened",
    "run.completed",
    "run.failed",
    "run.cancelled",
  ];
  for (const evtType of knownEventTypes) {
    es.addEventListener(evtType, handleMessage as EventListener);
  }

  es.onerror = () => {
    if (onError) onError();
  };

  return () => {
    es.close();
  };
}
