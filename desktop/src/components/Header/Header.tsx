import type { ConnectionIndicatorState } from '@/hooks/useBackendStatus';
import { StatusIndicator } from '@/components/StatusIndicator/StatusIndicator';

import './Header.css';

interface HeaderProps {
  title: string;
  subtitle: string;
  connectionState: ConnectionIndicatorState;
  isElectronRuntime: boolean;
  isRefreshing: boolean;
  onRefresh: () => void;
}

export function Header({
  title,
  subtitle,
  connectionState,
  isElectronRuntime,
  isRefreshing,
  onRefresh,
}: HeaderProps) {
  return (
    <header className="header">
      <div className="header__titles">
        <h1 className="header__title">{title}</h1>
        <p className="header__subtitle">{subtitle}</p>
      </div>

      <div className="header__actions">
        <span className="header__runtime-pill">
          {isElectronRuntime ? 'Electron Desktop' : 'Browser Preview'}
        </span>
        <StatusIndicator state={connectionState} />
        <button
          type="button"
          className="header__refresh-btn"
          onClick={onRefresh}
          disabled={isRefreshing}
        >
          {isRefreshing ? 'Checking...' : 'Refresh'}
        </button>
      </div>
    </header>
  );
}
