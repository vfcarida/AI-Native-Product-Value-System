import type {
  AuditLogEntry,
  EvaluationResult,
  FlagAnalytics,
  FlagCreatePayload,
  FlagRecord,
  FlagUpdatePayload,
  TargetingRuleRecord,
} from '../types';

const SESSION_KEY_STORAGE = 'pvs_ff_api_key';
const DEFAULT_API_BASE = (import.meta.env.VITE_FLAG_API_URL ?? 'http://localhost:8000').replace(
  /\/+$/,
  '',
);

export class FlagsApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = 'FlagsApiError';
    this.status = status;
  }
}

export function getApiBaseUrl(): string {
  return DEFAULT_API_BASE;
}

export function getStoredApiKey(): string {
  try {
    return window.sessionStorage.getItem(SESSION_KEY_STORAGE) ?? '';
  } catch {
    return '';
  }
}

export function setStoredApiKey(apiKey: string): void {
  try {
    const trimmed = apiKey.trim();
    if (trimmed) {
      window.sessionStorage.setItem(SESSION_KEY_STORAGE, trimmed);
    } else {
      window.sessionStorage.removeItem(SESSION_KEY_STORAGE);
    }
  } catch {
    // Ignore storage unavailability in sandboxed browsers.
  }
}

export function deriveWebSocketUrl(apiKey?: string): string {
  const configured = import.meta.env.VITE_FLAG_WS_URL;
  const base = configured
    ? configured
    : `${DEFAULT_API_BASE.replace(/^http/i, (scheme) => (scheme === 'https' ? 'wss' : 'ws'))}/ws/flags`;
  const token = (apiKey ?? getStoredApiKey()).trim();
  if (!token) {
    return base;
  }
  const separator = base.includes('?') ? '&' : '?';
  return `${base}${separator}token=${encodeURIComponent(token)}`;
}

async function requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set('Accept', 'application/json');
  if (init.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const token = getStoredApiKey();
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  headers.set('X-Actor', 'admin-web-ui');

  const response = await fetch(`${DEFAULT_API_BASE}${path}`, {
    ...init,
    headers,
  });

  if (!response.ok) {
    let message = `HTTP ${response.status}`;
    try {
      const errBody = (await response.json()) as { detail?: unknown };
      if (typeof errBody.detail === 'string') {
        message = errBody.detail;
      } else if (Array.isArray(errBody.detail)) {
        message = errBody.detail
          .map((item) =>
            typeof item === 'object' && item !== null && 'msg' in item
              ? String((item as { msg: unknown }).msg)
              : JSON.stringify(item),
          )
          .join('; ');
      }
    } catch {
      // Keep status text fallback.
    }
    throw new FlagsApiError(response.status, message);
  }

  return (await response.json()) as T;
}

export const flagsApi = {
  listFlags(filters?: { tag?: string; enabled?: boolean; search?: string }): Promise<FlagRecord[]> {
    const params = new URLSearchParams();
    if (filters?.tag) params.set('tag', filters.tag);
    if (typeof filters?.enabled === 'boolean') params.set('enabled', String(filters.enabled));
    if (filters?.search) params.set('search', filters.search);
    const suffix = params.toString() ? `?${params.toString()}` : '';
    return requestJson<FlagRecord[]>(`/api/flags${suffix}`);
  },

  getFlag(flagKey: string): Promise<FlagRecord> {
    return requestJson<FlagRecord>(`/api/flags/${encodeURIComponent(flagKey)}`);
  },

  createFlag(payload: FlagCreatePayload): Promise<FlagRecord> {
    return requestJson<FlagRecord>('/api/flags', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  updateFlag(flagKey: string, payload: FlagUpdatePayload): Promise<{ status: string; flag: FlagRecord }> {
    return requestJson<{ status: string; flag: FlagRecord }>(
      `/api/flags/${encodeURIComponent(flagKey)}`,
      {
        method: 'PUT',
        body: JSON.stringify(payload),
      },
    );
  },

  deleteFlag(flagKey: string, reason?: string): Promise<{ status: string; key: string }> {
    const suffix = reason ? `?reason=${encodeURIComponent(reason)}` : '';
    return requestJson<{ status: string; key: string }>(
      `/api/flags/${encodeURIComponent(flagKey)}${suffix}`,
      { method: 'DELETE' },
    );
  },

  toggleFlag(
    flagKey: string,
    enabled: boolean,
    reason?: string,
  ): Promise<{ status: string; enabled: boolean; flag: FlagRecord }> {
    return requestJson<{ status: string; enabled: boolean; flag: FlagRecord }>(
      `/api/flags/${encodeURIComponent(flagKey)}/toggle`,
      {
        method: 'POST',
        body: JSON.stringify({ enabled, reason }),
      },
    );
  },

  replaceTargetingRules(
    flagKey: string,
    rules: Array<Pick<TargetingRuleRecord, 'rule_type' | 'rule_data' | 'priority'>>,
    reason?: string,
  ): Promise<{ flag_key: string; targeting_rules: TargetingRuleRecord[] }> {
    return requestJson<{ flag_key: string; targeting_rules: TargetingRuleRecord[] }>(
      `/api/flags/${encodeURIComponent(flagKey)}/targeting-rules`,
      {
        method: 'POST',
        body: JSON.stringify({ rules, reason }),
      },
    );
  },

  evaluateFlag(
    flagKey: string,
    userId: string,
    attributes?: Record<string, unknown>,
  ): Promise<EvaluationResult> {
    const params = new URLSearchParams({ user_id: userId });
    if (attributes && Object.keys(attributes).length > 0) {
      params.set('attributes', JSON.stringify(attributes));
    }
    return requestJson<EvaluationResult>(
      `/api/flags/${encodeURIComponent(flagKey)}/evaluate?${params.toString()}`,
    );
  },

  getAnalytics(flagKey: string): Promise<FlagAnalytics> {
    return requestJson<FlagAnalytics>(`/api/flags/${encodeURIComponent(flagKey)}/analytics`);
  },

  getAuditLog(flagKey: string, limit = 50): Promise<{ flag_key: string; audit_log: AuditLogEntry[] }> {
    return requestJson<{ flag_key: string; audit_log: AuditLogEntry[] }>(
      `/api/flags/${encodeURIComponent(flagKey)}/audit?limit=${limit}`,
    );
  },
};
