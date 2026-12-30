import type { ConnectionIndicatorState } from '@/hooks/useBackendStatus';
import { StatusIndicator } from '@/components/StatusIndicator/StatusIndicator';

import './Header.css';

interface HeaderProps {
  title: string;
  subtitle: string;
  sectionLabel: string;
  connectionState: ConnectionIndicatorState;
  isElectronRuntime: boolean;
  isRefreshing: boolean;
  unreadNotifications: number;
  notificationsOpen: boolean;
  onToggleNotifications: () => void;
  onOpenCommandPalette: () => void;
  onToggleSidebar: () => void;
  onRefresh: () => void;
}

export function Header({
  title,
  subtitle,
  sectionLabel,
  connectionState,
  isElectronRuntime,
  isRefreshing,
  unreadNotifications,
  notificationsOpen,
  onToggleNotifications,
  onOpenCommandPalette,
  onToggleSidebar,
  onRefresh,
}: HeaderProps) {
  return (
    <header className="header">
      <div className="header__left">
        <button
          type="button"
          className="header__icon-btn"
          aria-label="Toggle navigation sidebar"
          title="Toggle navigation sidebar"
          onClick={onToggleSidebar}
        >
          ≡
        </button>
        <div className="header__titles">
          <div className="header__breadcrumb mono" aria-label="Workspace breadcrumb">
            <span>Control Center</span>
            <span aria-hidden="true">/</span>
            <span>{sectionLabel}</span>
            <span aria-hidden="true">/</span>
            <span className="header__breadcrumb-current">{title}</span>
          </div>
          <h1 className="header__title">{title}</h1>
          <p className="header__subtitle">{subtitle}</p>
        </div>
      </div>

      <div className="header__actions">
        <button
          type="button"
          className="header__search-btn"
          aria-label="Open Global Search and Command Palette"
          onClick={onOpenCommandPalette}
        >
          <span>Search &amp; Commands</span>
          <kbd className="header__kbd mono">Ctrl+K</kbd>
        </button>

        <button
          type="button"
          className={`header__notif-btn ${notificationsOpen ? 'header__notif-btn--active' : ''}`}
          aria-label={`Notifications (${unreadNotifications} unread)`}
          aria-expanded={notificationsOpen}
          onClick={onToggleNotifications}
        >
          <span>Alerts</span>
          {unreadNotifications > 0 && (
            <span className="header__notif-count mono">{unreadNotifications}</span>
          )}
        </button>

        <span className="header__runtime-pill">
          {isElectronRuntime ? 'Electron Desktop' : 'Web Runtime'}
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
