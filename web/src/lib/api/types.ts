export type RunStatus =
  | "pending"
  | "running"
  | "waiting_approval"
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

export interface QuorumStatus {
  approval_id: string;
  required_approvals: number;
  approvals_received: number;
  required_roles: string[];
  satisfied_roles: string[];
  missing_roles: string[];
  is_satisfied: boolean;
  votes?: Array<{
    actor_user_id: string;
    actor_role: string;
    decision: string;
    comment?: string;
    voted_at?: string;
  }>;
}

export interface RepositoryPolicySnapshot {
  repo_id?: string;
  github_full_name?: string;
  tier: RepoTier;
  required_approvals: number;
  required_roles: string[];
  block_self_approval?: boolean;
}

export interface StageState {
  status?: string;
  started_at?: string;
  completed_at?: string;
  updated_at?: string;
  cost_usd?: number;
  summary?: string;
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
  artifacts: Record<string, unknown>;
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

export interface DevXSummaryResponse {
  enabled: boolean;
  aggregate_only: boolean;
  space_scores: Record<string, number>;
  dora_metrics: {
    deployment_frequency?: number;
    lead_time_hours?: number;
    change_failure_rate?: number;
    mttr_hours?: number;
    [key: string]: unknown;
  };
  ai_effectiveness: Record<string, unknown>;
}

export interface RunSSEEvent {
  seq: number;
  event_type: string;
  stage_name: string;
  timestamp: string;
  payload: Record<string, unknown>;
}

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
