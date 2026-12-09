import React, { useCallback, useEffect, useState } from 'react';
import { FlagToggle } from '../components/FlagToggle';
import { flagsApi } from '../services/flagsApi';
import type { FlagRecord, FlagWsMessage } from '../types';

interface FlagListProps {
  lastMessage: FlagWsMessage | null;
  authVersion: number;
  onNavigate: (path: string) => void;
}

export const FlagList: React.FC<FlagListProps> = ({ lastMessage, authVersion, onNavigate }) => {
  const [flags, setFlags] = useState<FlagRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<'all' | 'enabled' | 'disabled'>('all');
  const [busyKey, setBusyKey] = useState<string | null>(null);

  const loadFlags = useCallback(async () => {
    try {
      setError(null);
      const data = await flagsApi.listFlags();
      setFlags(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load feature flags');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadFlags();
  }, [loadFlags, authVersion]);

  useEffect(() => {
    if (
      lastMessage?.type === 'flag_created' ||
      lastMessage?.type === 'flag_updated' ||
      lastMessage?.type === 'flag_deleted'
    ) {
      void loadFlags();
    }
  }, [lastMessage, loadFlags]);

  const handleToggle = async (flagKey: string, nextEnabled: boolean): Promise<void> => {
    setBusyKey(flagKey);
    try {
      await flagsApi.toggleFlag(
        flagKey,
        nextEnabled,
        nextEnabled ? 'Enabled via Admin UI' : 'Kill switch toggled OFF via Admin UI',
      );
      await loadFlags();
    } catch (err) {
      setError(err instanceof Error ? err.message : `Failed to toggle ${flagKey}`);
    } finally {
      setBusyKey(null);
    }
  };

  const handleDelete = async (flagKey: string): Promise<void> => {
    if (!window.confirm(`Soft-delete feature flag "${flagKey}" and disable it immediately?`)) {
      return;
    }
    setBusyKey(flagKey);
    try {
      await flagsApi.deleteFlag(flagKey, 'Soft-deleted via Admin UI');
      await loadFlags();
    } catch (err) {
      setError(err instanceof Error ? err.message : `Failed to delete ${flagKey}`);
    } finally {
      setBusyKey(null);
    }
  };

  const needle = searchQuery.trim().toLowerCase();
  const filtered = flags.filter((flag) => {
    if (statusFilter === 'enabled' && !flag.enabled) return false;
    if (statusFilter === 'disabled' && flag.enabled) return false;
    if (!needle) return true;
    return (
      flag.name.toLowerCase().includes(needle) ||
      flag.key.toLowerCase().includes(needle) ||
      (flag.description ?? '').toLowerCase().includes(needle) ||
      flag.tags.some((tag) => tag.toLowerCase().includes(needle))
    );
  });

  const enabledCount = flags.filter((f) => f.enabled).length;
  const rollingCount = flags.filter(
    (f) => f.enabled && f.rollout_percentage > 0 && f.rollout_percentage < 100,
  ).length;

  return (
    <div className="ff-stack">
      <div className="ff-row-between">
        <div>
          <h1 style={{ margin: 0 }}>Feature Flags</h1>
          <p className="ff-muted">
            Manage gradual rollouts, user targeting rules, A/B variants, and instant kill switches.
          </p>
        </div>
        <div className="ff-row">
          <button
            type="button"
            className="ff-btn ff-btn--secondary"
            onClick={() => {
              void loadFlags();
            }}
          >
            Refresh
          </button>
          <button
            type="button"
            className="ff-btn ff-btn--primary"
            onClick={() => onNavigate('/flags/new')}
          >
            + Create flag
          </button>
        </div>
      </div>

      <div className="ff-grid-3">
        <div className="ff-card">
          <div className="ff-label">Total flags</div>
          <div className="ff-stat-value">{flags.length}</div>
        </div>
        <div className="ff-card">
          <div className="ff-label">Enabled</div>
          <div className="ff-stat-value">{enabledCount}</div>
        </div>
        <div className="ff-card">
          <div className="ff-label">Active gradual rollouts</div>
          <div className="ff-stat-value">{rollingCount}</div>
        </div>
      </div>

      <div className="ff-row">
        <input
          type="search"
          aria-label="Search feature flags"
          className="ff-input"
          placeholder="Search by name, key, description, or tag..."
          value={searchQuery}
          onChange={(event) => setSearchQuery(event.target.value)}
        />
        <select
          aria-label="Filter by status"
          className="ff-select ff-select--compact"
          value={statusFilter}
          onChange={(event) => {
            const val = event.target.value;
            setStatusFilter(val === 'enabled' || val === 'disabled' ? val : 'all');
          }}
        >
          <option value="all">All statuses</option>
          <option value="enabled">Enabled only</option>
          <option value="disabled">Disabled only</option>
        </select>
      </div>

      {error && <p className="ff-error">{error}</p>}

      <div className="ff-card ff-table-wrap">
        {loading ? (
          <p className="ff-muted">Loading feature flags...</p>
        ) : filtered.length === 0 ? (
          <p className="ff-muted">No feature flags match the current filters.</p>
        ) : (
          <table className="ff-table">
            <thead>
              <tr>
                <th>Name</th>
                <th>Key</th>
                <th>Kill switch</th>
                <th>Rollout</th>
                <th>Variants</th>
                <th>Updated</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((flag) => (
                <tr key={flag.id}>
                  <td>
                    <button
                      type="button"
                      className="ff-link"
                      onClick={() => onNavigate(`/flags/${encodeURIComponent(flag.key)}`)}
                    >
                      {flag.name}
                    </button>
                  </td>
                  <td>
                    <code className="ff-code">{flag.key}</code>
                  </td>
                  <td>
                    <FlagToggle
                      flagKey={flag.key}
                      enabled={flag.enabled}
                      disabled={busyKey === flag.key}
                      onToggle={(next) => {
                        void handleToggle(flag.key, next);
                      }}
                    />
                  </td>
                  <td>
                    <div className="ff-row">
                      <div className="ff-bar" aria-hidden="true">
                        <div
                          className="ff-bar__fill"
                          style={{ width: `${Math.min(100, Math.max(0, flag.rollout_percentage))}%` }}
                        />
                      </div>
                      <span>{flag.rollout_percentage}%</span>
                    </div>
                  </td>
                  <td>{flag.variants.length > 0 ? flag.variants.length : 'Boolean'}</td>
                  <td>{new Date(flag.updated_at).toLocaleDateString()}</td>
                  <td>
                    <div className="ff-row">
                      <button
                        type="button"
                        className="ff-btn ff-btn--secondary"
                        onClick={() => onNavigate(`/flags/${encodeURIComponent(flag.key)}`)}
                      >
                        Edit
                      </button>
                      <button
                        type="button"
                        className="ff-btn ff-btn--danger-ghost"
                        disabled={busyKey === flag.key}
                        onClick={() => {
                          void handleDelete(flag.key);
                        }}
                      >
                        Delete
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
};
