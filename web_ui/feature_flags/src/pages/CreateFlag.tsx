import React, { useState } from 'react';
import { flagsApi } from '../services/flagsApi';

const KEY_PATTERN = /^[a-z][a-z0-9_-]{1,63}$/;

interface CreateFlagProps {
  onNavigate: (path: string) => void;
}

export const CreateFlag: React.FC<CreateFlagProps> = ({ onNavigate }) => {
  const [name, setName] = useState('');
  const [key, setKey] = useState('');
  const [keyTouched, setKeyTouched] = useState(false);
  const [description, setDescription] = useState('');
  const [tagsRaw, setTagsRaw] = useState('');
  const [enabled, setEnabled] = useState(false);
  const [defaultValue, setDefaultValue] = useState(false);
  const [rolloutPct, setRolloutPct] = useState(0);
  const [whitelistRaw, setWhitelistRaw] = useState('');
  const [includeAbVariants, setIncludeAbVariants] = useState(false);
  const [reason, setReason] = useState('Initial flag creation');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleNameChange = (value: string): void => {
    setName(value);
    if (!keyTouched) {
      const slug = value
        .toLowerCase()
        .replace(/[^a-z0-9_-]+/g, '_')
        .replace(/^[^a-z]+/, '')
        .slice(0, 64);
      setKey(slug);
    }
  };

  const handleSubmit = async (event: React.FormEvent): Promise<void> => {
    event.preventDefault();
    if (!KEY_PATTERN.test(key)) {
      setError('Key must start with a lowercase letter and match ^[a-z][a-z0-9_-]{1,63}$.');
      return;
    }
    setSubmitting(true);
    setError(null);
    const whitelist = whitelistRaw
      .split(/[\s,]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    const tags = tagsRaw
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);

    try {
      await flagsApi.createFlag({
        key,
        name: name.trim(),
        description: description.trim() || undefined,
        enabled,
        default_value: defaultValue,
        tags,
        rollout_percentage: rolloutPct,
        targeting: whitelist.length > 0 ? { user_whitelist: whitelist } : undefined,
        variants: includeAbVariants
          ? [
              { key: 'control', name: 'Control', weight: 50 },
              { key: 'treatment_a', name: 'Treatment A', weight: 50 },
            ]
          : undefined,
        reason: reason.trim() || undefined,
      });
      onNavigate(`/flags/${encodeURIComponent(key)}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create feature flag');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="ff-stack">
      <div className="ff-row-between">
        <h1 style={{ margin: 0 }}>Create Feature Flag</h1>
        <button type="button" className="ff-btn ff-btn--secondary" onClick={() => onNavigate('/flags')}>
          Cancel
        </button>
      </div>

      <form
        className="ff-card ff-stack"
        onSubmit={(event) => {
          void handleSubmit(event);
        }}
      >
        <div className="ff-grid-2">
          <div className="ff-field">
            <label htmlFor="flag-name" className="ff-label">
              Name
            </label>
            <input
              id="flag-name"
              type="text"
              required
              className="ff-input"
              placeholder="Enable Claude Opus"
              value={name}
              onChange={(event) => handleNameChange(event.target.value)}
            />
          </div>
          <div className="ff-field">
            <label htmlFor="flag-key" className="ff-label">
              Semantic key
            </label>
            <input
              id="flag-key"
              type="text"
              required
              className="ff-input"
              placeholder="enable_claude_opus"
              value={key}
              onChange={(event) => {
                setKeyTouched(true);
                setKey(event.target.value);
              }}
            />
          </div>
        </div>

        <div className="ff-field">
          <label htmlFor="flag-desc" className="ff-label">
            Description
          </label>
          <textarea
            id="flag-desc"
            rows={2}
            className="ff-textarea"
            placeholder="Describe rollout goal, owner, and planned cleanup date (<= 90 days)."
            value={description}
            onChange={(event) => setDescription(event.target.value)}
          />
        </div>

        <div className="ff-grid-2">
          <div className="ff-field">
            <label htmlFor="flag-tags" className="ff-label">
              Tags (comma-separated)
            </label>
            <input
              id="flag-tags"
              type="text"
              className="ff-input"
              placeholder="llm, canary, wave3"
              value={tagsRaw}
              onChange={(event) => setTagsRaw(event.target.value)}
            />
          </div>
          <div className="ff-field">
            <label htmlFor="flag-rollout" className="ff-label">
              Initial rollout percentage: {rolloutPct}%
            </label>
            <input
              id="flag-rollout"
              type="range"
              min={0}
              max={100}
              className="ff-range"
              value={rolloutPct}
              onChange={(event) => setRolloutPct(Number(event.target.value))}
            />
          </div>
        </div>

        <div className="ff-field">
          <label htmlFor="flag-whitelist" className="ff-label">
            Initial canary user whitelist (optional)
          </label>
          <input
            id="flag-whitelist"
            type="text"
            className="ff-input"
            placeholder="staff-eng-1, staff-eng-2"
            value={whitelistRaw}
            onChange={(event) => setWhitelistRaw(event.target.value)}
          />
        </div>

        <div className="ff-row">
          <label className="ff-row">
            <input
              type="checkbox"
              checked={enabled}
              onChange={(event) => setEnabled(event.target.checked)}
            />
            <span>Enable immediately (recommended: leave OFF for fail-safe creation)</span>
          </label>
          <label className="ff-row">
            <input
              type="checkbox"
              checked={defaultValue}
              onChange={(event) => setDefaultValue(event.target.checked)}
            />
            <span>Default value = true</span>
          </label>
          <label className="ff-row">
            <input
              type="checkbox"
              checked={includeAbVariants}
              onChange={(event) => setIncludeAbVariants(event.target.checked)}
            />
            <span>Seed 50/50 A/B variants (control / treatment_a)</span>
          </label>
        </div>

        <div className="ff-field">
          <label htmlFor="flag-reason" className="ff-label">
            Audit reason
          </label>
          <input
            id="flag-reason"
            type="text"
            className="ff-input"
            value={reason}
            onChange={(event) => setReason(event.target.value)}
          />
        </div>

        {error && <p className="ff-error">{error}</p>}

        <div className="ff-row-end">
          <button type="submit" className="ff-btn ff-btn--primary" disabled={submitting}>
            {submitting ? 'Creating...' : 'Create flag'}
          </button>
        </div>
      </form>
    </div>
  );
};
