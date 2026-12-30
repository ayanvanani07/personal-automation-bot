import { memo } from 'react';

import { StatusIndicator } from '@/components/StatusIndicator/StatusIndicator';
import { BellIcon, PanelToggleIcon, RefreshIcon, SearchIcon } from '@/components/UI/Icons';
import type { ConnectionIndicatorState } from '@/hooks/useBackendStatus';

import './Header.css';

interface HeaderProps {
  title: string;
  subtitle: string;
  sectionLabel: string;
  connectionState: ConnectionIndicatorState;
  isElectronRuntime: boolean;
  isRefreshing: boolean;
  sidebarCollapsed: boolean;
  unreadNotifications: number;
  notificationsOpen: boolean;
  onToggleNotifications: () => void;
  onOpenCommandPalette: () => void;
  onToggleSidebar: () => void;
  onRefresh: () => void;
}

export const Header = memo(function Header({
  title,
  subtitle,
  sectionLabel,
  connectionState,
  isElectronRuntime,
  isRefreshing,
  sidebarCollapsed,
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
          aria-expanded={!sidebarCollapsed}
          title={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          onClick={onToggleSidebar}
        >
          <PanelToggleIcon />
        </button>
        <div className="header__titles" title={subtitle}>
          <div className="header__breadcrumb mono" aria-label="Workspace breadcrumb">
            <span>{sectionLabel}</span>
            <span aria-hidden="true">/</span>
            <span className="header__breadcrumb-current">{title}</span>
          </div>
          <h1 className="header__title">{title}</h1>
        </div>
      </div>

      <div className="header__actions">
        <button
          type="button"
          className="header__search-btn"
          aria-label="Open Global Search and Command Palette"
          onClick={onOpenCommandPalette}
        >
          <SearchIcon />
          <span>Search</span>
          <kbd className="header__kbd mono">Ctrl+K</kbd>
        </button>

        <button
          type="button"
          className={`header__notif-btn ${notificationsOpen ? 'header__notif-btn--active' : ''}`}
          aria-label={`Notifications (${unreadNotifications} unread)`}
          aria-expanded={notificationsOpen}
          onClick={onToggleNotifications}
        >
          <BellIcon />
          <span>Alerts</span>
          {unreadNotifications > 0 && (
            <span className="header__notif-count mono">{unreadNotifications}</span>
          )}
        </button>

        <span className="header__runtime-pill">
          {isElectronRuntime ? 'Electron' : 'Web'}
        </span>
        <StatusIndicator state={connectionState} />
        <button
          type="button"
          className="header__refresh-btn"
          onClick={onRefresh}
          disabled={isRefreshing}
        >
          <RefreshIcon className={isRefreshing ? 'header__refresh-icon--spinning' : undefined} />
          <span>{isRefreshing ? 'Checking...' : 'Refresh'}</span>
        </button>
      </div>
    </header>
  );
});
