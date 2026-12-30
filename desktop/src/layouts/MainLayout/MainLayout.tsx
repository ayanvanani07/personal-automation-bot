import type { ReactNode } from 'react';

import { Header } from '@/components/Header/Header';
import { Sidebar } from '@/components/Sidebar/Sidebar';
import type { ConnectionIndicatorState } from '@/hooks/useBackendStatus';

import './MainLayout.css';

interface MainLayoutProps {
  activeRoute: string;
  pageTitle: string;
  pageSubtitle: string;
  sectionLabel: string;
  connectionState: ConnectionIndicatorState;
  isElectronRuntime: boolean;
  isRefreshing: boolean;
  navBadges?: Record<string, number>;
  unreadNotifications: number;
  notificationsOpen: boolean;
  sidebarCollapsed: boolean;
  offlineMessage: string | null;
  onNavigate: (routeId: string) => void;
  onToggleNotifications: () => void;
  onOpenCommandPalette: () => void;
  onToggleSidebar: () => void;
  onRefresh: () => void;
  children: ReactNode;
}

export function MainLayout({
  activeRoute,
  pageTitle,
  pageSubtitle,
  sectionLabel,
  connectionState,
  isElectronRuntime,
  isRefreshing,
  navBadges,
  unreadNotifications,
  notificationsOpen,
  sidebarCollapsed,
  offlineMessage,
  onNavigate,
  onToggleNotifications,
  onOpenCommandPalette,
  onToggleSidebar,
  onRefresh,
  children,
}: MainLayoutProps) {
  return (
    <div className="main-layout">
      <Sidebar
        activeRoute={activeRoute}
        onNavigate={onNavigate}
        badges={navBadges}
        collapsed={sidebarCollapsed}
      />
      <div className="main-layout__body">
        <Header
          title={pageTitle}
          subtitle={pageSubtitle}
          sectionLabel={sectionLabel}
          connectionState={connectionState}
          isElectronRuntime={isElectronRuntime}
          isRefreshing={isRefreshing}
          sidebarCollapsed={sidebarCollapsed}
          unreadNotifications={unreadNotifications}
          notificationsOpen={notificationsOpen}
          onToggleNotifications={onToggleNotifications}
          onOpenCommandPalette={onOpenCommandPalette}
          onToggleSidebar={onToggleSidebar}
          onRefresh={onRefresh}
        />

        {(connectionState === 'disconnected' || connectionState === 'error') && (
          <div className="main-layout__offline-banner motion-dropdown" role="alert">
            <span>
              <strong>{connectionState === 'error' ? 'Backend Issue:' : 'Backend Offline:'}</strong>{' '}
              {offlineMessage || 'Local FastAPI server unreachable.'}
            </span>
            <button type="button" className="ui-btn" onClick={onRefresh} disabled={isRefreshing}>
              {isRefreshing ? 'Retrying...' : isElectronRuntime ? 'Restart Backend' : 'Retry Connection'}
            </button>
          </div>
        )}

        <main className="main-layout__content">
          <div className="main-layout__viewport">{children}</div>
        </main>
      </div>
    </div>
  );
}
