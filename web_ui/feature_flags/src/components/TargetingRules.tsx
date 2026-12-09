import React, { useEffect, useState } from 'react';
import { flagsApi } from '../services/flagsApi';
import type { CohortCondition, CohortOperator, NormalizedTargeting, TargetingRuleRecord } from '../types';

const OPERATORS: CohortOperator[] = [
  'equals',
  'not_equals',
  'in',
  'not_in',
  'contains',
  'not_contains',
  'starts_with',
  'ends_with',
  'gt',
  'gte',
  'lt',
  'lte',
  'exists',
  'regex',
];

interface DraftCondition {
  attribute: string;
  operator: CohortOperator;
  rawValue: string;
}

interface TargetingRulesProps {
  flagKey: string;
  targeting: NormalizedTargeting;
  onUpdate: () => Promise<void> | void;
}

function parseIds(raw: string): string[] {
  return raw
    .split(/[\s,]+/)
    .map((entry) => entry.trim())
    .filter(Boolean);
}

function serializeValue(value: CohortCondition['value']): string {
  return Array.isArray(value) ? value.join(', ') : String(value ?? '');
}

function parseConditionValue(operator: CohortOperator, rawValue: string): CohortCondition['value'] {
  if (operator === 'in' || operator === 'not_in') {
    return rawValue
      .split(',')
      .map((item) => item.trim())
      .filter(Boolean);
  }
  if (operator === 'exists') {
    return rawValue.trim().toLowerCase() !== 'false';
  }
  if (operator === 'gt' || operator === 'gte' || operator === 'lt' || operator === 'lte') {
    const num = Number(rawValue);
    return Number.isNaN(num) ? rawValue : num;
  }
  return rawValue.trim();
}

export const TargetingRules: React.FC<TargetingRulesProps> = ({ flagKey, targeting, onUpdate }) => {
  const [whitelistText, setWhitelistText] = useState('');
  const [blacklistText, setBlacklistText] = useState('');
  const [logic, setLogic] = useState<'and' | 'or'>('and');
  const [conditions, setConditions] = useState<DraftCondition[]>([]);
  const [reason, setReason] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setWhitelistText(targeting.user_whitelist.join(', '));
    setBlacklistText(targeting.user_blacklist.join(', '));
    setLogic(targeting.cohort_logic);
    setConditions(
      targeting.cohort_rules.map((rule) => ({
        attribute: rule.attribute,
        operator: rule.operator,
        rawValue: serializeValue(rule.value),
      })),
    );
  }, [targeting]);

  const addCondition = (): void => {
    setConditions((prev) => [...prev, { attribute: 'region', operator: 'equals', rawValue: 'US' }]);
  };

  const updateCondition = (index: number, patch: Partial<DraftCondition>): void => {
    setConditions((prev) =>
      prev.map((row, idx) => (idx === index ? { ...row, ...patch } : row)),
    );
  };

  const removeCondition = (index: number): void => {
    setConditions((prev) => prev.filter((_, idx) => idx !== index));
  };

  const handleSave = async (): Promise<void> => {
    setSaving(true);
    setError(null);
    const rules: Array<Pick<TargetingRuleRecord, 'rule_type' | 'rule_data' | 'priority'>> = [];
    const whitelist = parseIds(whitelistText);
    const blacklist = parseIds(blacklistText);
    if (whitelist.length > 0) {
      rules.push({ rule_type: 'user_whitelist', rule_data: { user_ids: whitelist }, priority: 100 });
    }
    if (blacklist.length > 0) {
      rules.push({ rule_type: 'user_blacklist', rule_data: { user_ids: blacklist }, priority: 90 });
    }
    const validConditions = conditions
      .filter((c) => c.attribute.trim().length > 0)
      .map((c) => ({
        attribute: c.attribute.trim(),
        operator: c.operator,
        value: parseConditionValue(c.operator, c.rawValue),
      }));
    if (validConditions.length > 0) {
      if (logic === 'or') {
        rules.push({
          rule_type: 'cohort',
          rule_data: { logic: 'or', rules: validConditions },
          priority: 50,
        });
      } else {
        validConditions.forEach((cond, idx) => {
          rules.push({ rule_type: 'cohort', rule_data: cond, priority: 50 - idx });
        });
      }
    }

    try {
      await flagsApi.replaceTargetingRules(
        flagKey,
        rules,
        reason.trim() || 'Updated targeting rules from Admin UI',
      );
      setReason('');
      await onUpdate();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save targeting rules');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="ff-stack">
      <div className="ff-grid-2">
        <div className="ff-field">
          <label htmlFor="ff-whitelist" className="ff-label">
            User whitelist (always enabled)
          </label>
          <textarea
            id="ff-whitelist"
            rows={2}
            className="ff-textarea"
            placeholder="user-123, user-456"
            value={whitelistText}
            onChange={(event) => setWhitelistText(event.target.value)}
          />
        </div>
        <div className="ff-field">
          <label htmlFor="ff-blacklist" className="ff-label">
            User blacklist (always disabled)
          </label>
          <textarea
            id="ff-blacklist"
            rows={2}
            className="ff-textarea"
            placeholder="blocked-user-1"
            value={blacklistText}
            onChange={(event) => setBlacklistText(event.target.value)}
          />
        </div>
      </div>

      <div className="ff-row-between">
        <div className="ff-row">
          <span className="ff-label">Cohort matching logic:</span>
          <select
            aria-label="Cohort logic"
            className="ff-select ff-select--compact"
            value={logic}
            onChange={(event) => setLogic(event.target.value === 'or' ? 'or' : 'and')}
          >
            <option value="and">Match ALL rules (AND)</option>
            <option value="or">Match ANY rule (OR)</option>
          </select>
        </div>
        <button type="button" className="ff-btn ff-btn--secondary" onClick={addCondition}>
          + Add cohort rule
        </button>
      </div>

      {conditions.length === 0 ? (
        <p className="ff-muted">No cohort attribute rules configured. Rollout percentage applies.</p>
      ) : (
        <div className="ff-stack-sm">
          {conditions.map((cond, idx) => (
            <div key={`${idx}-${cond.attribute}`} className="ff-rule-row">
              <input
                type="text"
                className="ff-input"
                placeholder="attribute (e.g. region)"
                value={cond.attribute}
                onChange={(event) => updateCondition(idx, { attribute: event.target.value })}
              />
              <select
                aria-label={`Operator for rule ${idx + 1}`}
                className="ff-select"
                value={cond.operator}
                onChange={(event) =>
                  updateCondition(idx, { operator: event.target.value as CohortOperator })
                }
              >
                {OPERATORS.map((op) => (
                  <option key={op} value={op}>
                    {op}
                  </option>
                ))}
              </select>
              <input
                type="text"
                className="ff-input"
                placeholder="value (comma-separated for in/not_in)"
                value={cond.rawValue}
                onChange={(event) => updateCondition(idx, { rawValue: event.target.value })}
              />
              <button
                type="button"
                className="ff-btn ff-btn--danger-ghost"
                onClick={() => removeCondition(idx)}
              >
                Remove
              </button>
            </div>
          ))}
        </div>
      )}

      {error && <p className="ff-error">{error}</p>}

      <div className="ff-row">
        <input
          type="text"
          className="ff-input"
          placeholder="Change reason for audit log"
          value={reason}
          onChange={(event) => setReason(event.target.value)}
        />
        <button
          type="button"
          className="ff-btn ff-btn--primary"
          disabled={saving}
          onClick={() => {
            void handleSave();
          }}
        >
          {saving ? 'Saving...' : 'Save targeting rules'}
        </button>
      </div>
    </div>
  );
};
