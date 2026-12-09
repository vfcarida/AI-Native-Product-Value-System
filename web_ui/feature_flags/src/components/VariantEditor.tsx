import React, { useEffect, useState } from 'react';
import type { FlagVariant } from '../types';

interface DraftVariant {
  key: string;
  name: string;
  weight: number;
}

interface VariantEditorProps {
  variants: FlagVariant[];
  saving?: boolean;
  onSave: (variants: DraftVariant[]) => Promise<void> | void;
}

export const VariantEditor: React.FC<VariantEditorProps> = ({
  variants,
  saving = false,
  onSave,
}) => {
  const [drafts, setDrafts] = useState<DraftVariant[]>([]);

  useEffect(() => {
    setDrafts(
      variants.map((item) => ({
        key: item.key || item.variant_key || '',
        name: item.name || item.variant_name || item.key || '',
        weight: item.weight,
      })),
    );
  }, [variants]);

  const totalWeight = drafts.reduce((sum, item) => sum + (Number.isFinite(item.weight) ? item.weight : 0), 0);
  const valid = drafts.length === 0 || (drafts.every((d) => d.key.trim().length > 0) && totalWeight === 100);

  const addVariant = (): void => {
    const remaining = Math.max(0, 100 - totalWeight);
    const index = drafts.length + 1;
    setDrafts((prev) => [
      ...prev,
      { key: index === 1 ? 'control' : `treatment_${index - 1}`, name: `Variant ${index}`, weight: remaining },
    ]);
  };

  const updateRow = (idx: number, patch: Partial<DraftVariant>): void => {
    setDrafts((prev) => prev.map((row, i) => (i === idx ? { ...row, ...patch } : row)));
  };

  const removeRow = (idx: number): void => {
    setDrafts((prev) => prev.filter((_, i) => i !== idx));
  };

  return (
    <div className="ff-stack">
      <div className="ff-row-between">
        <span className={`ff-badge ${valid ? 'ff-badge--ok' : 'ff-badge--warn'}`}>
          Total weight: {totalWeight}% {drafts.length > 0 ? '(must equal 100%)' : '(boolean flag)'}
        </span>
        <button type="button" className="ff-btn ff-btn--secondary" onClick={addVariant}>
          + Add variant
        </button>
      </div>

      {drafts.length === 0 ? (
        <p className="ff-muted">No multivariate A/B variants defined. Enabled users receive &quot;default&quot;.</p>
      ) : (
        <div className="ff-stack-sm">
          {drafts.map((row, idx) => (
            <div key={idx} className="ff-rule-row">
              <input
                type="text"
                className="ff-input"
                placeholder="variant key (e.g. treatment_a)"
                value={row.key}
                onChange={(event) => updateRow(idx, { key: event.target.value })}
              />
              <input
                type="text"
                className="ff-input"
                placeholder="display name"
                value={row.name}
                onChange={(event) => updateRow(idx, { name: event.target.value })}
              />
              <input
                type="number"
                min={0}
                max={100}
                className="ff-input"
                aria-label={`Weight for variant ${row.key || idx + 1}`}
                value={row.weight}
                onChange={(event) =>
                  updateRow(idx, { weight: Math.max(0, Math.min(100, Number(event.target.value) || 0)) })
                }
              />
              <button
                type="button"
                className="ff-btn ff-btn--danger-ghost"
                onClick={() => removeRow(idx)}
              >
                Remove
              </button>
            </div>
          ))}
        </div>
      )}

      <div className="ff-row-end">
        <button
          type="button"
          className="ff-btn ff-btn--primary"
          disabled={!valid || saving}
          onClick={() => {
            void onSave(drafts.map((d) => ({ ...d, key: d.key.trim(), name: d.name.trim() || d.key.trim() })));
          }}
        >
          {saving ? 'Saving...' : 'Save variants'}
        </button>
      </div>
    </div>
  );
};
