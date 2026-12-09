export type CohortOperator =
  | 'equals'
  | 'not_equals'
  | 'in'
  | 'not_in'
  | 'contains'
  | 'not_contains'
  | 'starts_with'
  | 'ends_with'
  | 'gt'
  | 'gte'
  | 'lt'
  | 'lte'
  | 'exists'
  | 'regex';

export interface CohortCondition {
  attribute: string;
  operator: CohortOperator;
  value: string | number | boolean | string[];
}

export type TargetingRuleType = 'user_whitelist' | 'user_blacklist' | 'cohort' | 'custom';

export interface TargetingRuleRecord {
  id?: number;
  flag_id?: number;
  rule_type: TargetingRuleType;
  rule_data: Record<string, unknown>;
  priority: number;
  created_at?: string;
}

export interface NormalizedTargeting {
  user_whitelist: string[];
  user_blacklist: string[];
  cohort_rules: CohortCondition[];
  cohort_logic: 'and' | 'or';
  custom_rules: Record<string, unknown>[];
}

export interface RolloutConfig {
  id: number;
  flag_id: number;
  percentage: number;
  start_date: string | null;
  end_date: string | null;
  status: 'active' | 'paused' | 'completed';
  created_at: string;
}

export interface FlagVariant {
  id?: number;
  key: string;
  variant_key?: string;
  name?: string;
  variant_name?: string;
  weight: number;
  metadata: Record<string, unknown>;
}

export interface VariantCount {
  variant: string | null;
  count: number;
}

export interface VariantOutcomeSummary {
  total: number;
  success_rate: number;
  avg_latency_ms: number;
  p95_latency_ms: number;
  avg_satisfaction: number | null;
}

export interface FlagAnalytics {
  flag_key: string;
  total_evaluations: number;
  enabled_count: number;
  enabled_rate: number;
  variant_distribution: VariantCount[];
  variant_outcomes?: Record<string, VariantOutcomeSummary>;
}

export interface FlagRecord {
  id: number;
  key: string;
  name: string;
  description: string | null;
  enabled: boolean;
  default_value: boolean;
  tags: string[];
  created_by: string;
  created_at: string;
  updated_at: string;
  deleted_at: string | null;
  rollout_percentage: number;
  rollout: RolloutConfig | null;
  targeting_rules: TargetingRuleRecord[];
  targeting: NormalizedTargeting;
  variants: FlagVariant[];
  analytics?: FlagAnalytics;
}

export interface FlagCreatePayload {
  key: string;
  name: string;
  description?: string;
  enabled: boolean;
  default_value: boolean;
  tags: string[];
  rollout_percentage: number;
  targeting?: Partial<NormalizedTargeting>;
  variants?: Array<{ key: string; name?: string; weight: number; metadata?: Record<string, unknown> }>;
  reason?: string;
}

export interface FlagUpdatePayload {
  name?: string;
  description?: string;
  enabled?: boolean;
  default_value?: boolean;
  tags?: string[];
  rollout_percentage?: number;
  targeting?: Partial<NormalizedTargeting>;
  variants?: Array<{ key: string; name?: string; weight: number; metadata?: Record<string, unknown> }>;
  reason?: string;
}

export interface EvaluationResult {
  flag_key: string;
  enabled: boolean;
  variant: string | null;
  reason: string;
  metadata: Record<string, unknown>;
  timestamp: string;
}

export interface AuditLogEntry {
  id: number;
  flag_id: number;
  action: string;
  changed_by: string;
  changes: Record<string, unknown>;
  reason: string | null;
  timestamp: string;
}

export interface FlagWsMessage {
  type: 'flag_created' | 'flag_updated' | 'flag_deleted' | 'ping' | 'pong';
  flag_key?: string;
  timestamp?: string;
}
