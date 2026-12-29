import type { ReactNode } from 'react';

import { Header } from '@/components/Header/Header';
import { Sidebar } from '@/components/Sidebar/Sidebar';
import type { ConnectionIndicatorState } from '@/hooks/useBackendStatus';

import './MainLayout.css';

interface MainLayoutProps {
  activeRoute: string;
  pageTitle: string;
  pageSubtitle: string;
  connectionState: ConnectionIndicatorState;
  isElectronRuntime: boolean;
  isRefreshing: boolean;
  navBadges?: Record<string, number>;
  onNavigate: (routeId: string) => void;
  onRefresh: () => void;
  children: ReactNode;
}

export function MainLayout({
  activeRoute,
  pageTitle,
  pageSubtitle,
  connectionState,
  isElectronRuntime,
  isRefreshing,
  navBadges,
  onNavigate,
  onRefresh,
  children,
}: MainLayoutProps) {
  return (
    <div className="main-layout">
      <Sidebar activeRoute={activeRoute} onNavigate={onNavigate} badges={navBadges} />
      <div className="main-layout__body">
        <Header
          title={pageTitle}
          subtitle={pageSubtitle}
          connectionState={connectionState}
          isElectronRuntime={isElectronRuntime}
          isRefreshing={isRefreshing}
          onRefresh={onRefresh}
        />
        <main className="main-layout__content">{children}</main>
      </div>
    </div>
  );
}
