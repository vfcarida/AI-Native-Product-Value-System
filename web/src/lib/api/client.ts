import type {
  ActionRunRecord,
  AGUIStreamEvent,
  AuditSearchResponse,
  AuditVerifyResponse,
  AutomationRecord,
  BlastRadiusResponse,
  BlueprintPermSimResponse,
  BlueprintRecord,
  BoardColumnName,
  CalibrationSessionRecord,
  CampaignProgressResponse,
  CatalogEntityRecord,
  CedarSimulationPayload,
  CedarSimulationResponse,
  ContextGraphQueryResponse,
  ContextXRayResponse,
  CopilotMessageRecord,
  CopilotSessionRecord,
  CreateRunPayload,
  DashboardRecord,
  DashboardWidgetConfig,
  DevXSummaryResponse,
  DigitalTwinPersona,
  DigitalTwinScenario,
  DiscoveryArtifactRecord,
  DurableRunRecord,
  EntityDetailResponse,
  FabricConfigResponse,
  FactoryBlueprintResponse,
  FactoryInitResponse,
  FeatureFlagAnalyticsResponse,
  FeatureFlagAuditResponse,
  FeatureFlagCreateInput,
  FeatureFlagEvaluationResult,
  FeatureFlagRecord,
  FeatureFlagUpdateInput,
  FinOpsSummaryResponse,
  FourAgentSpecReview,
  GovernancePostureResponse,
  GrantOverridePayload,
  GreenLaneEvaluatePayload,
  GreenLaneEvaluateResponse,
  HealthReadyResponse,
  IDPLiveEvent,
  IDPSchedulerStatusResponse,
  IDPSweepResponse,
  InitiativeRecord,
  InstallTileResponse,
  IntegrationMappingPreviewResponse,
  IntegrationRecord,
  MCPToolsCatalogResponse,
  MeasurementScienceMetricsResponse,
  MemoryListResponse,
  MergeQueueStateResponse,
  MissionListResponse,
  MissionMilestone,
  MissionRecord,
  RuleProposalRecord,
  SREIncidentRunRecord,
  HarnessDescriptor,
  FederatedExecResult,
  MyWorkInboxResponse,
  OpenOutcomeRunResponse,
  OpenOutcomeTaskSpecRecord,
  PRAttestationRecord,
  PRGovernanceDecisionRecord,
  PRGovernanceOverviewResponse,
  RolloutWaveRecord,
  RuntimeShieldRecord,
  OutcomesListResponse,
  PowerAnalysisResponse,
  ProductADRRecord,
  ProductExperimentRecord,
  ProductMemoryRecord,
  ProductOutcomeRecord,
  ProductSpecRecord,
  ReadinessScanResponse,
  RepositoryListResponse,
  RepositoryRecord,
  RunListResponse,
  RunSSEEvent,
  ScorecardEvalResponse,
  ScorecardPreviewResponse,
  ScorecardRuleDefinition,
  SelfHealCIResponse,
  SelfServiceActionRecord,
  SessionInfoResponse,
  ShadowParityReportResponse,
  SimulationSessionRecord,
  SkillEvalRunRecord,
  SkillTileListResponse,
  SkillTileRecord,
  SpecDrivenEvalResponse,
  SpecGitSyncResponse,
  SpecInterviewResponse,
  SpotlightResponse,
  SquadListResponse,
  ChatOpsNotificationReceipt,
  LiveDispatchReceipt,
  MissionPresenceParticipant,
  MissionWorkerLogEntry,
  RuleApplyResult,
  RenderedShieldManifestRecord,
  SquadRecord,
  StreamConnectionState,
  TileLintReport,
  TileSecurityScanReport,
  UnifiedMemoryGraphResponse,
  UpsertRepositoryPayload,
  UpsertSquadPayload,
  VerificationGuardReport,
  WorkItemRecord,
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

  listInitiatives(stage?: string): Promise<{ count: number; initiatives: InitiativeRecord[] }> {
    const suffix = stage ? `?stage=${encodeURIComponent(stage)}` : "";
    return requestJson(`/api/proxy/api/v1/initiatives${suffix}`);
  },

  createInitiative(payload: {
    product_name: string;
    title: string;
    problem_statement?: string;
    target_outcome?: string;
    stage?: string;
    repo_ids?: string[];
  }): Promise<InitiativeRecord> {
    return requestJson<InitiativeRecord>("/api/proxy/api/v1/initiatives", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updateInitiative(
    initiativeId: string,
    payload: Partial<Pick<InitiativeRecord, "title" | "problem_statement" | "target_outcome" | "stage" | "ost">>
  ): Promise<InitiativeRecord> {
    return requestJson<InitiativeRecord>(
      `/api/proxy/api/v1/initiatives/${encodeURIComponent(initiativeId)}`,
      { method: "PATCH", body: JSON.stringify(payload) }
    );
  },

  listMemories(params?: {
    status?: string;
    scope?: string;
    initiative_id?: string;
  }): Promise<MemoryListResponse> {
    const qs = new URLSearchParams();
    if (params?.status) qs.set("status", params.status);
    if (params?.scope) qs.set("scope", params.scope);
    if (params?.initiative_id) qs.set("initiative_id", params.initiative_id);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson<MemoryListResponse>(`/api/proxy/api/v1/memory${suffix}`);
  },

  createMemory(payload: {
    content: string;
    initiative_id?: string | null;
    scope?: string;
    category?: string;
    provenance?: string;
    status?: string;
  }): Promise<ProductMemoryRecord> {
    return requestJson<ProductMemoryRecord>("/api/proxy/api/v1/memory", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  reviewMemory(
    memoryId: string,
    decision: "approve" | "reject",
    editedContent?: string
  ): Promise<ProductMemoryRecord> {
    return requestJson<ProductMemoryRecord>(
      `/api/proxy/api/v1/memory/${encodeURIComponent(memoryId)}/review`,
      {
        method: "POST",
        body: JSON.stringify({ decision, edited_content: editedContent }),
      }
    );
  },

  deleteMemory(memoryId: string): Promise<{ deleted: boolean }> {
    return requestJson(`/api/proxy/api/v1/memory/${encodeURIComponent(memoryId)}`, {
      method: "DELETE",
    });
  },

  getUnifiedMemoryGraph(q = ""): Promise<UnifiedMemoryGraphResponse> {
    const suffix = q ? `?q=${encodeURIComponent(q)}` : "";
    return requestJson<UnifiedMemoryGraphResponse>(`/api/proxy/api/v1/memory/graph${suffix}`);
  },

  createCopilotSession(payload: {
    title?: string;
    initiative_id?: string | null;
    active_route?: string;
    context_pills?: string[];
  }): Promise<CopilotSessionRecord> {
    return requestJson<CopilotSessionRecord>("/api/proxy/api/v1/copilot/sessions", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getCopilotSession(sessionId: string): Promise<{
    session: CopilotSessionRecord;
    messages: CopilotMessageRecord[];
  }> {
    return requestJson(`/api/proxy/api/v1/copilot/sessions/${encodeURIComponent(sessionId)}`);
  },

  async streamCopilotMessage(
    sessionId: string,
    payload: {
      message: string;
      active_route?: string;
      initiative_id?: string | null;
      context_pills?: string[];
    },
    onEvent: (ev: AGUIStreamEvent) => void
  ): Promise<void> {
    const res = await fetch(
      `/api/proxy/api/v1/copilot/sessions/${encodeURIComponent(sessionId)}/messages`,
      {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
        body: JSON.stringify(payload),
      }
    );
    if (!res.ok || !res.body) {
      throw new PvsApiError(res.status, `Copilot stream failed (${res.status})`);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop() ?? "";
      for (const block of blocks) {
        const dataLine = block
          .split("\n")
          .find((l) => l.startsWith("data:"));
        if (!dataLine) continue;
        try {
          const parsed = JSON.parse(dataLine.slice(5).trim()) as AGUIStreamEvent;
          onEvent(parsed);
        } catch {
          // ignore malformed keepalive
        }
      }
    }
  },

  listDiscoveryArtifacts(
    initiativeId?: string
  ): Promise<{ count: number; artifacts: DiscoveryArtifactRecord[] }> {
    const suffix = initiativeId
      ? `?initiative_id=${encodeURIComponent(initiativeId)}`
      : "";
    return requestJson(`/api/proxy/api/v1/discovery/artifacts${suffix}`);
  },

  synthesizeInterview(payload: {
    title: string;
    transcript_text: string;
    initiative_id?: string | null;
    append_to_ost?: boolean;
  }): Promise<{ artifact: DiscoveryArtifactRecord; ost_updated: boolean }> {
    return requestJson("/api/proxy/api/v1/discovery/interviews/synthesize", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  detectContradictions(claims: Array<{ source: string; text: string }>): Promise<{
    contradictions_count: number;
    contradictions: Array<{
      claim_a: { source: string; text: string };
      claim_b: { source: string; text: string };
      severity: string;
      reason: string;
    }>;
  }> {
    return requestJson("/api/proxy/api/v1/discovery/evidence/contradictions", {
      method: "POST",
      body: JSON.stringify({ claims }),
    });
  },

  listSimulationPersonas(search?: string): Promise<{
    count: number;
    diversity: Record<string, unknown>;
    personas: DigitalTwinPersona[];
  }> {
    const suffix = search ? `?search=${encodeURIComponent(search)}` : "";
    return requestJson(`/api/proxy/api/v1/simulations/personas${suffix}`);
  },

  listSimulationScenarios(category?: string): Promise<{
    count: number;
    categories: Record<string, number>;
    scenarios: DigitalTwinScenario[];
  }> {
    const suffix = category ? `?category=${encodeURIComponent(category)}` : "";
    return requestJson(`/api/proxy/api/v1/simulations/scenarios${suffix}`);
  },

  listSimulations(
    initiativeId?: string
  ): Promise<{ count: number; simulations: SimulationSessionRecord[] }> {
    const suffix = initiativeId
      ? `?initiative_id=${encodeURIComponent(initiativeId)}`
      : "";
    return requestJson(`/api/proxy/api/v1/simulations${suffix}`);
  },

  runSimulation(payload: {
    scenario_id?: string | null;
    custom_task: string;
    persona_ids: string[];
    custom_persona_descriptions?: string[];
    initiative_id?: string | null;
    max_turns?: number;
    propose_memories?: boolean;
  }): Promise<SimulationSessionRecord> {
    return requestJson<SimulationSessionRecord>("/api/proxy/api/v1/simulations/run", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  computePowerAnalysis(payload: {
    baseline_rate: number;
    mde_relative: number;
    alpha: number;
    power: number;
    daily_traffic: number;
  }): Promise<PowerAnalysisResponse> {
    return requestJson<PowerAnalysisResponse>(
      "/api/proxy/api/v1/experiments/power-analysis",
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  },

  createExperiment(payload: {
    name: string;
    hypothesis: string;
    initiative_id?: string | null;
    baseline_rate: number;
    mde_relative: number;
    alpha: number;
    power: number;
    daily_traffic: number;
    guardrails?: string[];
  }): Promise<ProductExperimentRecord> {
    return requestJson<ProductExperimentRecord>("/api/proxy/api/v1/experiments", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  listExperiments(
    initiativeId?: string
  ): Promise<{ count: number; experiments: ProductExperimentRecord[] }> {
    const suffix = initiativeId
      ? `?initiative_id=${encodeURIComponent(initiativeId)}`
      : "";
    return requestJson(`/api/proxy/api/v1/experiments${suffix}`);
  },

  listSpecs(
    initiativeId?: string
  ): Promise<{ count: number; specs: ProductSpecRecord[] }> {
    const suffix = initiativeId
      ? `?initiative_id=${encodeURIComponent(initiativeId)}`
      : "";
    return requestJson(`/api/proxy/api/v1/specs${suffix}`);
  },

  createSpec(payload: {
    title: string;
    initiative_id?: string | null;
    problem_statement?: string;
    acceptance_criteria?: string[];
    ux_prototype_url?: string;
    ux_states?: string[];
    status?: string;
  }): Promise<ProductSpecRecord> {
    return requestJson<ProductSpecRecord>("/api/proxy/api/v1/specs", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updateSpec(
    specId: string,
    payload: {
      title?: string;
      problem_statement?: string;
      acceptance_criteria?: string[];
      ux_prototype_url?: string;
      ux_states?: string[];
      status?: string;
    }
  ): Promise<ProductSpecRecord> {
    return requestJson<ProductSpecRecord>(
      `/api/proxy/api/v1/specs/${encodeURIComponent(specId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      }
    );
  },

  reviewSpec(
    specId: string,
    autoCreateAdr = true
  ): Promise<{
    spec: ProductSpecRecord;
    review: FourAgentSpecReview;
    adr: ProductADRRecord | null;
  }> {
    return requestJson(
      `/api/proxy/api/v1/specs/${encodeURIComponent(specId)}/review?auto_create_adr=${String(
        autoCreateAdr
      )}`,
      { method: "POST" }
    );
  },

  decomposeSpec(specId: string): Promise<{
    spec_id: string;
    created_count: number;
    items: WorkItemRecord[];
  }> {
    return requestJson(
      `/api/proxy/api/v1/specs/${encodeURIComponent(specId)}/decompose`,
      { method: "POST" }
    );
  },

  listAdrs(params?: {
    initiativeId?: string;
    specId?: string;
  }): Promise<{ count: number; adrs: ProductADRRecord[] }> {
    const qs = new URLSearchParams();
    if (params?.initiativeId) qs.set("initiative_id", params.initiativeId);
    if (params?.specId) qs.set("spec_id", params.specId);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson(`/api/proxy/api/v1/adrs${suffix}`);
  },

  createAdr(payload: {
    title: string;
    initiative_id?: string | null;
    spec_id?: string | null;
    status?: string;
    context?: string;
    decision?: string;
    consequences?: string[];
  }): Promise<ProductADRRecord> {
    return requestJson<ProductADRRecord>("/api/proxy/api/v1/adrs", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updateAdr(
    adrId: string,
    payload: { status?: string; decision?: string; consequences?: string[] }
  ): Promise<ProductADRRecord> {
    return requestJson<ProductADRRecord>(
      `/api/proxy/api/v1/adrs/${encodeURIComponent(adrId)}`,
      { method: "PATCH", body: JSON.stringify(payload) }
    );
  },

  listBoardItems(params?: {
    initiativeId?: string;
    columnName?: BoardColumnName;
  }): Promise<{
    columns: BoardColumnName[];
    count: number;
    items: WorkItemRecord[];
  }> {
    const qs = new URLSearchParams();
    if (params?.initiativeId) qs.set("initiative_id", params.initiativeId);
    if (params?.columnName) qs.set("column_name", params.columnName);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson(`/api/proxy/api/v1/board/items${suffix}`);
  },

  createBoardItem(payload: {
    title: string;
    description?: string;
    initiative_id?: string | null;
    column_name?: BoardColumnName;
    assignee_type?: "human" | "agent";
    assignee_id?: string;
    spec_id?: string | null;
    external_ref?: string;
    target_paths?: string[];
  }): Promise<WorkItemRecord> {
    return requestJson<WorkItemRecord>("/api/proxy/api/v1/board/items", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updateBoardItem(
    itemId: string,
    payload: {
      title?: string;
      description?: string;
      column_name?: BoardColumnName;
      assignee_type?: "human" | "agent";
      assignee_id?: string;
      external_ref?: string;
    }
  ): Promise<WorkItemRecord> {
    return requestJson<WorkItemRecord>(
      `/api/proxy/api/v1/board/items/${encodeURIComponent(itemId)}`,
      { method: "PATCH", body: JSON.stringify(payload) }
    );
  },

  deleteBoardItem(itemId: string): Promise<{ deleted: boolean; item_id: string }> {
    return requestJson(
      `/api/proxy/api/v1/board/items/${encodeURIComponent(itemId)}`,
      { method: "DELETE" }
    );
  },

  assignBoardItemToAgent(
    itemId: string,
    payload: {
      agent_id?: string;
      budget_tier?: "$" | "$$" | "$$$";
      target_paths?: string[];
      require_human_approval?: boolean;
    }
  ): Promise<{
    item: WorkItemRecord;
    run_id: string;
    blast_radius: BlastRadiusResponse | null;
  }> {
    return requestJson(
      `/api/proxy/api/v1/board/items/${encodeURIComponent(itemId)}/assign-agent`,
      { method: "POST", body: JSON.stringify(payload) }
    );
  },

  syncBoardItemExternal(
    itemId: string,
    payload: { provider: "linear" | "jira" | "github_issues"; project_key: string }
  ): Promise<{
    synced: boolean;
    provider: string;
    external_ref: string;
    item: WorkItemRecord;
  }> {
    return requestJson(
      `/api/proxy/api/v1/board/items/${encodeURIComponent(itemId)}/sync-external`,
      { method: "POST", body: JSON.stringify(payload) }
    );
  },

  listOutcomes(initiativeId?: string): Promise<OutcomesListResponse> {
    const suffix = initiativeId
      ? `?initiative_id=${encodeURIComponent(initiativeId)}`
      : "";
    return requestJson<OutcomesListResponse>(`/api/proxy/api/v1/outcomes${suffix}`);
  },

  recordOutcome(payload: {
    metric_name: string;
    initiative_id?: string | null;
    baseline_value: number;
    actual_value: number;
    control_delta_pct?: number;
    twin_predicted_delta_pct?: number;
    attribution_method?: "did" | "psm" | "rdd" | "its";
    ai_cost_usd?: number;
    estimated_value_usd?: number;
    propose_memory?: boolean;
  }): Promise<{
    outcome: ProductOutcomeRecord;
    memory_proposal: ProductMemoryRecord | null;
  }> {
    return requestJson("/api/proxy/api/v1/outcomes", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getGovernancePosture(): Promise<GovernancePostureResponse> {
    return requestJson<GovernancePostureResponse>(
      "/api/proxy/api/v1/governance/posture"
    );
  },

  simulateCedarPolicy(
    payload: CedarSimulationPayload
  ): Promise<CedarSimulationResponse> {
    return requestJson<CedarSimulationResponse>(
      "/api/proxy/api/v1/governance/policy/simulate",
      { method: "POST", body: JSON.stringify(payload) }
    );
  },

  spotlightSearch(q = ""): Promise<SpotlightResponse> {
    const suffix = q ? `?q=${encodeURIComponent(q)}` : "";
    return requestJson<SpotlightResponse>(`/api/proxy/api/v1/idp/spotlight${suffix}`);
  },

  getMyWorkInbox(): Promise<MyWorkInboxResponse> {
    return requestJson<MyWorkInboxResponse>("/api/proxy/api/v1/idp/my-work");
  },

  listBlueprints(): Promise<{ count: number; blueprints: BlueprintRecord[] }> {
    return requestJson("/api/proxy/api/v1/idp/blueprints");
  },

  upsertBlueprint(payload: {
    blueprint_id: string;
    title: string;
    icon?: string;
    description?: string;
    schema?: Record<string, unknown>;
    relations?: Record<string, unknown>;
    mirror_properties?: Record<string, unknown>;
    calculation_properties?: Record<string, unknown>;
    aggregation_properties?: Record<string, unknown>;
    permissions?: Record<string, unknown>;
  }): Promise<BlueprintRecord> {
    return requestJson<BlueprintRecord>("/api/proxy/api/v1/idp/blueprints", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  patchBlueprint(
    blueprintId: string,
    payload: {
      title?: string;
      icon?: string;
      description?: string;
      schema?: Record<string, unknown>;
      relations?: Record<string, unknown>;
      mirror_properties?: Record<string, unknown>;
      calculation_properties?: Record<string, unknown>;
      aggregation_properties?: Record<string, unknown>;
      permissions?: Record<string, unknown>;
    }
  ): Promise<BlueprintRecord> {
    return requestJson<BlueprintRecord>(
      `/api/proxy/api/v1/idp/blueprints/${encodeURIComponent(blueprintId)}`,
      { method: "PATCH", body: JSON.stringify(payload) }
    );
  },

  simulateBlueprintPermissions(
    blueprintId: string,
    payload: { role: string; operation: "read" | "write" | "delete" }
  ): Promise<BlueprintPermSimResponse> {
    return requestJson<BlueprintPermSimResponse>(
      `/api/proxy/api/v1/idp/blueprints/${encodeURIComponent(blueprintId)}/simulate-permissions`,
      { method: "POST", body: JSON.stringify(payload) }
    );
  },

  listCatalogEntities(params?: {
    blueprintId?: string;
    team?: string;
    q?: string;
  }): Promise<{ count: number; entities: CatalogEntityRecord[] }> {
    const qs = new URLSearchParams();
    if (params?.blueprintId) qs.set("blueprint_id", params.blueprintId);
    if (params?.team) qs.set("team", params.team);
    if (params?.q) qs.set("q", params.q);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson(`/api/proxy/api/v1/idp/entities${suffix}`);
  },

  upsertCatalogEntity(payload: {
    blueprint_id: string;
    identifier: string;
    title: string;
    team?: string;
    properties?: Record<string, unknown>;
    relations?: Record<string, unknown>;
    docs_markdown?: string;
    ttl_expires_at?: string | null;
  }): Promise<CatalogEntityRecord> {
    return requestJson<CatalogEntityRecord>("/api/proxy/api/v1/idp/entities", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getCatalogEntityDetail(
    blueprintId: string,
    identifier: string
  ): Promise<EntityDetailResponse> {
    return requestJson<EntityDetailResponse>(
      `/api/proxy/api/v1/idp/entities/${encodeURIComponent(blueprintId)}/${encodeURIComponent(
        identifier
      )}`
    );
  },

  patchCatalogEntity(
    blueprintId: string,
    identifier: string,
    payload: {
      title?: string;
      team?: string;
      properties?: Record<string, unknown>;
      docs_markdown?: string;
    }
  ): Promise<CatalogEntityRecord> {
    return requestJson<CatalogEntityRecord>(
      `/api/proxy/api/v1/idp/entities/${encodeURIComponent(blueprintId)}/${encodeURIComponent(
        identifier
      )}`,
      { method: "PATCH", body: JSON.stringify(payload) }
    );
  },

  listScorecards(
    blueprintId?: string
  ): Promise<{ count: number; scorecards: ScorecardEvalResponse[] }> {
    const suffix = blueprintId ? `?blueprint_id=${encodeURIComponent(blueprintId)}` : "";
    return requestJson(`/api/proxy/api/v1/idp/scorecards${suffix}`);
  },

  createScorecard(payload: {
    blueprint_id: string;
    title: string;
    description?: string;
    rules: Array<Record<string, unknown>>;
  }): Promise<ScorecardEvalResponse> {
    return requestJson<ScorecardEvalResponse>("/api/proxy/api/v1/idp/scorecards", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  previewScorecard(payload: {
    scorecard_id?: string | null;
    blueprint_id: string;
    title?: string;
    levels?: Array<{ name: string; color: string }>;
    rules: ScorecardRuleDefinition[];
  }): Promise<ScorecardPreviewResponse> {
    return requestJson<ScorecardPreviewResponse>(
      "/api/proxy/api/v1/idp/scorecards/preview",
      { method: "POST", body: JSON.stringify(payload) }
    );
  },

  patchScorecard(
    scorecardId: string,
    payload: {
      title?: string;
      description?: string;
      levels?: Array<{ name: string; color: string }>;
      rules?: ScorecardRuleDefinition[];
    }
  ): Promise<ScorecardEvalResponse> {
    return requestJson<ScorecardEvalResponse>(
      `/api/proxy/api/v1/idp/scorecards/${encodeURIComponent(scorecardId)}`,
      { method: "PATCH", body: JSON.stringify(payload) }
    );
  },

  deleteScorecard(scorecardId: string): Promise<{ deleted: boolean; scorecard_id: string }> {
    return requestJson(
      `/api/proxy/api/v1/idp/scorecards/${encodeURIComponent(scorecardId)}`,
      { method: "DELETE" }
    );
  },

  listCampaigns(): Promise<{ count: number; campaigns: CampaignProgressResponse[] }> {
    return requestJson("/api/proxy/api/v1/idp/campaigns");
  },

  createCampaign(payload: {
    title: string;
    description?: string;
    blueprint_id: string;
    scorecard_id: string;
    target_level: string;
    due_date: string;
    owner_team?: string;
  }): Promise<CampaignProgressResponse> {
    return requestJson<CampaignProgressResponse>("/api/proxy/api/v1/idp/campaigns", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  listSelfServiceActions(
    blueprintId?: string
  ): Promise<{ count: number; actions: SelfServiceActionRecord[] }> {
    const suffix = blueprintId ? `?blueprint_id=${encodeURIComponent(blueprintId)}` : "";
    return requestJson(`/api/proxy/api/v1/idp/actions${suffix}`);
  },

  createSelfServiceAction(payload: {
    identifier: string;
    title: string;
    description?: string;
    category?: string;
    operation?: "create" | "day-2" | "delete";
    blueprint_id?: string | null;
    cta_label?: string;
    input_schema?: Record<string, unknown>;
    execution_backend?: string;
    execution_config?: Record<string, unknown>;
    require_approval?: boolean;
    ttl_hours?: number | null;
  }): Promise<SelfServiceActionRecord> {
    return requestJson<SelfServiceActionRecord>("/api/proxy/api/v1/idp/actions", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  deleteSelfServiceAction(actionId: string): Promise<{ deleted: boolean; action_id: string }> {
    return requestJson(
      `/api/proxy/api/v1/idp/actions/${encodeURIComponent(actionId)}`,
      { method: "DELETE" }
    );
  },

  executeSelfServiceAction(
    actionId: string,
    payload: { inputs: Record<string, unknown>; entity_identifier?: string | null }
  ): Promise<ActionRunRecord> {
    return requestJson<ActionRunRecord>(
      `/api/proxy/api/v1/idp/actions/${encodeURIComponent(actionId)}/execute`,
      { method: "POST", body: JSON.stringify(payload) }
    );
  },

  listActionRuns(status?: string): Promise<{ count: number; runs: ActionRunRecord[] }> {
    const suffix = status ? `?status=${encodeURIComponent(status)}` : "";
    return requestJson(`/api/proxy/api/v1/idp/action-runs${suffix}`);
  },

  approveActionRun(actionRunId: string, comment = ""): Promise<ActionRunRecord> {
    return requestJson<ActionRunRecord>(
      `/api/proxy/api/v1/idp/action-runs/${encodeURIComponent(actionRunId)}/approve`,
      { method: "POST", body: JSON.stringify({ comment }) }
    );
  },

  rejectActionRun(actionRunId: string, comment = ""): Promise<ActionRunRecord> {
    return requestJson<ActionRunRecord>(
      `/api/proxy/api/v1/idp/action-runs/${encodeURIComponent(actionRunId)}/reject`,
      { method: "POST", body: JSON.stringify({ comment }) }
    );
  },

  listAutomations(): Promise<{ count: number; automations: AutomationRecord[] }> {
    return requestJson("/api/proxy/api/v1/idp/automations");
  },

  createAutomation(payload: {
    title: string;
    description?: string;
    enabled?: boolean;
    trigger_type: string;
    trigger_blueprint_id?: string | null;
    condition?: Record<string, unknown>;
    action_config?: Record<string, unknown>;
  }): Promise<AutomationRecord> {
    return requestJson<AutomationRecord>("/api/proxy/api/v1/idp/automations", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  deleteAutomation(
    automationId: string
  ): Promise<{ deleted: boolean; automation_id: string }> {
    return requestJson(
      `/api/proxy/api/v1/idp/automations/${encodeURIComponent(automationId)}`,
      { method: "DELETE" }
    );
  },

  patchAutomation(
    automationId: string,
    payload: { enabled?: boolean; title?: string }
  ): Promise<AutomationRecord> {
    return requestJson<AutomationRecord>(
      `/api/proxy/api/v1/idp/automations/${encodeURIComponent(automationId)}`,
      { method: "PATCH", body: JSON.stringify(payload) }
    );
  },

  triggerAutomation(automationId: string): Promise<{
    triggered: boolean;
    automation: AutomationRecord;
    affected_entities: string[];
  }> {
    return requestJson(
      `/api/proxy/api/v1/idp/automations/${encodeURIComponent(automationId)}/trigger`,
      { method: "POST" }
    );
  },

  listDashboards(): Promise<{ count: number; dashboards: DashboardRecord[] }> {
    return requestJson("/api/proxy/api/v1/idp/dashboards");
  },

  upsertDashboard(payload: {
    dashboard_id?: string;
    slug?: string;
    title: string;
    persona?: string;
    description?: string;
    widgets: DashboardWidgetConfig[];
    is_private?: boolean;
  }): Promise<DashboardRecord> {
    return requestJson<DashboardRecord>("/api/proxy/api/v1/idp/dashboards", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  generateAiDashboardWidget(
    prompt: string,
    dashboardId?: string
  ): Promise<{ widget: DashboardWidgetConfig; dashboard: DashboardRecord | null }> {
    return requestJson("/api/proxy/api/v1/idp/dashboards/ai-widget", {
      method: "POST",
      body: JSON.stringify({ prompt, dashboard_id: dashboardId }),
    });
  },

  listIntegrations(): Promise<{ count: number; integrations: IntegrationRecord[] }> {
    return requestJson("/api/proxy/api/v1/idp/integrations");
  },

  updateIntegration(
    integrationId: string,
    payload: { mapping_yaml?: string; sample_payload?: Record<string, unknown>; status?: string }
  ): Promise<IntegrationRecord> {
    return requestJson<IntegrationRecord>(
      `/api/proxy/api/v1/idp/integrations/${encodeURIComponent(integrationId)}`,
      { method: "PATCH", body: JSON.stringify(payload) }
    );
  },

  testIntegrationMapping(
    integrationId: string,
    payload: { mapping_yaml?: string; sample_payload?: Record<string, unknown> }
  ): Promise<IntegrationMappingPreviewResponse> {
    return requestJson<IntegrationMappingPreviewResponse>(
      `/api/proxy/api/v1/idp/integrations/${encodeURIComponent(integrationId)}/test-mapping`,
      { method: "POST", body: JSON.stringify(payload) }
    );
  },

  syncIntegration(
    integrationId: string,
    payload?: {
      mode?: "auto" | "live" | "sample";
      pull_config?: Record<string, unknown>;
    }
  ): Promise<{
    synced: boolean;
    source?: string;
    warning?: string;
    synced_identifiers: string[];
    integration: IntegrationRecord;
  }> {
    return requestJson(
      `/api/proxy/api/v1/idp/integrations/${encodeURIComponent(integrationId)}/sync`,
      {
        method: "POST",
        ...(payload ? { body: JSON.stringify(payload) } : {}),
      }
    );
  },

  getIdpSchedulerStatus(): Promise<IDPSchedulerStatusResponse> {
    return requestJson<IDPSchedulerStatusResponse>(
      "/api/proxy/api/v1/idp/ops/scheduler-status"
    );
  },

  triggerIdpSweep(): Promise<IDPSweepResponse> {
    return requestJson<IDPSweepResponse>("/api/proxy/api/v1/idp/ops/sweep", {
      method: "POST",
    });
  },

  refreshOidcSession(): Promise<{
    refreshed: boolean;
    expiresAt: number;
    user: NonNullable<SessionInfoResponse["user"]>;
  }> {
    return requestJson("/api/auth/refresh", { method: "POST" });
  },

  getFactoryBlueprint(): Promise<FactoryBlueprintResponse> {
    return requestJson<FactoryBlueprintResponse>("/api/proxy/api/v1/fabric/blueprint");
  },

  runFactoryInit(payload?: {
    dry_run?: boolean;
    force?: boolean;
  }): Promise<FactoryInitResponse> {
    return requestJson<FactoryInitResponse>("/api/proxy/api/v1/fabric/init", {
      method: "POST",
      body: JSON.stringify(payload ?? { dry_run: true, force: false }),
    });
  },

  scanRepositoryReadiness(payload?: {
    sync_catalog?: boolean;
    entity_identifier?: string;
    create_board_items?: boolean;
  }): Promise<ReadinessScanResponse> {
    return requestJson<ReadinessScanResponse>(
      "/api/proxy/api/v1/fabric/readiness/scan",
      {
        method: "POST",
        body: JSON.stringify(payload ?? { sync_catalog: true }),
      }
    );
  },

  getContextXRay(params?: {
    paths?: string[];
    q?: string;
    runId?: string;
  }): Promise<ContextXRayResponse> {
    const qs = new URLSearchParams();
    if (params?.paths && params.paths.length > 0) {
      qs.set("paths", params.paths.join(","));
    }
    if (params?.q) qs.set("q", params.q);
    if (params?.runId) qs.set("run_id", params.runId);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson<ContextXRayResponse>(`/api/proxy/api/v1/fabric/xray${suffix}`);
  },

  listRegistryTiles(params?: {
    kind?: string;
    status?: string;
    q?: string;
  }): Promise<SkillTileListResponse> {
    const qs = new URLSearchParams();
    if (params?.kind) qs.set("kind", params.kind);
    if (params?.status) qs.set("status", params.status);
    if (params?.q) qs.set("q", params.q);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson<SkillTileListResponse>(`/api/proxy/api/v1/registry/tiles${suffix}`);
  },

  createRegistryTile(payload: {
    name: string;
    version?: string;
    kind?: SkillTileRecord["kind"];
    description: string;
    instructions: string;
    paths?: string[];
    triggers?: string[];
    dependencies?: string[];
    tags?: string[];
  }): Promise<{
    tile: SkillTileRecord;
    lint: TileLintReport;
    security_scan: TileSecurityScanReport;
  }> {
    return requestJson("/api/proxy/api/v1/registry/tiles", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  lintScanRegistryTile(tileId: string): Promise<{
    tile_id: string;
    tile_name: string;
    lint: TileLintReport;
    security_scan: TileSecurityScanReport;
  }> {
    return requestJson(
      `/api/proxy/api/v1/registry/tiles/${encodeURIComponent(tileId)}/lint-scan`,
      { method: "POST" }
    );
  },

  evaluateRegistryTile(tileId: string): Promise<{
    tile: SkillTileRecord;
    eval_run: SkillEvalRunRecord;
  }> {
    return requestJson(
      `/api/proxy/api/v1/registry/tiles/${encodeURIComponent(tileId)}/eval`,
      { method: "POST" }
    );
  },

  listRegistryTileEvals(
    tileId: string
  ): Promise<{ count: number; eval_runs: SkillEvalRunRecord[] }> {
    return requestJson(
      `/api/proxy/api/v1/registry/tiles/${encodeURIComponent(tileId)}/evals`
    );
  },

  installRegistryTile(tileId: string, dryRun = true): Promise<InstallTileResponse> {
    return requestJson<InstallTileResponse>(
      `/api/proxy/api/v1/registry/tiles/${encodeURIComponent(tileId)}/install`,
      { method: "POST", body: JSON.stringify({ dry_run: dryRun }) }
    );
  },

  listMcpRegistryTools(): Promise<MCPToolsCatalogResponse> {
    return requestJson<MCPToolsCatalogResponse>("/api/proxy/api/v1/registry/mcp-tools");
  },

  crawlOpenApiMcpTools(payload?: {
    namespace?: string;
    owner?: string;
    base_url?: string;
    openapi_spec?: Record<string, unknown>;
  }): Promise<{
    discovered_count: number;
    discovered: unknown[];
    catalog: MCPToolsCatalogResponse;
  }> {
    return requestJson("/api/proxy/api/v1/registry/mcp-tools/crawl", {
      method: "POST",
      body: JSON.stringify(payload ?? {}),
    });
  },

  approveMcpTool(toolName: string): Promise<{
    approved: boolean;
    catalog: MCPToolsCatalogResponse;
  }> {
    return requestJson(
      `/api/proxy/api/v1/registry/mcp-tools/${encodeURIComponent(toolName)}/approve`,
      { method: "POST" }
    );
  },

  revokeMcpTool(toolName: string): Promise<{
    revoked: boolean;
    catalog: MCPToolsCatalogResponse;
  }> {
    return requestJson(
      `/api/proxy/api/v1/registry/mcp-tools/${encodeURIComponent(toolName)}/revoke`,
      { method: "POST" }
    );
  },

  runSpecInterview(
    specId: string,
    answers?: Record<string, string>
  ): Promise<SpecInterviewResponse> {
    return requestJson<SpecInterviewResponse>(
      `/api/proxy/api/v1/specs/${encodeURIComponent(specId)}/interview`,
      { method: "POST", body: JSON.stringify({ answers: answers ?? {} }) }
    );
  },

  runSpecDrivenEval(
    specId: string,
    payload: {
      diff_text?: string;
      changed_files?: string[];
      implementation_summary?: string;
    }
  ): Promise<SpecDrivenEvalResponse> {
    return requestJson<SpecDrivenEvalResponse>(
      `/api/proxy/api/v1/specs/${encodeURIComponent(specId)}/eval`,
      { method: "POST", body: JSON.stringify(payload) }
    );
  },

  syncSpecGit(
    specId: string,
    payload?: { direction?: "export_to_git" | "import_from_git"; dry_run?: boolean }
  ): Promise<SpecGitSyncResponse> {
    return requestJson<SpecGitSyncResponse>(
      `/api/proxy/api/v1/specs/${encodeURIComponent(specId)}/sync-git`,
      {
        method: "POST",
        body: JSON.stringify(payload ?? { direction: "export_to_git", dry_run: true }),
      }
    );
  },

  listMissions(): Promise<MissionListResponse> {
    return requestJson<MissionListResponse>("/api/proxy/api/v1/missions");
  },

  createMission(payload: {
    title: string;
    objective: string;
    budget_tier?: string;
    isolation_mode?: "git_worktree" | "microvm";
    target_paths?: string[];
  }): Promise<MissionRecord> {
    return requestJson<MissionRecord>("/api/proxy/api/v1/missions", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  controlMission(
    missionId: string,
    payload: {
      action: "pause" | "resume" | "steer" | "cancel" | "advance";
      steering_note?: string;
      milestone_id?: string;
      updated_plan_steps?: string[];
    }
  ): Promise<{ detail: string; mission: MissionRecord }> {
    return requestJson(`/api/proxy/api/v1/missions/${encodeURIComponent(missionId)}/control`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  commentAndRepromptMilestone(
    missionId: string,
    milestoneId: string,
    payload: {
      file_path: string;
      line: number;
      body: string;
      trigger_reprompt?: boolean;
    }
  ): Promise<{
    comment: unknown;
    milestone: MissionMilestone;
    mission: MissionRecord;
  }> {
    return requestJson(
      `/api/proxy/api/v1/missions/${encodeURIComponent(
        missionId
      )}/milestones/${encodeURIComponent(milestoneId)}/comments`,
      { method: "POST", body: JSON.stringify(payload) }
    );
  },

  checkMissionMovingTarget(
    missionId: string,
    payload: {
      base_commit_sha: string;
      changed_files: string[];
      create_board_item?: boolean;
    }
  ): Promise<{
    alert: MissionRecord["moving_target_alerts"][number];
    created_board_item_id: string | null;
    mission: MissionRecord;
  }> {
    return requestJson(
      `/api/proxy/api/v1/missions/${encodeURIComponent(missionId)}/moving-target-check`,
      { method: "POST", body: JSON.stringify(payload) }
    );
  },

  runVerificationGuards(payload: {
    file_patches?: Record<string, string>;
    original_files?: Record<string, string>;
    new_files?: Record<string, string>;
  }): Promise<VerificationGuardReport> {
    return requestJson<VerificationGuardReport>("/api/proxy/api/v1/fabric/verify/guards", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  runShadowParityVerify(payload?: {
    service_name?: string;
    primary_label?: string;
    candidate_label?: string;
    cutover_threshold_pct?: number;
    create_board_items?: boolean;
  }): Promise<ShadowParityReportResponse> {
    return requestJson<ShadowParityReportResponse>("/api/proxy/api/v1/fabric/shadow/verify", {
      method: "POST",
      body: JSON.stringify(payload ?? {}),
    });
  },

  listShadowParityRuns(): Promise<{ count: number; runs: ShadowParityReportResponse[] }> {
    return requestJson("/api/proxy/api/v1/fabric/shadow/runs");
  },

  evaluateSelfHealingCi(payload: {
    repo?: string;
    pr_number?: number;
    check_name?: string;
    failure_log: string;
    proposed_files?: Record<string, string>;
    original_files?: Record<string, string>;
    attempt_number?: number;
  }): Promise<SelfHealCIResponse> {
    return requestJson<SelfHealCIResponse>("/api/proxy/api/v1/fabric/ci/self-heal", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getMergeQueueStatus(): Promise<MergeQueueStateResponse> {
    return requestJson<MergeQueueStateResponse>("/api/proxy/api/v1/fabric/merge-queue/status");
  },

  submitToMergeQueue(payload: {
    pr_number: number;
    commit_sha: string;
    changed_lines: number;
    blast_radius_tier?: string;
    utc_hour?: number;
    promote_batch?: boolean;
  }): Promise<{
    decision: {
      pr_number: number;
      commit_sha: string;
      size_class: string;
      action: string;
      reason: string;
    };
    promoted: boolean;
    state: MergeQueueStateResponse;
  }> {
    return requestJson("/api/proxy/api/v1/fabric/merge-queue/submit", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  listRetrospectives(status?: string): Promise<{ count: number; proposals: RuleProposalRecord[] }> {
    const suffix = status ? `?status=${encodeURIComponent(status)}` : "";
    return requestJson(`/api/proxy/api/v1/fabric/retrospectives${suffix}`);
  },

  runRetrospectiveCycle(payload?: {
    guard_violations?: Array<Record<string, unknown>>;
    review_feedback?: Array<Record<string, unknown>>;
  }): Promise<{ compiled_count: number; proposals: RuleProposalRecord[] }> {
    return requestJson("/api/proxy/api/v1/fabric/retrospectives/run", {
      method: "POST",
      body: JSON.stringify(payload ?? {}),
    });
  },

  decideRetrospectiveProposal(
    proposalId: string,
    decision: "approve" | "reject",
    promoteToRegistry = true,
    options?: { applyToWorkspace?: boolean; applyDryRun?: boolean }
  ): Promise<{
    proposal: RuleProposalRecord;
    promoted_tile_id: string | null;
    workspace_apply?: RuleApplyResult | null;
  }> {
    return requestJson(
      `/api/proxy/api/v1/fabric/retrospectives/${encodeURIComponent(proposalId)}/decide`,
      {
        method: "POST",
        body: JSON.stringify({
          decision,
          promote_to_registry: promoteToRegistry,
          apply_to_workspace: options?.applyToWorkspace ?? false,
          apply_dry_run: options?.applyDryRun ?? true,
        }),
      }
    );
  },

  dispatchSreLiveAction(
    runId: string,
    payload?: {
      connector?: "auto" | "github_draft_pr" | "flagger_canary_rollback";
      target_repo?: string;
      base_branch?: string;
      namespace?: string;
      flagger_webhook_url?: string;
    }
  ): Promise<{ run_id: string; receipt: LiveDispatchReceipt }> {
    return requestJson(
      `/api/proxy/api/v1/fabric/sre/runs/${encodeURIComponent(runId)}/dispatch`,
      {
        method: "POST",
        body: JSON.stringify(payload ?? { connector: "auto" }),
      }
    );
  },

  runLiveShadowReplay(payload: {
    service_name?: string;
    endpoint?: string;
    method?: "GET" | "HEAD" | "OPTIONS" | "POST";
    primary_payload: Record<string, unknown>;
    candidate_payload?: Record<string, unknown> | null;
    candidate_url?: string;
    side_effects_isolated?: boolean;
    primary_label?: string;
    candidate_label?: string;
  }): Promise<ShadowParityReportResponse> {
    return requestJson<ShadowParityReportResponse>("/api/proxy/api/v1/fabric/shadow/replay-live", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  listSreRuns(): Promise<{ count: number; runs: SREIncidentRunRecord[] }> {
    return requestJson("/api/proxy/api/v1/fabric/sre/runs");
  },

  triggerCveRemediation(payload: {
    cve_id: string;
    package_name: string;
    installed_version: string;
    fixed_version: string;
    severity?: "low" | "medium" | "high" | "critical";
    service_name?: string;
    affected_files?: string[];
    create_board_item?: boolean;
  }): Promise<{ run: SREIncidentRunRecord; created_board_item_id: string | null }> {
    return requestJson("/api/proxy/api/v1/fabric/sre/cve", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  triggerSloIncident(payload: {
    incident_id: string;
    service_name: string;
    alert_name: string;
    error_rate_pct: number;
    p99_latency_ms: number;
    burn_rate?: number;
    recent_commit_sha?: string;
    affected_files?: string[];
    create_board_item?: boolean;
  }): Promise<{ run: SREIncidentRunRecord; created_board_item_id: string | null }> {
    return requestJson("/api/proxy/api/v1/fabric/sre/incident", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  resolveSreHitl(
    runId: string,
    decision: "approve" | "reject"
  ): Promise<{ run: SREIncidentRunRecord }> {
    return requestJson(`/api/proxy/api/v1/fabric/sre/runs/${encodeURIComponent(runId)}/hitl`, {
      method: "POST",
      body: JSON.stringify({ decision }),
    });
  },

  listFederatedHarnesses(): Promise<{ count: number; harnesses: HarnessDescriptor[] }> {
    return requestJson("/api/proxy/api/v1/fabric/harnesses");
  },

  executeFederatedHarness(payload: {
    harness_id: string;
    task: string;
    target_paths?: string[];
    budget_usd?: number;
    environment?: "local_worktree" | "cloud_microvm";
    dry_run?: boolean;
  }): Promise<FederatedExecResult> {
    return requestJson<FederatedExecResult>("/api/proxy/api/v1/fabric/harnesses/exec", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  captureMilestoneVisualProof(
    missionId: string,
    milestoneId: string,
    payload?: {
      route_tested?: string;
      viewport?: string;
      console_errors?: string[];
    }
  ): Promise<{ visual_proof: NonNullable<MissionMilestone["visual_proof"]>; milestone: MissionMilestone }> {
    return requestJson(
      `/api/proxy/api/v1/missions/${encodeURIComponent(missionId)}/milestones/${encodeURIComponent(
        milestoneId
      )}/visual-proof`,
      {
        method: "POST",
        body: JSON.stringify(payload ?? { route_tested: "/missions", viewport: "1440x900" }),
      }
    );
  },

  updateMissionPresence(
    missionId: string,
    payload: { active_milestone_id?: string | null; cursor_line?: number | null }
  ): Promise<{
    mission_id: string;
    active_count: number;
    participants: MissionPresenceParticipant[];
    recent_logs: MissionWorkerLogEntry[];
  }> {
    return requestJson(
      `/api/proxy/api/v1/missions/${encodeURIComponent(missionId)}/presence`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  },

  appendMissionWorkerLog(
    missionId: string,
    payload: { milestone_id: string; message: string; level?: "debug" | "info" | "warning" | "error" }
  ): Promise<{ log: MissionWorkerLogEntry }> {
    return requestJson(`/api/proxy/api/v1/missions/${encodeURIComponent(missionId)}/logs`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  notifyChatOpsHitl(payload: {
    provider: "slack" | "teams" | "github";
    target_kind: "sre_run" | "retrospective_proposal";
    target_id: string;
    webhook_url?: string;
  }): Promise<{ receipt: ChatOpsNotificationReceipt }> {
    return requestJson("/api/proxy/api/v1/fabric/chatops/notify", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  applyChatOpsHitlDecision(payload: {
    provider: "slack" | "teams" | "github";
    command_text?: string;
    target_kind?: "sre_run" | "retrospective_proposal";
    target_id?: string;
    decision?: "approve" | "reject";
    actor?: string;
  }): Promise<{
    provider: string;
    target_kind: string;
    target_id: string;
    decision: string;
    reviewed_by: string;
    record: Record<string, unknown>;
  }> {
    return requestJson("/api/proxy/api/v1/fabric/chatops/decision", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  listCalibrationSessions(): Promise<{
    tenant_id: string;
    count: number;
    sessions: CalibrationSessionRecord[];
  }> {
    return requestJson("/api/proxy/api/v1/calibration/sessions");
  },

  submitCalibrationAnnotation(
    sessionId: string,
    payload: {
      item_id: string;
      human_rating: number;
      confidence?: "low" | "medium" | "high";
      rationale?: string;
    }
  ): Promise<CalibrationSessionRecord> {
    return requestJson<CalibrationSessionRecord>(
      `/api/proxy/api/v1/calibration/sessions/${encodeURIComponent(sessionId)}/annotate`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  },

  getMeasurementScienceMetrics(): Promise<MeasurementScienceMetricsResponse> {
    return requestJson<MeasurementScienceMetricsResponse>(
      "/api/proxy/api/v1/calibration/metrics"
    );
  },

  listOpenOutcomeTasks(): Promise<{
    tenant_id: string;
    count: number;
    tasks: OpenOutcomeTaskSpecRecord[];
  }> {
    return requestJson("/api/proxy/api/v1/evals/open-outcome/tasks");
  },

  runOpenOutcomeEval(payload: {
    task_id: string;
    submission: Record<string, unknown>;
    sources?: Array<{ url: string; content: string; title?: string; accessible?: boolean }>;
    trace?: Record<string, unknown>;
    delivered_files?: Record<string, string>;
    harness?: string;
    model?: string;
    effort?: string;
    api_equivalent_cost_usd?: number;
    runtime_seconds?: number;
  }): Promise<OpenOutcomeRunResponse> {
    return requestJson<OpenOutcomeRunResponse>("/api/proxy/api/v1/evals/open-outcome/run", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getPRGovernanceOverview(): Promise<PRGovernanceOverviewResponse> {
    return requestJson<PRGovernanceOverviewResponse>(
      "/api/proxy/api/v1/pr-governance/overview"
    );
  },

  triagePRIntake(payload: {
    findings: Array<Record<string, unknown>>;
    max_open_prs_per_team?: number;
    max_weekly_campaign_prs?: number;
    auto_stage_runtime_shields?: boolean;
  }): Promise<Record<string, unknown>> {
    return requestJson("/api/proxy/api/v1/pr-governance/intake/triage", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  transitionRuntimeShield(
    shieldId: string,
    payload: {
      target_stage: "log_and_pass" | "enforce" | "retired_after_patch";
      emergency_kev_override?: boolean;
      retired_by_commit_sha?: string;
    }
  ): Promise<RuntimeShieldRecord> {
    return requestJson<RuntimeShieldRecord>(
      `/api/proxy/api/v1/pr-governance/runtime-shields/${encodeURIComponent(
        shieldId
      )}/transition`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  },

  getRuntimeShieldManifest(
    shieldId: string,
    format: "tetragon" | "falco" | "envoy" | "wafv2" = "tetragon"
  ): Promise<RenderedShieldManifestRecord> {
    return requestJson<RenderedShieldManifestRecord>(
      `/api/proxy/api/v1/pr-governance/runtime-shields/${encodeURIComponent(
        shieldId
      )}/manifest?format=${encodeURIComponent(format)}`
    );
  },

  approvePRGovernance(
    decisionId: string,
    payload: {
      approver_id: string;
      role: "code_owner" | "appsec" | "domain_specialist";
      commit_sha: string;
      review_findings_acknowledged?: boolean;
      comment?: string;
    }
  ): Promise<PRGovernanceDecisionRecord> {
    return requestJson<PRGovernanceDecisionRecord>(
      `/api/proxy/api/v1/pr-governance/prs/${encodeURIComponent(decisionId)}/approve`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  },

  getPRAttestation(attestationId: string): Promise<PRAttestationRecord> {
    return requestJson<PRAttestationRecord>(
      `/api/proxy/api/v1/pr-governance/attestations/${encodeURIComponent(attestationId)}`
    );
  },

  transitionRepoTrust(
    repo: string,
    payload: Record<string, unknown>
  ): Promise<Record<string, unknown>> {
    return requestJson(
      `/api/proxy/api/v1/pr-governance/trust-ladder/${repo
        .split("/")
        .map((seg) => encodeURIComponent(seg))
        .join("/")}/transition`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  },

  runWaveCanaryACA(
    waveId: string,
    payload: {
      baseline_latency_ms: number[];
      canary_latency_ms: number[];
      baseline_error_rates: number[];
      canary_error_rates: number[];
    }
  ): Promise<RolloutWaveRecord> {
    return requestJson<RolloutWaveRecord>(
      `/api/proxy/api/v1/pr-governance/waves/${encodeURIComponent(waveId)}/aca`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  },

  syncPRBlindAuditToCalibration(): Promise<{
    synced_to_calibration: boolean;
    session_id: string;
    sampled_pr_count: number;
    calibration_url: string;
  }> {
    return requestJson("/api/proxy/api/v1/pr-governance/audit-sample/sync-calibration", {
      method: "POST",
    });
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

const KNOWN_IDP_SSE_EVENT_TYPES: readonly string[] = [
  "idp.connected",
  "entity.upserted",
  "entity.deleted",
  "action_run.updated",
  "automation.triggered",
  "campaign.sla_alert",
  "integration.synced",
];

/**
 * Subscribe to real-time tenant-scoped IDP lifecycle events via the BFF SSE proxy.
 */
export function subscribeIdpEvents(
  onEvent: (event: IDPLiveEvent) => void,
  onStatusChange?: (status: StreamConnectionState) => void
): () => void {
  const url = "/api/proxy/api/v1/idp/events/stream?heartbeat_seconds=20";
  onStatusChange?.("connecting");
  const es = new EventSource(url);

  es.onopen = () => onStatusChange?.("live");

  const handleMessage = (msg: MessageEvent<string>) => {
    try {
      const parsed = JSON.parse(msg.data) as IDPLiveEvent;
      if (parsed && typeof parsed.event_type === "string") {
        onEvent(parsed);
      }
    } catch {
      // ignore malformed frames
    }
  };

  es.onmessage = handleMessage;
  for (const evtType of KNOWN_IDP_SSE_EVENT_TYPES) {
    es.addEventListener(evtType, handleMessage as EventListener);
  }
  es.onerror = () => {
    onStatusChange?.(
      es.readyState === EventSource.CLOSED ? "closed" : "reconnecting"
    );
  };

  return () => {
    es.close();
    onStatusChange?.("closed");
  };
}
