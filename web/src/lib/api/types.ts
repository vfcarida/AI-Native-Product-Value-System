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

export interface BlueprintRecord {
  blueprint_id: string;
  tenant_id: string;
  title: string;
  icon: string;
  description: string;
  schema: {
    properties?: Record<string, { type?: string; enum?: string[]; format?: string; sensitive?: boolean }>;
    required?: string[];
  };
  relations: Record<string, { target: string; title: string; many?: boolean }>;
  mirror_properties: Record<string, { title: string; relation: string; property: string }>;
  calculation_properties: Record<string, { title: string; expression: string; unit?: string }>;
  aggregation_properties: Record<string, { title: string; relation: string; operation: string }>;
  permissions: Record<string, unknown>;
  entity_count?: number;
  created_at: string;
  updated_at: string;
}

export interface ComputedPropertyItem {
  kind: "mirror" | "calculation" | "aggregation";
  title: string;
  value: unknown;
  unit?: string;
}

export interface CatalogEntityRecord {
  entity_id: string;
  tenant_id: string;
  blueprint_id: string;
  identifier: string;
  title: string;
  team: string;
  properties: Record<string, unknown>;
  relations: Record<string, string | string[]>;
  docs_markdown: string;
  ttl_expires_at: string | null;
  ttl_expired?: boolean;
  computed_properties?: Record<string, ComputedPropertyItem>;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface ScorecardRuleCheck {
  rule_id: string;
  title: string;
  level: string;
  passed: boolean;
  actual: unknown;
}

export interface ScorecardEntityResult {
  identifier: string;
  title: string;
  team: string;
  level: string;
  passed_count: number;
  total_rules: number;
  checks: ScorecardRuleCheck[];
}

export interface ScorecardRuleDefinition {
  id: string;
  title: string;
  level: string;
  property: string;
  operator: string;
  value: unknown;
}

export interface ScorecardRecord {
  scorecard_id: string;
  tenant_id: string;
  blueprint_id: string;
  title: string;
  description: string;
  levels: Array<{ name: string; color: string }>;
  rules: ScorecardRuleDefinition[];
}

export interface ScorecardPreviewDiff {
  identifier: string;
  title: string;
  before_level: string | null;
  after_level: string;
  changed: boolean;
}

export interface ScorecardPreviewResponse extends ScorecardEvalResponse {
  dry_run: boolean;
  changed_count: number;
  diffs: ScorecardPreviewDiff[];
}

export interface ScorecardEvalResponse {
  scorecard: ScorecardRecord;
  entity_count: number;
  rules_tested: number;
  rules_passed: number;
  pass_rate_pct: number;
  level_distribution: Record<string, number>;
  rule_summary: Array<{
    id: string;
    title: string;
    level: string;
    passed: number;
    failed: number;
  }>;
  rule_results_by_team: Array<{
    team: string;
    entities: number;
    rules_passed: number;
    rules_total: number;
    pass_rate_pct: number;
  }>;
  entities: ScorecardEntityResult[];
}

export interface CampaignRecord {
  campaign_id: string;
  tenant_id: string;
  title: string;
  description: string;
  blueprint_id: string;
  scorecard_id: string;
  target_level: string;
  due_date: string;
  owner_team: string;
  status: string;
}

export interface CampaignProgressResponse {
  campaign: CampaignRecord;
  days_remaining: number;
  total_entities: number;
  compliant_entities: number;
  compliance_pct: number;
  leaderboard: Array<{
    team: string;
    compliant: number;
    total: number;
    compliance_pct: number;
  }>;
  failing_entities: Array<{
    identifier: string;
    title: string;
    team: string;
    current_level: string;
    missing_rules: string[];
  }>;
}

export interface ActionInputProperty {
  type: "string" | "number" | "boolean" | "entity";
  title?: string;
  enum?: string[];
  default?: unknown;
  required?: boolean;
  blueprint?: string;
}

export interface SelfServiceActionRecord {
  action_id: string;
  tenant_id: string;
  identifier: string;
  title: string;
  description: string;
  icon: string;
  category: string;
  operation: "create" | "day-2" | "delete";
  blueprint_id: string | null;
  cta_label: string;
  input_schema: { properties?: Record<string, ActionInputProperty> };
  execution_backend: string;
  execution_config: Record<string, unknown>;
  require_approval: boolean;
  approver_roles: string[];
  allowed_roles: string[];
  ttl_hours: number | null;
}

export interface ActionRunRecord {
  action_run_id: string;
  tenant_id: string;
  action_id: string;
  action_title: string;
  entity_identifier: string | null;
  status: "pending_approval" | "running" | "succeeded" | "failed" | "rejected";
  inputs: Record<string, unknown>;
  outputs: Record<string, unknown>;
  logs: Array<{ ts: string; msg: string }>;
  triggered_by: string;
  approved_by: string | null;
  linked_run_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface EntityDetailResponse {
  entity: CatalogEntityRecord;
  blueprint: BlueprintRecord | null;
  relation_graph: {
    nodes: Array<{
      id: string;
      blueprint_id: string;
      identifier: string;
      title: string;
      team: string;
      is_root: boolean;
    }>;
    edges: Array<{ id: string; source: string; target: string; label: string }>;
  };
  scorecards: Array<{
    scorecard_id: string;
    title: string;
    result: ScorecardEntityResult | null;
  }>;
  actions: SelfServiceActionRecord[];
  action_runs: ActionRunRecord[];
}

export interface AutomationRecord {
  automation_id: string;
  tenant_id: string;
  title: string;
  description: string;
  enabled: boolean;
  trigger_type: string;
  trigger_blueprint_id: string | null;
  condition: Record<string, unknown>;
  dag_nodes: Array<{ id: string; type: string; label: string; x: number; y: number }>;
  dag_edges: Array<{ id: string; source: string; target: string; label?: string }>;
  action_config: Record<string, unknown>;
  run_count: number;
  last_triggered_at: string | null;
}

export interface DashboardWidgetConfig {
  id: string;
  type: "number_alert" | "scorecard_donut" | "scorecard_bar" | "entity_table" | "action_shortcuts" | "markdown";
  title: string;
  metric?: string;
  tone?: string;
  scorecard_id?: string;
  blueprint_id?: string;
  content?: string;
}

export interface DashboardRecord {
  dashboard_id: string;
  tenant_id: string;
  slug: string;
  title: string;
  persona: string;
  description: string;
  widgets: DashboardWidgetConfig[];
  is_private: boolean;
  created_by: string;
}

export interface IntegrationRecord {
  integration_id: string;
  tenant_id: string;
  kind: string;
  title: string;
  status: string;
  target_blueprint_id: string;
  mapping_yaml: string;
  sample_payload: Record<string, unknown>;
  entities_synced: number;
  last_sync_at: string | null;
  last_error: string;
  event_log: Array<{ ts?: string; level: string; message: string }>;
}

export interface SpotlightItem {
  id: string;
  title: string;
  subtitle: string;
  route: string;
  category: string;
}

export interface SpotlightResponse {
  query: string;
  total: number;
  groups: Record<string, SpotlightItem[]>;
}

export interface MyWorkInboxResponse {
  counts: {
    waiting_for_me: number;
    shipped_without_me: number;
    expired_ttls: number;
    catalog_services: number;
    pending_approvals: number;
    active_campaigns: number;
    connected_integrations: number;
  };
  waiting_for_me: Array<{
    id: string;
    kind: string;
    title: string;
    why_needs_human: string;
    route: string;
    created_at: string;
  }>;
  shipped_without_me: Array<{
    id: string;
    kind: string;
    title: string;
    summary: string;
    route: string;
    timestamp: string;
  }>;
  sla_alerts: Array<{
    id: string;
    severity: string;
    title: string;
    detail: string;
    route: string;
  }>;
}

export interface BlueprintPermSimResponse {
  blueprint_id: string;
  role: string;
  operation: string;
  allowed: boolean;
  reason: string;
  hidden_properties: string[];
  visible_properties: string[];
}

export interface IntegrationMappingPreviewResponse {
  valid: boolean;
  errors: Array<{ line: number; message: string }>;
  entities: Array<{
    blueprint_id: string;
    identifier: string;
    title: string;
    team: string;
    properties: Record<string, unknown>;
  }>;
}

export interface IDPLiveEvent {
  seq: number;
  tenant_id: string;
  event_type: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface IDPSchedulerStatusResponse {
  configured: boolean;
  running: boolean;
  interval_seconds?: number;
  sla_warning_days?: number;
  last_sweep_at?: string | null;
  total_sweeps?: number;
  total_expired_cleaned?: number;
  total_sla_alerts?: number;
  event_bus?: {
    total_events?: number;
    active_subscribers?: number;
    active_tenants?: string[];
  };
}

export interface IDPSweepResponse {
  swept_at: string;
  tenants_checked: string[];
  expired_cleaned: string[];
  sla_alerts: Array<{
    tenant_id: string;
    campaign_id: string;
    title: string;
    days_remaining: number;
    overdue: boolean;
    compliance_pct: number;
    failing_entities: unknown[];
    webhook_delivered: boolean;
  }>;
}

export interface AIPlaybookItem {
  playbook_id: string;
  title: string;
  category: string;
  trigger: string;
  description: string;
  workers: string[];
  hitl_mode: string;
  budget_tier: string;
}

export interface FactoryBlueprintResponse {
  source: string;
  profile: {
    repo_name: string;
    stacks: string[];
    lint_command: string;
    test_command: string;
    typecheck_command: string;
    has_agents_md: boolean;
    has_factory_yaml: boolean;
    has_validation_yaml: boolean;
    has_review_rules: boolean;
    has_ci_workflows: boolean;
  };
  factory_yaml: string;
  spec: Record<string, unknown>;
  blueprint_graph: {
    nodes: Array<{
      id: string;
      type: string;
      label: string;
      worker: string;
      x: number;
      y: number;
    }>;
    edges: Array<{
      id: string;
      source: string;
      target: string;
      label?: string;
    }>;
  };
  playbooks: AIPlaybookItem[];
}

export interface FactoryInitResponse {
  dry_run: boolean;
  profile: FactoryBlueprintResponse["profile"];
  factory_yaml: string;
  blueprint_graph: FactoryBlueprintResponse["blueprint_graph"];
  recommended_playbooks: AIPlaybookItem[];
  files_planned: string[];
  files_written: string[];
  files_skipped: string[];
  file_previews: Record<string, string>;
}

export interface ReadinessPillarScore {
  pillar_id: string;
  title: string;
  score: number;
  status: "strong" | "moderate" | "weak";
  evidence: string[];
  gaps: string[];
  remediations: Array<{ title: string; priority: string; pillar: string }>;
}

export interface ReadinessScanResponse {
  repo_name: string;
  repo_root: string;
  overall_score: number;
  maturity_level: string;
  maturity_label: string;
  evaluated_at: string;
  pillars: ReadinessPillarScore[];
  remediation_actions: Array<{
    title: string;
    priority: string;
    pillar: string;
    current_pillar_score: number;
  }>;
  catalog_synced: boolean;
  created_board_items: string[];
}

export interface CostPerPRBreakdown {
  inference_usd: number;
  compute_sandbox_usd: number;
  retry_overhead_usd: number;
  cache_savings_usd: number;
  total_usd: number;
  input_tokens: number;
  output_tokens: number;
  transparency_mode: string;
  stage_breakdown: Array<{
    stage: string;
    status: string;
    cost_usd: number;
    duration_ms: number;
  }>;
}

export interface ContextXRayResponse {
  tenant_id: string;
  run_id: string | null;
  changed_paths: string[];
  has_agents_md: boolean;
  agents_md_tokens: number;
  subdirectory_rules: Array<{
    source: string;
    paths: string[];
    est_tokens: number;
  }>;
  loaded_skills: Array<{
    name: string;
    version: string;
    source_path: string;
    paths: string[];
    est_tokens: number;
  }>;
  active_review_rules: Array<{
    rule_id: string;
    title: string;
    severity: string;
  }>;
  active_validation_checks: Array<{
    name: string;
    command: string;
    required: boolean;
  }>;
  context_graph_symbols: Array<{
    name: string;
    path: string;
    node_type: string;
  }>;
  mcp_tools_available: string[];
  total_context_tokens: number;
  context_window_limit: number;
  budget_utilization_pct: number;
  cost_per_pr: CostPerPRBreakdown;
}

export interface SkillTileRecord {
  tile_id: string;
  tenant_id: string;
  name: string;
  version: string;
  kind: "skill" | "rule" | "playbook" | "library_spec";
  description: string;
  instructions: string;
  paths: string[];
  triggers: string[];
  dependencies: string[];
  tags: string[];
  author: string;
  sha256: string;
  status: "draft" | "verified" | "deprecated" | "quarantined";
  lint_score: number;
  security_clean: boolean;
  last_eval_delta_pct: number | null;
  activation_count: number;
  est_tokens: number;
  tile_json: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface SkillTileListResponse {
  count: number;
  summary: {
    total: number;
    verified: number;
    quarantined: number;
    total_activations: number;
    avg_eval_delta_pct: number;
  };
  tiles: SkillTileRecord[];
}

export interface TileLintReport {
  tile_name: string;
  valid: boolean;
  score: number;
  errors: string[];
  warnings: string[];
  est_tokens: number;
  sha256: string;
}

export interface TileSecurityScanReport {
  tile_name: string;
  clean: boolean;
  risk_level: "low" | "medium" | "high" | "critical";
  findings: Array<{
    rule_id: string;
    severity: string;
    message: string;
    snippet: string;
  }>;
}

export interface SkillEvalScenarioResult {
  scenario_id: string;
  title: string;
  category: string;
  baseline_passed: boolean;
  with_skill_passed: boolean;
  matched_signals: string[];
  baseline_tokens: number;
  with_skill_tokens: number;
  baseline_turns: number;
  with_skill_turns: number;
}

export interface SkillEvalRunRecord {
  eval_id: string;
  tenant_id: string;
  tile_id: string;
  tile_name: string;
  tile_version: string;
  baseline_pass_rate: number;
  with_skill_pass_rate: number;
  delta_success_pct: number;
  baseline_avg_tokens: number;
  with_skill_avg_tokens: number;
  delta_tokens: number;
  baseline_avg_turns: number;
  with_skill_avg_turns: number;
  delta_turns: number;
  verdict: "approved" | "rejected";
  scenarios: SkillEvalScenarioResult[];
  evaluated_at: string;
}

export interface InstallTileResponse {
  dry_run: boolean;
  tile_name: string;
  version: string;
  sha256: string;
  files: string[];
  lock_entry: Record<string, unknown>;
  activation_count: number;
}

export interface MCPGatewayToolItem {
  name: string;
  description: string;
  namespace: string;
  owner: string;
  source_kind: string;
  source_ref: string;
  tags: string[];
  approved: boolean;
  approved_by: string | null;
  approved_at: string | null;
  category: "auto_discovered" | "platform";
}

export interface MCPToolsCatalogResponse {
  gateway_available: boolean;
  pending_count: number;
  approved_count: number;
  tools: MCPGatewayToolItem[];
}

export interface SpecInterviewQuestion {
  question_id: string;
  category: string;
  question: string;
  why_it_matters: string;
  suggested_answer: string;
}

export interface SpecInterviewResponse {
  spec_id: string;
  readiness: string;
  question_count: number;
  questions: SpecInterviewQuestion[];
  applied_changes: string[];
  spec: ProductSpecRecord;
}

export interface SpecEvalCriterionResult {
  criterion_index: number;
  criterion: string;
  status: "pass" | "partial" | "fail";
  score: number;
  matched_keywords: string[];
  evidence: string;
}

export interface SpecDrivenEvalResponse {
  spec_id: string;
  spec_title: string;
  spec_compliance_score: number;
  passed_count: number;
  partial_count: number;
  failed_count: number;
  has_tests: boolean;
  recommendation: "ship" | "needs_work" | "blocked";
  criteria_results: SpecEvalCriterionResult[];
  drift_warnings: string[];
}

export interface SpecGitSyncResponse {
  direction: string;
  dry_run: boolean;
  file_path: string;
  exists_in_git: boolean;
  synced: boolean;
  drift_status: string;
  markdown_preview: string;
  spec: ProductSpecRecord;
}

export interface GuardViolationItem {
  rule_id: string;
  category: "assertion_integrity" | "anti_shortcut";
  severity: string;
  file_path: string;
  line: number;
  title: string;
  message: string;
  remediation: string;
  excerpt: string;
}

export interface VerificationGuardReport {
  passed: boolean;
  blocking_count: number;
  assertion_violation_count: number;
  shortcut_violation_count: number;
  assertion_violations: GuardViolationItem[];
  shortcut_violations: GuardViolationItem[];
  violations: GuardViolationItem[];
}

export interface ShadowMismatchCluster {
  cluster_id: string;
  fingerprint: string;
  stage: string;
  json_path: string;
  mismatch_kind: string;
  occurrence_count: number;
  avg_length_delta: number;
  example_endpoints: string[];
  remediation_hint: string;
  synthetic_reproducer: Record<string, unknown>;
}

export interface ShadowParityReportResponse {
  run_id: string;
  tenant_id: string;
  service_name: string;
  primary_label: string;
  candidate_label: string;
  total_samples: number;
  matched_samples: number;
  mismatched_samples: number;
  unsafe_side_effect_samples: number;
  parity_pct: number;
  cutover_threshold_pct: number;
  cutover_decision: string;
  privacy_safe: boolean;
  cluster_count: number;
  clusters: ShadowMismatchCluster[];
  evaluated_at: string;
  created_board_items?: string[];
}

export interface SelfHealCIResponse {
  repo: string;
  pr_number: number;
  category: string;
  reason: string;
  runbook: string;
  skipped_as_infra_flake: boolean;
  invariants_passed: boolean;
  invariant_violations: string[];
}

export interface MergeQueueStateResponse {
  main_sha: string;
  verified_main_sha: string;
  pending_shas: string[];
  pending_count: number;
  last_verified_at: string;
  last_action: string;
}

export interface InlineDiffComment {
  comment_id: string;
  file_path: string;
  line: number;
  author: string;
  body: string;
  resolved: boolean;
  reprompt_triggered: boolean;
  created_at: string;
}

export interface MissionMilestone {
  milestone_id: string;
  title: string;
  worker: string;
  target_paths: string[];
  worktree_branch: string;
  worktree_path: string;
  isolation_mode: "git_worktree" | "microvm";
  status: string;
  clean_context_session_id: string;
  heartbeat_at: string;
  stall_timeout_seconds: number;
  plan_steps: string[];
  diff_patch: string;
  diff_file: string;
  diff_comments: InlineDiffComment[];
  visual_proof: {
    captured: boolean;
    kind: string;
    summary: string;
    proof_id?: string;
    route_tested?: string;
    viewport?: string;
    status?: string;
    console_error_count?: number;
    failed_request_count?: number;
    preview_data_uri?: string;
    trace_ref?: string;
    sha256?: string;
    evidence_markdown?: string;
  } | null;
  verification_summary: {
    passed: boolean;
    blocking_count: number;
  } | null;
}

export interface MissionRecord {
  mission_id: string;
  tenant_id: string;
  title: string;
  objective: string;
  status: string;
  spec_id: string | null;
  budget_tier: string;
  base_branch: string;
  base_commit_sha: string;
  milestones: MissionMilestone[];
  moving_target_alerts: Array<{
    alert_id: string;
    base_commit_sha: string;
    previous_base_sha: string;
    overlapping_files: string[];
    drift_detected: boolean;
    recommended_action: string;
    detected_at: string;
  }>;
  participants: string[];
  steering_notes: Array<{
    author: string;
    note: string;
    created_at: string;
  }>;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface MissionListResponse {
  count: number;
  task_matrix: {
    queued: number;
    working: number;
    waiting_human: number;
    paused: number;
    shipped: number;
  };
  missions: MissionRecord[];
}

export interface RuleProposalRecord {
  proposal_id: string;
  tenant_id: string;
  kind: "agents_md_rule" | "review_rule" | "context_tile" | "prune_rule";
  target_file: string;
  title: string;
  rationale: string;
  rule_content: string;
  source_category: string;
  source_signals: Array<Record<string, unknown>>;
  empirical_delta_pct: number;
  empirical_verdict: string;
  status: "pending" | "approved" | "rejected";
  reviewed_by: string;
  created_at: string;
  updated_at: string;
}

export interface SREIncidentRunRecord {
  run_id: string;
  tenant_id: string;
  trigger_kind: "cve_advisory" | "slo_incident";
  title: string;
  severity: string;
  service_name: string;
  blast_radius_score: number;
  risk_tier: string;
  affected_services: string[];
  rca_summary: string;
  recommended_action: string;
  proposed_patch: string;
  verification_guard_passed: boolean;
  verification_guard_blocking: number;
  hitl_status: "pending_approval" | "approved" | "rejected";
  reviewed_by: string;
  draft_pr_metadata: Record<string, unknown>;
  rollback_manifest: Record<string, unknown>;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface HarnessDescriptor {
  harness_id: string;
  display_name: string;
  vendor: string;
  command_template: string;
  protocols: string[];
  supports_worktree: boolean;
  supports_microvm: boolean;
  avg_cost_per_task_usd: number;
  governance_invariants: string[];
}

export interface HandoffBundle {
  handoff_id: string;
  harness_id: string;
  source_env: string;
  target_env: string;
  worktree_branch: string;
  context_manifest_sha256: string;
  checkpoint_stage: string;
  clean_context_session_id: string;
  resumable: boolean;
  created_at: string;
}

export interface RuleApplyResult {
  proposal_id: string;
  target_path: string;
  applied: boolean;
  dry_run: boolean;
  changed: boolean;
  unified_diff: string;
  details: Record<string, unknown>;
}

export interface LiveDispatchReceipt {
  receipt_id: string;
  connector: "github_draft_pr" | "flagger_canary_rollback" | "rule_writer";
  status: "dispatched" | "manifest_ready" | "dry_run" | "blocked" | "failed";
  external_ref: string;
  external_url: string;
  details: Record<string, unknown>;
  dispatched_at: string;
}

export interface MissionPresenceParticipant {
  user_id: string;
  role: string;
  active_milestone_id: string | null;
  cursor_line: number | null;
  last_seen_at: string;
}

export interface MissionWorkerLogEntry {
  log_id: string;
  milestone_id: string;
  level: string;
  actor: string;
  message: string;
  created_at: string;
}

export interface ChatOpsNotificationReceipt {
  receipt_id: string;
  provider: "slack" | "teams" | "github";
  target_kind: "sre_run" | "retrospective_proposal";
  target_id: string;
  status: string;
  card_payload: Record<string, unknown>;
  details: Record<string, unknown>;
  sent_at: string;
}

export interface FederatedExecResult {
  exec_id: string;
  harness_id: string;
  status: string;
  exit_code: number;
  cedar_allowed: boolean;
  budget_ok: boolean;
  verification_passed: boolean;
  estimated_cost_usd: number;
  budget_usd: number;
  blocking_reasons: string[];
  context_manifest_sha256: string;
  context_tokens: number;
  handoff_bundle: HandoffBundle;
  live_worktree_output?: Record<string, unknown> | null;
  executed_at: string;
}

export interface BlindHumanAnnotation {
  annotation_id: string;
  session_id: string;
  item_id: string;
  reviewer_id: string;
  human_rating: number;
  ai_rating: number;
  confidence: "low" | "medium" | "high" | string;
  rationale: string;
  created_at: string;
}

export interface CalibrationItemRecord {
  item_id: string;
  task_id: string;
  task_summary?: string;
  claim?: string;
  cited_url?: string;
  source_excerpt?: string;
  component_id?: string;
  component_title?: string;
  weight?: number;
  is_trap?: boolean;
  anchor_1?: string;
  anchor_3?: string;
  anchor_5?: string;
  submitted_excerpt?: string;
  direct_findings?: Array<{ criterion_id: string; passed: boolean; detail: string }>;
  grounding_findings?: Array<{ claim_id: string; verdict: string; defect_kind: string }>;
  ai_rating: number | null;
  ai_label: string | null;
  ai_rationale: string | null;
  human_annotation: BlindHumanAnnotation | null;
}

export interface CalibrationSessionRecord {
  session_id: string;
  tenant_id: string;
  title: string;
  mode: "grounding" | "rubric";
  status: "open" | "completed" | string;
  total_items: number;
  reviewed_items: number;
  judge_unlocked: boolean;
  agreement: {
    n: number;
    weighted_cohen_kappa: number;
    exact_agreement: number;
  } | null;
  items: CalibrationItemRecord[];
  created_at: string;
  updated_at: string;
}

export interface ParetoFrontierPoint {
  config_id: string;
  harness: string;
  model: string;
  effort: string;
  runs: number;
  strict_pass_rate: number;
  strict_pass_pct: number;
  mean_score: number;
  mean_cost_usd: number;
  mean_runtime_seconds: number;
  format_failure_rate: number;
  is_pareto_optimal: boolean;
  by_category_pass_rate: Record<string, number>;
}

export interface MeasurementScienceMetricsResponse {
  tenant_id: string;
  human_calibration: {
    grounding_weighted_kappa: number | null;
    grounding_samples: number;
    rubric_weighted_kappa: number | null;
    rubric_samples: number;
  };
  seeded_fault_validation: {
    total_seeded_failures: number;
    detected_seeded_failures: number;
    overall_detection_rate: number;
    control_total: number;
    control_false_positives: number;
    control_false_positive_rate: number;
    per_class: Record<string, { total: number; flagged: number; rate: number }>;
    passed: boolean;
  };
  failure_mode_breakdown: {
    total_components: number;
    total_deductions: number;
    deductions_per_100_components: number;
    share_that_are_score_4: number;
    by_category_per_100: Record<string, number>;
    by_failure_type_per_100: Record<string, number>;
    raw_counts: Record<string, number>;
  };
  cost_completion_frontier: {
    total_samples: number;
    points: ParetoFrontierPoint[];
    pareto_frontier: ParetoFrontierPoint[];
    category_leaders: Record<string, ParetoFrontierPoint | null>;
    effort_anomalies: Array<{
      harness: string;
      model: string;
      lower_effort: string;
      higher_effort: string;
      lower_pass_rate: number;
      higher_pass_rate: number;
      cost_increase_pct: number;
    }>;
  };
  loop5_rule_proposals: Array<{
    title: string;
    target_file: string;
    source_category: string;
    occurrences: number;
    rationale: string;
    rule_content: string;
    status: string;
  }>;
}

export interface OpenOutcomeTaskSpecRecord {
  task_id: string;
  title: string;
  user_request: string;
  task_category: "lookup" | "compare" | "plan" | "analysis" | "build";
  domain: string;
  required_fields: string[];
  pass_threshold: number;
  component_floor: number;
  components: Array<{
    component_id: string;
    title: string;
    weight: number;
    anchor_1: string;
    anchor_3: string;
    anchor_5: string;
    is_trap: boolean;
  }>;
}

export interface OpenOutcomeRunResponse {
  evaluation: {
    eval_id: string;
    task_id: string;
    task_category: string;
    format_valid: boolean;
    overall_score: number;
    overall_pct: number;
    min_component_score: number;
    passed: boolean;
    deduction_count: number;
    component_scores: Array<{
      component_id: string;
      title: string;
      weight: number;
      score: number;
      is_trap: boolean;
      rationale: string;
    }>;
  };
  failure_audits: Array<{
    deduction_id: string;
    component_id: string;
    score: number;
    category: string;
    failure_type: string;
    missing_point: string;
    trace_verdict: string | null;
  }>;
  loop5_proposals: Array<{
    title: string;
    source_category: string;
    occurrences: number;
    rationale: string;
  }>;
}

export interface PRGovernanceOutcomeKPIs {
  noise_reduction_pct: number;
  active_runtime_shields: number;
  median_time_to_contain_minutes: number | null;
  pov_validated_rate_tier23_pct: number;
  mean_revert_rate_per_1k_prs: number;
  mean_flaky_test_rate: number;
  tricorder_effective_fp_rate: number;
  blind_audit_accuracy_pct: number;
  total_prs_evaluated: number;
  awaiting_human_review: number;
}

export interface PRGovernanceFindingRecord {
  record_id?: string;
  finding_id: string;
  scanner: string;
  repo: string;
  team: string;
  campaign_id: string;
  campaign_owner: string;
  severity: string;
  cwe_id?: string;
  cve_id?: string;
  epss_score: number;
  in_cisa_kev: boolean;
  internet_exposed: boolean;
  reachability_state: "reachable" | "unreachable" | "unanalyzed";
  disposition: string;
  opens_pr_candidate: boolean;
  requires_runtime_shield: boolean;
  sla_hours?: number | null;
  reasons: string[];
  re_evaluate_triggers?: string[];
}

export interface RuntimeShieldRecord {
  record_id?: string;
  shield_id: string;
  finding_id: string;
  repo: string;
  service_name: string;
  technology: string;
  stage: "draft" | "log_and_pass" | "enforce" | "retired_after_patch";
  rule_spec: Record<string, unknown>;
  detected_at: string;
  contained_at: string | null;
  time_to_contain_minutes: number | null;
  signature_hmac: string;
  key_fingerprint: string;
  retired_by_commit_sha?: string;
}

export interface RenderedShieldManifestRecord {
  shield_id: string;
  format: "tetragon" | "falco" | "envoy" | "wafv2";
  content_type: string;
  filename: string;
  stage: string;
  enforce_active: boolean;
  content: string;
  sha256: string;
}

export interface PRGovernanceDecisionRecord {
  decision_id: string;
  repo: string;
  pr_number: number;
  commit_sha: string;
  title: string;
  finding_id?: string;
  requester_id: string;
  implementer_agent_id: string;
  deployer_workload_id: string;
  trust_mode: number;
  trust_mode_label: string;
  approval_action: string;
  approval_status: string;
  classification: {
    deterministic_floor_tier: number;
    deterministic_floor_label: string;
    ai_escalation_delta: number;
    final_tier: number;
    final_tier_label: string;
    incident_probability: number;
    requires_four_eyes: boolean;
    deterministic_reasons: string[];
    probabilistic_escalations: string[];
    top_risk_drivers: string[];
  };
  pov: {
    passed: boolean;
    gates_passed: Record<string, boolean>;
    blocking_reasons?: string[];
  };
  readiness: {
    ready: boolean;
    passed_checks: string[];
    missing_checks: string[];
    blocking_reasons: string[];
  };
  non_shadow: {
    passed: boolean;
    blocking_layers: string[];
  };
  approvers: Array<{
    approver_id: string;
    role: string;
    commit_sha: string;
    is_human: boolean;
    approved_at?: string;
    comment?: string;
  }>;
  sod: {
    compliant: boolean;
    four_eyes_satisfied: boolean;
    violations: string[];
  };
  attestation_id: string | null;
}

export interface RepoTrustRecord {
  repo: string;
  trust_mode: number;
  trust_mode_label: string;
  metrics: {
    days_in_current_mode: number;
    counterfactual_decisions_observed: number;
    human_agreement_rate: number;
    weighted_kappa: number;
    tricorder_effective_fp_rate: number;
    flaky_test_rate: number;
    revert_rate_per_1k: number;
    silent_failure_audit_rate: number;
    sev1_sev2_escaped_incidents: number;
    aca_canary_validated: boolean;
  };
  last_transition: string;
}

export interface RolloutWaveRecord {
  wave_id: string;
  campaign_id: string;
  wave_index: number;
  repos: string[];
  bake_window_hours: number;
  status: string;
  fleet_halted: boolean;
  aca_report: {
    verdict: "promote" | "hold" | "rollback";
    latency_p_value: number;
    latency_cohens_d: number;
    error_p_value: number;
    error_cohens_d: number;
    violated_metrics: string[];
    summary: string;
  } | null;
}

export interface PRAttestationRecord {
  attestation_id: string;
  tenant_id: string;
  repo: string;
  pr_number: number;
  commit_sha: string;
  created_at: string;
  retain_until: string;
  retention_years: number;
  regulatory_frameworks: string[];
  bundle_sha256: string;
  signature_hmac: string;
  key_fingerprint: string;
  cryptographic_verified?: boolean;
  verification_errors?: string[];
  in_toto_statement: Record<string, unknown>;
}

export interface PRGovernanceOverviewResponse {
  tenant_id: string;
  kpis: PRGovernanceOutcomeKPIs;
  findings: PRGovernanceFindingRecord[];
  runtime_shields: RuntimeShieldRecord[];
  decisions: PRGovernanceDecisionRecord[];
  trust_ladder: RepoTrustRecord[];
  attestations: PRAttestationRecord[];
  waves: RolloutWaveRecord[];
}
