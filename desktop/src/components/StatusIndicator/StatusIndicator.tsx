import type { ConnectionIndicatorState } from '@/hooks/useBackendStatus';

import './StatusIndicator.css';

interface StatusIndicatorProps {
  state: ConnectionIndicatorState;
  label?: string;
}

const DEFAULT_LABELS: Record<ConnectionIndicatorState, string> = {
  connected: 'Backend Connected',
  connecting: 'Connecting...',
  disconnected: 'Backend Offline',
  error: 'Backend Degraded',
};

export function StatusIndicator({ state, label }: StatusIndicatorProps) {
  return (
    <span className={`status-indicator status-indicator--${state}`} role="status">
      <span className="status-indicator__dot" aria-hidden="true" />
      <span className="status-indicator__label">{label ?? DEFAULT_LABELS[state]}</span>
    </span>
  );
}
