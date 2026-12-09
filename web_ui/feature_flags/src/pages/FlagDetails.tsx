import React, { useCallback, useEffect, useState } from 'react';
import { FlagToggle } from '../components/FlagToggle';
import { RolloutSlider } from '../components/RolloutSlider';
import { TargetingRules } from '../components/TargetingRules';
import { VariantEditor } from '../components/VariantEditor';
import { flagsApi } from '../services/flagsApi';
import type {
  AuditLogEntry,
  EvaluationResult,
  FlagAnalytics,
  FlagRecord,
  FlagWsMessage,
} from '../types';

interface FlagDetailsProps {
  flagKey: string;
  lastMessage: FlagWsMessage | null;
  authVersion: number;
  onNavigate: (path: string) => void;
}

export const FlagDetails: React.FC<FlagDetailsProps> = ({
  flagKey,
  lastMessage,
  authVersion,
  onNavigate,
}) => {
  const [flag, setFlag] = useState<FlagRecord | null>(null);
  const [analytics, setAnalytics] = useState<FlagAnalytics | null>(null);
  const [auditLog, setAuditLog] = useState<AuditLogEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [evalUserId, setEvalUserId] = useState('user-123');
  const [evalAttrsJson, setEvalAttrsJson] = useState('{"region": "US", "tier": "premium"}');
  const [evalResult, setEvalResult] = useState<EvaluationResult | null>(null);
  const [evalError, setEvalError] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    try {
      setError(null);
      const [detail, stats, audit] = await Promise.all([
        flagsApi.getFlag(flagKey),
        flagsApi.getAnalytics(flagKey),
        flagsApi.getAuditLog(flagKey, 25),
      ]);
      setFlag(detail);
      setAnalytics(stats);
      setAuditLog(audit.audit_log);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load flag');
    } finally {
      setLoading(false);
    }
  }, [flagKey]);

  useEffect(() => {
    void loadAll();
  }, [loadAll, authVersion]);

  useEffect(() => {
    if (lastMessage?.flag_key === flagKey) {
      if (lastMessage.type === 'flag_deleted') {
        onNavigate('/flags');
      } else if (lastMessage.type === 'flag_updated') {
        void loadAll();
      }
    }
  }, [lastMessage, flagKey, loadAll, onNavigate]);

  const handleToggle = async (nextEnabled: boolean): Promise<void> => {
    setSaving(true);
    try {
      await flagsApi.toggleFlag(
        flagKey,
        nextEnabled,
        nextEnabled ? 'Enabled from details view' : 'Disabled (kill switch) from details view',
      );
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to toggle flag');
    } finally {
      setSaving(false);
    }
  };

  const handleRolloutChange = async (percentage: number, reason: string): Promise<void> => {
    setSaving(true);
    try {
      await flagsApi.updateFlag(flagKey, { rollout_percentage: percentage, reason });
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update rollout percentage');
    } finally {
      setSaving(false);
    }
  };

  const handleSaveVariants = async (
    variants: Array<{ key: string; name: string; weight: number }>,
  ): Promise<void> => {
    setSaving(true);
    try {
      await flagsApi.updateFlag(flagKey, {
        variants: variants.map((v) => ({ ...v, metadata: {} })),
        reason: 'Updated A/B variant distribution',
      });
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save variants');
    } finally {
      setSaving(false);
    }
  };

  const handleEvaluate = async (event: React.FormEvent): Promise<void> => {
    event.preventDefault();
    setEvalError(null);
    let attrs: Record<string, unknown> = {};
    if (evalAttrsJson.trim()) {
      try {
        const parsed = JSON.parse(evalAttrsJson) as unknown;
        if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
          setEvalError('Attributes must be a JSON object.');
          return;
        }
        attrs = parsed as Record<string, unknown>;
      } catch {
        setEvalError('Invalid JSON in attributes field.');
        return;
      }
    }
    try {
      const result = await flagsApi.evaluateFlag(flagKey, evalUserId.trim(), attrs);
      setEvalResult(result);
      const stats = await flagsApi.getAnalytics(flagKey);
      setAnalytics(stats);
    } catch (err) {
      setEvalError(err instanceof Error ? err.message : 'Evaluation failed');
    }
  };

  if (loading) return <p className="ff-muted">Loading flag details...</p>;
  if (!flag) {
    return (
      <div className="ff-stack">
        {error && <p className="ff-error">{error}</p>}
        <button type="button" className="ff-btn ff-btn--secondary" onClick={() => onNavigate('/flags')}>
          Back to flags
        </button>
      </div>
    );
  }

  return (
    <div className="ff-stack">
      <div className="ff-row-between">
        <div>
          <h1 style={{ margin: 0 }}>{flag.name}</h1>
          <code className="ff-code">{flag.key}</code>
        </div>
        <div className="ff-row">
          <FlagToggle
            flagKey={flag.key}
            enabled={flag.enabled}
            disabled={saving}
            onToggle={(next) => {
              void handleToggle(next);
            }}
          />
          <button type="button" className="ff-btn ff-btn--secondary" onClick={() => onNavigate('/flags')}>
            Back to list
          </button>
        </div>
      </div>

      {error && <p className="ff-error">{error}</p>}

      <div className="ff-grid-2">
        <section className="ff-card ff-stack">
          <h2>Overview</h2>
          <p className="ff-muted">{flag.description || 'No description provided.'}</p>
          <div className="ff-row">
            <span className={`ff-badge ${flag.enabled ? 'ff-badge--ok' : 'ff-badge--off'}`}>
              {flag.enabled ? 'Enabled' : 'Disabled'}
            </span>
            <span className="ff-badge ff-badge--off">
              Fallback default: {flag.default_value ? 'true' : 'false'}
            </span>
          </div>
          <div className="ff-muted">
            Created by <strong>{flag.created_by}</strong> on{' '}
            {new Date(flag.created_at).toLocaleString()}
          </div>
          {flag.tags.length > 0 && (
            <div className="ff-chip-group">
              {flag.tags.map((tag) => (
                <span key={tag} className="ff-chip">
                  #{tag}
                </span>
              ))}
            </div>
          )}
        </section>

        <section className="ff-card">
          <h2>Gradual Rollout</h2>
          <RolloutSlider
            percentage={flag.rollout?.percentage ?? flag.rollout_percentage}
            saving={saving}
            onChange={handleRolloutChange}
          />
        </section>
      </div>

      <section className="ff-card">
        <h2>Targeting Rules</h2>
        <TargetingRules flagKey={flag.key} targeting={flag.targeting} onUpdate={loadAll} />
      </section>

      <section className="ff-card">
        <h2>A/B Test Variants</h2>
        <VariantEditor variants={flag.variants} saving={saving} onSave={handleSaveVariants} />
      </section>

      <div className="ff-grid-2">
        <section className="ff-card ff-stack">
          <h2>Evaluate User Context</h2>
          <form
            className="ff-stack-sm"
            onSubmit={(event) => {
              void handleEvaluate(event);
            }}
          >
            <div className="ff-field">
              <label htmlFor="eval-user-id" className="ff-label">
                User ID
              </label>
              <input
                id="eval-user-id"
                type="text"
                required
                className="ff-input"
                value={evalUserId}
                onChange={(event) => setEvalUserId(event.target.value)}
              />
            </div>
            <div className="ff-field">
              <label htmlFor="eval-attrs" className="ff-label">
                Attributes (JSON object)
              </label>
              <textarea
                id="eval-attrs"
                rows={2}
                className="ff-textarea"
                value={evalAttrsJson}
                onChange={(event) => setEvalAttrsJson(event.target.value)}
              />
            </div>
            {evalError && <p className="ff-error">{evalError}</p>}
            <button type="submit" className="ff-btn ff-btn--primary">
              Run evaluation
            </button>
          </form>
          {evalResult && (
            <div className="ff-row">
              <span className={`ff-badge ${evalResult.enabled ? 'ff-badge--ok' : 'ff-badge--off'}`}>
                enabled={String(evalResult.enabled)}
              </span>
              <code className="ff-code">variant={evalResult.variant ?? 'none'}</code>
              <span className="ff-muted">reason: {evalResult.reason}</span>
            </div>
          )}
        </section>

        <section className="ff-card ff-stack">
          <h2>Analytics</h2>
          <div className="ff-grid-2">
            <div>
              <div className="ff-label">Total evaluations</div>
              <div className="ff-stat-value">{analytics?.total_evaluations ?? 0}</div>
            </div>
            <div>
              <div className="ff-label">Enabled rate</div>
              <div className="ff-stat-value">
                {((analytics?.enabled_rate ?? 0) * 100).toFixed(1)}%
              </div>
            </div>
          </div>
          {analytics && analytics.variant_distribution.length > 0 ? (
            <div className="ff-stack-sm">
              {analytics.variant_distribution.map((row) => (
                <div key={row.variant ?? 'none'} className="ff-row-between">
                  <code className="ff-code">{row.variant ?? 'disabled'}</code>
                  <span>{row.count}</span>
                </div>
              ))}
            </div>
          ) : (
            <p className="ff-muted">No recorded evaluations yet.</p>
          )}
        </section>
      </div>

      <section className="ff-card ff-table-wrap">
        <h2>Audit Trail</h2>
        {auditLog.length === 0 ? (
          <p className="ff-muted">No audit records available.</p>
        ) : (
          <table className="ff-table">
            <thead>
              <tr>
                <th>Timestamp</th>
                <th>Action</th>
                <th>Actor</th>
                <th>Reason</th>
              </tr>
            </thead>
            <tbody>
              {auditLog.map((entry) => (
                <tr key={entry.id}>
                  <td>{new Date(entry.timestamp).toLocaleString()}</td>
                  <td>
                    <code className="ff-code">{entry.action}</code>
                  </td>
                  <td>{entry.changed_by}</td>
                  <td>{entry.reason ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
};
