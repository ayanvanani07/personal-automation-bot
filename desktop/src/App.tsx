import { useCallback, useEffect, useState } from 'react';

import { CommandPalette } from '@/components/CommandPalette/CommandPalette';
import { ErrorBoundary } from '@/components/ErrorBoundary/ErrorBoundary';
import { NotificationCenter } from '@/components/NotificationCenter/NotificationCenter';
import { ToastContainer } from '@/components/Toast/Toast';
import { NAVIGATION_ITEMS, type ActiveRouteId } from '@/constants/app';
import { NotificationProvider } from '@/contexts/NotificationContext';
import { ToastProvider } from '@/contexts/ToastContext';
import { useBackendStatus } from '@/hooks/useBackendStatus';
import { useNotifications } from '@/hooks/useNotifications';
import { useToast } from '@/hooks/useToast';
import { MainLayout } from '@/layouts/MainLayout/MainLayout';
import { AppRoutes } from '@/routes/AppRoutes';
import { apiClient } from '@/services/api/api-client';
import { configureRuntimeBackendBaseUrl } from '@/services/api/api-config';
import { electronService } from '@/services/electron/electron-service';
import { websocketClient } from '@/services/websocket/websocket-client';

const ROUTE_HEADERS: Record<ActiveRouteId, { title: string; subtitle: string; section: string }> = {
  dashboard: {
    title: 'System Dashboard',
    subtitle: 'Overview telemetry, recent executions, quick launch actions, and service health',
    section: 'Core',
  },
  assistant: {
    title: 'AI Assistant & Structured Planning',
    subtitle: 'Natural-language chat, Markdown output, plan review, approvals, and execution',
    section: 'Core',
  },
  automations: {
    title: 'Desktop, Files & Automation Runs',
    subtitle: 'Windows apps, visible windows, hardware telemetry, file organization, and active runs',
    section: 'Automation',
  },
  browser: {
    title: 'Managed Browser Automation',
    subtitle: 'Isolated Playwright Chromium sessions, SSRF-guarded navigation, inspection, and captures',
    section: 'Automation',
  },
  scheduler: {
    title: 'Scheduler & Recurring Workflows',
    subtitle: 'Timezone-aware one-time, interval, and cron workflows executed through AutomationEngine',
    section: 'Automation',
  },
  integrations: {
    title: 'Connected Integrations',
    subtitle: 'OAuth 2.0 Gmail, Google Calendar, and GitHub operations gated by approvals',
    section: 'Connected',
  },
  memory: {
    title: 'Personal & Project Memory',
    subtitle: 'User-controlled structured memory, expiration TTLs, retrieval settings, and system knowledge',
    section: 'Intelligence',
  },
  'workflow-intelligence': {
    title: 'Workflow Intelligence',
    subtitle: 'Detected execution patterns, grounded workflow suggestions, reusable templates, and feedback',
    section: 'Intelligence',
  },
  approvals: {
    title: 'Approval Center',
    subtitle: 'Inspect, approve, or reject high-risk snapshots and review expiration & audit history',
    section: 'Governance',
  },
  tools: {
    title: 'Tools & Safety Policies',
    subtitle: 'Searchable catalog of registered tools, schemas, risk levels, and permission-gated testing',
    section: 'Governance',
  },
  history: {
    title: 'Execution & Audit History',
    subtitle: 'Filterable automation runs, step outputs, persisted tasks, and security audit logs',
    section: 'Governance',
  },
  settings: {
    title: 'Settings & Preferences',
    subtitle: 'General appearance, AI providers, automation defaults, memory retention, security, and app diagnostics',
    section: 'System',
  },
};

const VALID_ROUTE_IDS = new Set<string>(NAVIGATION_ITEMS.map((item) => item.id));

const ALT_SHORTCUT_ROUTE: Record<string, ActiveRouteId> = {
  '1': 'dashboard',
  '2': 'assistant',
  '3': 'automations',
  '4': 'browser',
  '5': 'scheduler',
  '6': 'integrations',
  '7': 'memory',
  '8': 'workflow-intelligence',
  '9': 'approvals',
  '0': 'settings',
};

function WorkspaceShell() {
  const diagnostics = useBackendStatus();
  const { showToast } = useToast();
  const { unreadCount } = useNotifications();
  const [activeRoute, setActiveRoute] = useState<ActiveRouteId>('dashboard');
  const [pendingApprovalsCount, setPendingApprovalsCount] = useState(0);
  const [commandPaletteOpen, setCommandPaletteOpen] = useState(false);
  const [notificationsOpen, setNotificationsOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [runtimeSynced, setRuntimeSynced] = useState(() => !electronService.isElectron());

  useEffect(() => {
    if (runtimeSynced) {
      return;
    }
    let cancelled = false;
    void electronService
      .getBackendStatus()
      .then((status) => {
        if (status?.baseUrl) {
          configureRuntimeBackendBaseUrl(status.baseUrl);
        }
      })
      .finally(() => {
        if (!cancelled) {
          setRuntimeSynced(true);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [runtimeSynced]);

  const navigateSafely = useCallback((candidate: string) => {
    if (VALID_ROUTE_IDS.has(candidate)) {
      setActiveRoute(candidate as ActiveRouteId);
    } else {
      setActiveRoute('dashboard');
    }
  }, []);

  useEffect(() => {
    if (!runtimeSynced) {
      return;
    }
    void apiClient
      .listSettings(50, 0)
      .then((res) => {
        const defaultRoute = res.items.find((s) => s.key === 'ui.default_route')?.value;
        if (defaultRoute && VALID_ROUTE_IDS.has(defaultRoute)) {
          setActiveRoute(defaultRoute as ActiveRouteId);
        }
      })
      .catch(() => {});
  }, [runtimeSynced]);

  useEffect(() => {
    if (!runtimeSynced) {
      return;
    }
    websocketClient.connect();
    const unsubscribe = websocketClient.subscribe((event) => {
      if (event.event_type === 'approval.requested') {
        showToast({
          title: 'New Approval Request',
          message: String(event.payload.action_type ?? 'High-risk operation queued'),
          variant: 'default',
        });
      }
      if (
        event.event_type === 'connected' ||
        event.event_type === 'approval.requested' ||
        event.event_type === 'approval.decided'
      ) {
        void apiClient
          .listApprovals('pending', 1, 0)
          .then((res) => setPendingApprovalsCount(res.total))
          .catch(() => {});
      }
    });

    void apiClient
      .listApprovals('pending', 1, 0)
      .then((res) => setPendingApprovalsCount(res.total))
      .catch(() => {});

    return () => {
      unsubscribe();
      websocketClient.disconnect();
    };
  }, [showToast, runtimeSynced]);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      const mod = event.ctrlKey || event.metaKey;
      if (mod && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setNotificationsOpen(false);
        setCommandPaletteOpen((prev) => !prev);
      } else if (mod && event.shiftKey && event.key.toLowerCase() === 'n') {
        event.preventDefault();
        setCommandPaletteOpen(false);
        setNotificationsOpen((prev) => !prev);
      } else if (event.altKey && !mod && ALT_SHORTCUT_ROUTE[event.key]) {
        event.preventDefault();
        setActiveRoute(ALT_SHORTCUT_ROUTE[event.key]);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, []);

  useEffect(() => {
    const unsubscribeMenu = electronService.onMenuCommand((command) => {
      if (command === 'command:palette') {
        setNotificationsOpen(false);
        setCommandPaletteOpen(true);
      } else if (command === 'command:notifications') {
        setCommandPaletteOpen(false);
        setNotificationsOpen((prev) => !prev);
      } else if (command.startsWith('nav:')) {
        navigateSafely(command.slice(4));
      }
    });
    return unsubscribeMenu;
  }, [navigateSafely]);

  const handleToggleNotifications = useCallback(() => {
    setCommandPaletteOpen(false);
    setNotificationsOpen((prev) => !prev);
  }, []);

  const handleOpenCommandPalette = useCallback(() => {
    setNotificationsOpen(false);
    setCommandPaletteOpen(true);
  }, []);

  const handleToggleSidebar = useCallback(() => {
    setSidebarCollapsed((prev) => !prev);
  }, []);

  const { refresh: refreshBackend, restartBackend } = diagnostics;
  const handleRefreshBackend = useCallback(() => {
    if (
      diagnostics.isElectronRuntime &&
      (diagnostics.connectionState === 'disconnected' || diagnostics.connectionState === 'error')
    ) {
      void restartBackend();
      return;
    }
    void refreshBackend();
  }, [diagnostics.isElectronRuntime, diagnostics.connectionState, restartBackend, refreshBackend]);

  const headerMeta = ROUTE_HEADERS[activeRoute] ?? ROUTE_HEADERS.dashboard;

  return (
    <>
      <MainLayout
        activeRoute={activeRoute}
        pageTitle={headerMeta.title}
        pageSubtitle={headerMeta.subtitle}
        sectionLabel={headerMeta.section}
        connectionState={diagnostics.connectionState}
        isElectronRuntime={diagnostics.isElectronRuntime}
        isRefreshing={diagnostics.isRefreshing}
        navBadges={{ approvals: pendingApprovalsCount }}
        unreadNotifications={unreadCount}
        notificationsOpen={notificationsOpen}
        sidebarCollapsed={sidebarCollapsed}
        offlineMessage={diagnostics.errorMessage}
        onNavigate={navigateSafely}
        onToggleNotifications={handleToggleNotifications}
        onOpenCommandPalette={handleOpenCommandPalette}
        onToggleSidebar={handleToggleSidebar}
        onRefresh={handleRefreshBackend}
      >
        <AppRoutes
          activeRoute={activeRoute}
          diagnostics={diagnostics}
          onNavigate={navigateSafely}
        />
      </MainLayout>

      <NotificationCenter
        open={notificationsOpen}
        onClose={() => setNotificationsOpen(false)}
        onNavigate={navigateSafely}
      />

      <CommandPalette
        open={commandPaletteOpen}
        onClose={() => setCommandPaletteOpen(false)}
        onNavigate={navigateSafely}
      />
    </>
  );
}

export function App() {
  return (
    <ErrorBoundary>
      <ToastProvider>
        <NotificationProvider>
          <WorkspaceShell />
          <ToastContainer />
        </NotificationProvider>
      </ToastProvider>
    </ErrorBoundary>
  );
}
