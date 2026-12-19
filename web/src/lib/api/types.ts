export type RunStatus =
  | "pending"
  | "running"
  | "waiting_approval"
  | "waiting_budget_override"
  | "completed"
  | "failed"
  | "cancelled";

export type RepoTier = "tier-1" | "tier-2" | "tier-3";

export interface SquadRecord {
  squad_id: string;
  name: string;
  tribe: string;
  oidc_group_dn: string;
  slack_channel_id: string;
  jira_project_key: string;
  monthly_budget_usd: number;
  daily_budget_usd: number;
  per_run_budget_usd: number;
  soft_alert_pct: number;
  created_at?: string;
  updated_at?: string;
}

export interface UpsertSquadPayload {
  squad_id: string;
  name: string;
  tribe?: string;
  oidc_group_dn?: string;
  slack_channel_id?: string;
  jira_project_key?: string;
  monthly_budget_usd?: number;
  daily_budget_usd?: number;
  per_run_budget_usd?: number;
  soft_alert_pct?: number;
}

export interface RepositoryRecord {
  repo_id: string;
  squad_id: string;
  github_full_name: string;
  default_branch: string;
  tier: RepoTier;
  required_approvals: number;
  required_roles: string[];
  sandbox_image: string;
  allowed_egress_domains: string[];
  created_at?: string;
  updated_at?: string;
}

export interface UpsertRepositoryPayload {
  repo_id: string;
  github_full_name: string;
  default_branch?: string;
  tier: RepoTier;
  required_approvals?: number;
  required_roles?: string[];
  sandbox_image?: string;
  allowed_egress_domains?: string[];
}

export interface ApprovalRecord {
  approval_id: string;
  run_id: string;
  tenant_id: string;
  stage_name: string;
  status: "pending" | "approved" | "rejected";
  requested_at: string;
  decided_by: string | null;
  decided_at: string | null;
  comment: string;
}

export interface ApprovalVoteItem {
  decision_id?: string;
  actor_user_id: string;
  actor_role: string;
  decision: string;
  comment?: string;
  decided_at?: string;
  voted_at?: string;
}

export interface QuorumStatus {
  approval_id: string;
  required_approvals: number;
  approvals_received: number;
  required_roles: string[];
  satisfied_roles: string[];
  missing_roles: string[];
  is_satisfied: boolean;
  votes?: ApprovalVoteItem[];
}

export interface RepositoryPolicySnapshot {
  repo_id?: string;
  github_full_name?: string;
  default_branch?: string;
  tier: RepoTier;
  required_approvals: number;
  required_roles: string[];
  block_self_approval?: boolean;
  sandbox_image?: string;
  allowed_egress_domains?: string[];
}

export interface PullRequestArtifact {
  html_url?: string;
  pr_number?: number;
  branch_name?: string;
  repo?: string;
  draft?: boolean;
}

export interface BuildDiffItem {
  path?: string;
  filename?: string;
  action?: string;
  status?: string;
  additions?: number;
  deletions?: number;
  diff?: string;
  patch?: string;
}

export interface StageState {
  status?: string;
  started_at?: string;
  completed_at?: string;
  updated_at?: string;
  requested_at?: string;
  paused_at?: string;
  cost_usd?: number;
  summary?: string;
  error?: string;
  quorum?: QuorumStatus;
  draft_pr_url?: string;
  pr_number?: number;
  review_perspectives?: Record<string, unknown>;
  diff_preview?: string;
  [key: string]: unknown;
}

export interface DurableRunRecord {
  run_id: string;
  tenant_id: string;
  problem_id: string;
  problem_payload: {
    title?: string;
    description?: string;
    repo_id?: string;
    jira_issue_key?: string;
    execution_mode?: string;
    repository_policy?: RepositoryPolicySnapshot;
    metadata?: Record<string, unknown>;
    [key: string]: unknown;
  };
  status: RunStatus;
  current_stage: string;
  created_by: string;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
  total_cost_usd: number;
  stages: Record<string, StageState>;
  artifacts: {
    pull_request?: PullRequestArtifact;
    draft_pr_url?: string;
    parallel_review?: Record<string, unknown>;
    review?: Record<string, unknown>;
    build?: {
      diffs?: BuildDiffItem[];
      tests_passed?: boolean;
      summary?: string;
      [key: string]: unknown;
    };
    specification?: Record<string, unknown>;
    discovery?: Record<string, unknown>;
    measurement?: Record<string, unknown>;
    [key: string]: unknown;
  };
  approvals: ApprovalRecord[];
  quorum?: QuorumStatus;
}

export interface RunListResponse {
  tenant_id: string;
  count: number;
  runs: DurableRunRecord[];
}

export interface SquadListResponse {
  tenant_id: string;
  count: number;
  squads: SquadRecord[];
}

export interface RepositoryListResponse {
  tenant_id: string;
  count: number;
  repositories: RepositoryRecord[];
}

export interface CreateRunPayload {
  problem_id: string;
  title: string;
  description: string;
  require_human_approval: boolean;
  execute_async: boolean;
  repo_id?: string;
  jira_issue_key?: string;
  metadata?: Record<string, unknown>;
}

export interface BudgetLedgerEntry {
  entry_id: string;
  squad_id: string;
  run_id: string;
  stage_name: string;
  provider: string;
  model: string;
  prompt_tokens: number;
  completion_tokens: number;
  cache_read_tokens: number;
  sandbox_seconds: number;
  cost_usd: number;
  created_at: string;
}

export interface BudgetOverrideRecord {
  override_id: string;
  squad_id: string;
  granted_by: string;
  additional_usd: number;
  reason: string;
  expires_at: string;
  revoked_at: string | null;
  audit_event_id: string;
  created_at: string;
}

export interface SquadBudgetStatus {
  squad_id: string;
  monthly_budget_usd: number;
  daily_budget_usd: number;
  active_override_usd: number;
  effective_monthly_limit_usd: number;
  effective_daily_limit_usd: number;
  monthly_spent_usd: number;
  daily_spent_usd: number;
  monthly_utilization_pct: number;
  daily_utilization_pct: number;
  soft_alert_pct: number;
  soft_alert_triggered: boolean;
  hard_cap_exceeded: boolean;
  active_overrides: BudgetOverrideRecord[];
}

export interface FinOpsSummaryResponse {
  budget: SquadBudgetStatus;
  recent_entries_count: number;
  recent_entries: BudgetLedgerEntry[];
}

export interface GrantOverridePayload {
  additional_usd: number;
  reason: string;
  ttl_hours: number;
  run_id?: string;
}

export interface AuditEventRecord {
  event_id?: string;
  event_type: string;
  timestamp: string;
  user_id: string | null;
  subject_id: string | null;
  action: string;
  resource_type: string;
  resource_id: string;
  result: string;
  signature?: string;
  metadata?: Record<string, unknown>;
}

export interface AuditSearchResponse {
  count: number;
  integrity_verified: boolean;
  tampered_event_ids: string[];
  events: AuditEventRecord[];
}

export interface AuditVerifyResponse {
  integrity_verified: boolean;
  checked_count?: number;
  tampered_event_ids: string[];
}

export interface DevXSummaryResponse {
  enabled: boolean;
  aggregate_only: boolean;
  space_scores: Record<string, number>;
  dora_metrics: {
    deployment_frequency_per_day?: number;
    deployment_frequency?: number;
    lead_time_p50_seconds?: number;
    lead_time_mean_seconds?: number;
    lead_time_hours?: number;
    change_failure_rate?: number;
    mttr_seconds?: number;
    mttr_hours?: number;
    performance_tier?: string;
    [key: string]: unknown;
  };
  ai_effectiveness: Record<string, unknown>;
}

export interface HealthReadyResponse {
  status: string;
  checks?: Record<string, { status?: string; detail?: string; message?: string }>;
  timestamp?: string;
}

export interface RunSSEEvent {
  seq: number;
  event_type: string;
  stage_name: string;
  timestamp: string;
  payload: Record<string, unknown>;
}

export type StreamConnectionState = "connecting" | "live" | "reconnecting" | "closed";

export interface SessionInfoResponse {
  authenticated: boolean;
  oidc_configured: boolean;
  dev_login_allowed: boolean;
  user: {
    userId: string;
    email: string;
    name: string;
    squadId: string;
    role: string;
    groups: string[];
    authMode: "oidc" | "dev";
  } | null;
}

export interface FeatureFlagVariant {
  name: string;
  weight: number;
  payload?: Record<string, unknown>;
}

export interface FeatureFlagTargetingRule {
  rule_type: "user_whitelist" | "user_blacklist" | "user_id" | "cohort" | "custom";
  priority?: number;
  condition: Record<string, unknown>;
}

export interface FeatureFlagRecord {
  key: string;
  name: string;
  description?: string;
  flag_type?: "boolean" | "percentage" | "multivariate" | "experiment";
  enabled: boolean;
  rollout_percentage: number;
  variants?: FeatureFlagVariant[];
  targeting?: Record<string, unknown>;
  targeting_rules?: FeatureFlagTargetingRule[];
  tags?: string[];
  created_at?: string;
  updated_at?: string;
}

export interface FeatureFlagCreateInput {
  key: string;
  name: string;
  description?: string;
  flag_type?: "boolean" | "percentage" | "multivariate" | "experiment";
  enabled?: boolean;
  rollout_percentage?: number;
  variants?: FeatureFlagVariant[];
  tags?: string[];
  reason?: string;
}

export interface FeatureFlagUpdateInput {
  name?: string;
  description?: string;
  enabled?: boolean;
  rollout_percentage?: number;
  variants?: FeatureFlagVariant[];
  tags?: string[];
  reason?: string;
}

export interface FeatureFlagEvaluationResult {
  flag_key: string;
  enabled: boolean;
  variant: string | null;
  reason: string;
  timestamp: string;
  payload?: Record<string, unknown>;
}

export interface FeatureFlagAnalyticsResponse {
  flag_key: string;
  total_evaluations: number;
  enabled_count?: number;
  disabled_count?: number;
  variant_distribution?: Record<string, number>;
  variant_outcomes?: Record<string, unknown>;
}

export interface FeatureFlagAuditEntry {
  action: string;
  changed_by?: string;
  reason?: string | null;
  timestamp?: string;
  created_at?: string;
  changes?: Record<string, unknown>;
}

export interface FeatureFlagAuditResponse {
  flag_key: string;
  audit_log: FeatureFlagAuditEntry[];
}

export interface FabricValidationCheck {
  name: string;
  command: string;
  fix_command?: string | null;
  paths: string[];
  timeout_seconds: number;
  required: boolean;
}

export interface FabricReviewRule {
  rule_id: string;
  title: string;
  severity: string;
  guidance: string;
  paths: string[];
  pattern?: string | null;
  enabled: boolean;
}

export interface FabricSkillDefinition {
  name: string;
  description: string;
  paths: string[];
  source_path: string;
}

export interface FabricConfigResponse {
  repo_root: string;
  budget_tier: string;
  max_auto_fixes: number;
  has_agents_md: boolean;
  has_cedar_policy: boolean;
  sources_loaded: string[];
  validation_checks: FabricValidationCheck[];
  review_rules: FabricReviewRule[];
  skills: FabricSkillDefinition[];
}

export interface ContextGraphNodeItem {
  node_id: string;
  node_type: string;
  name: string;
  path: string;
  summary: string;
}

export interface ContextGraphQueryResponse {
  query: string;
  tenant_id: string;
  node_count: number;
  edge_count: number;
  estimated_tokens: number;
  raw_dump_tokens: number;
  token_savings_pct: number;
  nodes: ContextGraphNodeItem[];
  markdown: string;
}

export interface BlastRadiusResponse {
  changed_files: string[];
  directly_affected_count: number;
  transitively_affected_count: number;
  directly_affected_nodes: string[];
  transitively_affected_nodes: string[];
  affected_services: string[];
  protected_paths_touched: string[];
  blast_radius_score: number;
  risk_tier: "low" | "medium" | "high" | "critical";
}

export interface GreenLaneEvaluatePayload {
  repo: string;
  pr_number: number;
  commit_sha: string;
  ci_passed: boolean;
  changed_lines: number;
  repo_tier: string;
  changed_files?: string[];
  security_clean?: boolean;
  secrets_found?: number;
}

export interface GreenLaneDecisionRecord {
  decision_id: string;
  repo: string;
  pr_number: number;
  commit_sha: string;
  approved: boolean;
  route_to_human: boolean;
  risk_tier: string;
  blocking_reasons: string[];
  checks_evaluated: Record<string, boolean>;
  evaluated_at: string;
}

export interface GreenLaneEvaluateResponse {
  decision: GreenLaneDecisionRecord;
  blast_radius: BlastRadiusResponse | null;
}

export interface OSTNode {
  id: string;
  kind: "outcome" | "opportunity" | "solution" | "experiment";
  label: string;
  severity?: string;
  evidence_count?: number;
}

export interface OSTEdge {
  id: string;
  source: string;
  target: string;
}

export interface InitiativeRecord {
  initiative_id: string;
  tenant_id: string;
  product_name: string;
  title: string;
  problem_statement: string;
  target_outcome: string;
  stage: "discovery" | "simulation" | "specification" | "build" | "ship" | "measuring";
  owner_id: string;
  repo_ids: string[];
  ost: { nodes?: OSTNode[]; edges?: OSTEdge[] };
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  counts?: {
    discovery_artifacts: number;
    simulations: number;
    memories: number;
  };
}

export interface ProductMemoryRecord {
  memory_id: string;
  tenant_id: string;
  initiative_id: string | null;
  scope: "organization" | "product" | "squad" | "repository";
  category: string;
  content: string;
  provenance: string;
  status: "pending_review" | "approved" | "rejected";
  confidence: number;
  checksum_sha256: string;
  integrity_verified: boolean;
  created_by: string;
  reviewed_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface MemoryListResponse {
  count: number;
  summary: {
    approved: number;
    pending_review: number;
    rejected: number;
    integrity_failures: number;
  };
  memories: ProductMemoryRecord[];
}

export interface UnifiedGraphNode {
  id: string;
  kind: string;
  label: string;
  subtitle: string;
  provenance: string;
  integrity_verified?: boolean;
}

export interface UnifiedGraphEdge {
  id: string;
  source: string;
  target: string;
  label: string;
}

export interface UnifiedMemoryGraphResponse {
  tenant_id: string;
  node_count: number;
  edge_count: number;
  nodes: UnifiedGraphNode[];
  edges: UnifiedGraphEdge[];
}

export interface CopilotSessionRecord {
  session_id: string;
  tenant_id: string;
  initiative_id: string | null;
  active_route: string;
  context_pills: string[];
  title: string;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface CopilotToolCall {
  tool: string;
  status: string;
  summary: string;
}

export interface CopilotGenUICard {
  card_type: string;
  title: string;
  action_route?: string;
  action_label?: string;
  [key: string]: unknown;
}

export interface CopilotMessageRecord {
  message_id: string;
  session_id: string;
  tenant_id: string;
  role: "user" | "assistant" | "system";
  content: string;
  tool_calls: CopilotToolCall[];
  genui_cards: CopilotGenUICard[];
  created_at: string;
}

export interface AGUIStreamEvent {
  type: string;
  seq: number;
  timestamp: string;
  payload: Record<string, unknown>;
}

export interface DiscoveryArtifactRecord {
  artifact_id: string;
  tenant_id: string;
  initiative_id: string | null;
  kind: string;
  title: string;
  structured: {
    interview_id?: string;
    pain_points?: Array<{ description: string; severity: string; quote?: string }>;
    jobs_to_be_done?: Array<{ situation?: string; motivation?: string; outcome?: string }>;
    quotes?: Array<{ text: string; speaker?: string }>;
    pii_redacted?: boolean;
  };
  created_by: string;
  created_at: string;
}

export interface DigitalTwinPersona {
  id: string;
  name: string;
  demographics: Record<string, unknown>;
  psychographics: Record<string, unknown>;
  behaviors: Record<string, unknown>;
  background: string;
  accessibility_needs?: string[];
}

export interface DigitalTwinScenario {
  id: string;
  name: string;
  description: string;
  task: string;
  required_personas: number;
  complexity: "low" | "medium" | "high";
  category: string;
  max_turns: number;
}

export interface SimulationTranscriptTurn {
  turn?: number;
  speaker?: string;
  persona_id?: string;
  message?: string;
  content?: string;
  [key: string]: unknown;
}

export interface SimulationSessionRecord {
  session_id: string;
  tenant_id: string;
  initiative_id: string | null;
  scenario_id: string;
  scenario_name: string;
  prompt_context: string;
  persona_ids: string[];
  transcript: SimulationTranscriptTurn[];
  feedback: Record<string, unknown>;
  realism: {
    overall_score?: number;
    response_diversity?: number;
    demographic_consistency?: number;
    interaction_plausibility?: number;
    conversational_coherence?: number;
    issues?: string[];
  };
  disclaimer: string;
  created_by: string;
  created_at: string;
}

export interface PowerAnalysisResponse {
  backend: string;
  baseline_rate: number;
  target_rate: number;
  mde_relative: number;
  cohen_h: number;
  alpha: number;
  power: number;
  sample_size_per_group: number;
  total_sample_size: number;
  daily_traffic: number;
  estimated_days: number;
  interpretation: string;
  sensitivity_curve: Array<{
    mde_pct: number;
    sample_per_group: number;
    total_sample: number;
    estimated_days: number;
  }>;
}

export interface ProductExperimentRecord {
  experiment_id: string;
  tenant_id: string;
  initiative_id: string | null;
  name: string;
  hypothesis: string;
  design: Record<string, unknown>;
  power_result: PowerAnalysisResponse;
  status: string;
  created_by: string;
  created_at: string;
}

export interface SpecValidationIssue {
  severity: "error" | "warning" | "info";
  location: string;
  message: string;
}

export interface FourAgentReviewPerspective {
  agent: string;
  perspective: string;
  verdict: "approve" | "approve_with_conditions" | "needs_work";
  findings: string[];
}

export interface FourAgentSpecReview {
  reviewed_at: string;
  overall_recommendation: "approve" | "approve_with_conditions" | "request_changes";
  perspectives: FourAgentReviewPerspective[];
}

export interface ProductSpecRecord {
  spec_id: string;
  tenant_id: string;
  initiative_id: string | null;
  title: string;
  problem_statement: string;
  acceptance_criteria: string[];
  ux_prototype_url: string;
  ux_states: string[];
  completeness_score: number;
  validation_issues: SpecValidationIssue[];
  four_agent_review: FourAgentSpecReview | Record<string, never>;
  status: "draft" | "in_review" | "approved";
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface ProductADRRecord {
  adr_id: string;
  tenant_id: string;
  initiative_id: string | null;
  spec_id: string | null;
  title: string;
  status: "proposed" | "accepted" | "deprecated" | "superseded";
  context: string;
  decision: string;
  consequences: string[];
  created_by: string;
  created_at: string;
  updated_at: string;
}

export type BoardColumnName =
  | "discovery"
  | "spec_ready"
  | "queued"
  | "in_progress"
  | "ci_review"
  | "green_lane"
  | "shipped"
  | "measuring";

export interface WorkItemRecord {
  item_id: string;
  tenant_id: string;
  initiative_id: string | null;
  title: string;
  description: string;
  column_name: BoardColumnName;
  assignee_type: "human" | "agent";
  assignee_id: string;
  spec_id: string | null;
  run_id: string | null;
  external_ref: string;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface ProductOutcomeRecord {
  outcome_id: string;
  tenant_id: string;
  initiative_id: string | null;
  metric_name: string;
  baseline_value: number;
  twin_predicted_delta_pct: number;
  actual_value: number;
  actual_delta_pct: number;
  causal_lift_pct: number;
  attribution_method: "did" | "psm" | "rdd" | "its";
  confidence_interval: [number, number] | number[];
  ai_cost_usd: number;
  estimated_value_usd: number;
  roi_multiple: number;
  calibration_note: string;
  created_by: string;
  created_at: string;
}

export interface OutcomesListResponse {
  count: number;
  summary: {
    total_ai_cost_usd: number;
    total_value_usd: number;
    portfolio_roi_multiple: number;
    avg_twin_error_pp: number;
    twin_calibration_score: number;
  };
  outcomes: ProductOutcomeRecord[];
}

export interface OWASPControlItem {
  id: string;
  name: string;
  control: string;
  status: string;
}

export interface GovernancePostureResponse {
  owasp_llm_coverage: string;
  cedar_policy_sync: string;
  zero_trust_sandbox: string;
  controls: OWASPControlItem[];
}

export interface CedarSimulationPayload {
  principal_name: string;
  principal_role: string;
  trust_level: "low" | "medium" | "high";
  action: string;
  resource: string;
  environment: string;
  has_human_approval: boolean;
  iteration_count: number;
  estimated_cost: number;
}

export interface CedarSimulationResponse {
  allowed: boolean;
  decision: string;
  reason: string;
  policies_matched: string[];
}
