import { useEffect, useState } from 'react';

import { ErrorBoundary } from '@/components/ErrorBoundary/ErrorBoundary';
import { ToastContainer } from '@/components/Toast/Toast';
import type { ActiveRouteId } from '@/constants/app';
import { ToastProvider } from '@/contexts/ToastContext';
import { useBackendStatus } from '@/hooks/useBackendStatus';
import { useToast } from '@/hooks/useToast';
import { MainLayout } from '@/layouts/MainLayout/MainLayout';
import { AppRoutes } from '@/routes/AppRoutes';
import { apiClient } from '@/services/api/api-client';
import { websocketClient } from '@/services/websocket/websocket-client';

const ROUTE_HEADERS: Record<ActiveRouteId, { title: string; subtitle: string }> = {
  dashboard: {
    title: 'System Dashboard',
    subtitle: 'Local runtime diagnostics, API connectivity, and database readiness',
  },
  assistant: {
    title: 'AI Assistant & Structured Planning',
    subtitle: 'Understand natural-language instructions, ask clarifications, and validate safe plans',
  },
  automations: {
    title: 'Windows & Files Workspace',
    subtitle: 'Manage registered applications, desktop windows, hardware metrics, and file organization',
  },
  browser: {
    title: 'Managed Browser Automation',
    subtitle: 'Isolated Playwright Chromium sessions, SSRF-guarded navigation, inspection, and captures',
  },
  scheduler: {
    title: 'Scheduler & Recurring Workflows',
    subtitle: 'Timezone-aware one-time, interval, and cron workflows executed through AutomationEngine',
  },
  integrations: {
    title: 'Connected Integrations',
    subtitle: 'OAuth 2.0 external connections, encrypted credentials, health status, and approval-gated tools',
  },
  memory: {
    title: 'Personal & Project Memory',
    subtitle: 'User-controlled structured memory, expiration TTLs, retrieval settings, and separated system knowledge',
  },
  'workflow-intelligence': {
    title: 'Workflow Intelligence',
    subtitle: 'Detected execution patterns, grounded workflow suggestions, reusable templates, and feedback',
  },
  approvals: {
    title: 'Security Approvals',
    subtitle: 'Inspect, approve, or reject high-risk tool operations and review audit logs',
  },
  tools: {
    title: 'Tools & Safety Policies',
    subtitle: 'Manage filesystem and system tools gated by centralized policy controls',
  },
  settings: {
    title: 'Settings & Credential Vault',
    subtitle: 'Manage typed configuration and DPAPI-encrypted local secrets',
  },
};

function WorkspaceShell() {
  const diagnostics = useBackendStatus();
  const { showToast } = useToast();
  const [activeRoute, setActiveRoute] = useState<ActiveRouteId>('dashboard');
  const [pendingApprovalsCount, setPendingApprovalsCount] = useState(0);

  useEffect(() => {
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
  }, [showToast]);

  const headerMeta = ROUTE_HEADERS[activeRoute];

  return (
    <MainLayout
      activeRoute={activeRoute}
      pageTitle={headerMeta.title}
      pageSubtitle={headerMeta.subtitle}
      connectionState={diagnostics.connectionState}
      isElectronRuntime={diagnostics.isElectronRuntime}
      isRefreshing={diagnostics.isRefreshing}
      navBadges={{ approvals: pendingApprovalsCount }}
      onNavigate={(id) => setActiveRoute(id as ActiveRouteId)}
      onRefresh={() => {
        void diagnostics.refresh();
      }}
    >
      <AppRoutes activeRoute={activeRoute} diagnostics={diagnostics} />
    </MainLayout>
  );
}

export function App() {
  return (
    <ErrorBoundary>
      <ToastProvider>
        <WorkspaceShell />
        <ToastContainer />
      </ToastProvider>
    </ErrorBoundary>
  );
}

export default App;
