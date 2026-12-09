import React, { useEffect, useState } from 'react';

const PRESET_STAGES = [0, 5, 10, 25, 50, 100] as const;

interface RolloutSliderProps {
  percentage: number;
  saving?: boolean;
  onChange: (percentage: number, reason: string) => Promise<void> | void;
}

export const RolloutSlider: React.FC<RolloutSliderProps> = ({
  percentage,
  saving = false,
  onChange,
}) => {
  const [draft, setDraft] = useState<number>(percentage);
  const [reason, setReason] = useState<string>('');

  useEffect(() => {
    setDraft(percentage);
  }, [percentage]);

  const dirty = draft !== percentage;

  const handleSave = async (): Promise<void> => {
    await onChange(draft, reason.trim() || `Adjusted rollout to ${draft}%`);
    setReason('');
  };

  return (
    <div className="ff-stack">
      <div className="ff-row-between">
        <label htmlFor="rollout-range" className="ff-label">
          Traffic allocation (consistent SHA-256 hash)
        </label>
        <strong className="ff-metric-inline">{draft}%</strong>
      </div>

      <input
        id="rollout-range"
        type="range"
        min={0}
        max={100}
        step={1}
        value={draft}
        disabled={saving}
        onChange={(event) => setDraft(Number(event.target.value))}
        className="ff-range"
      />

      <div className="ff-chip-group" role="group" aria-label="Rollout presets">
        {PRESET_STAGES.map((stage) => (
          <button
            key={stage}
            type="button"
            disabled={saving}
            className={`ff-chip ${draft === stage ? 'ff-chip--active' : ''}`}
            onClick={() => setDraft(stage)}
          >
            {stage}%
          </button>
        ))}
      </div>

      <div className="ff-row">
        <input
          type="text"
          value={reason}
          disabled={saving}
          onChange={(event) => setReason(event.target.value)}
          placeholder="Audit reason (optional, e.g., Canary passed SLO gate)"
          className="ff-input"
        />
        <button
          type="button"
          className="ff-btn ff-btn--primary"
          disabled={!dirty || saving}
          onClick={() => {
            void handleSave();
          }}
        >
          {saving ? 'Saving...' : 'Apply rollout'}
        </button>
      </div>
    </div>
  );
};
