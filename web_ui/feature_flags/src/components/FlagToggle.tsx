import React from 'react';

interface FlagToggleProps {
  flagKey: string;
  enabled: boolean;
  disabled?: boolean;
  onToggle: (nextEnabled: boolean) => void;
}

export const FlagToggle: React.FC<FlagToggleProps> = ({
  flagKey,
  enabled,
  disabled = false,
  onToggle,
}) => (
  <button
    type="button"
    role="switch"
    aria-checked={enabled}
    aria-label={`Toggle feature flag ${flagKey}`}
    disabled={disabled}
    className={`ff-toggle ${enabled ? 'ff-toggle--on' : 'ff-toggle--off'}`}
    onClick={() => onToggle(!enabled)}
  >
    <span className="ff-toggle__thumb" />
    <span className="ff-toggle__label">{enabled ? 'ON' : 'OFF'}</span>
  </button>
);
