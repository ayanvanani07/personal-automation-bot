import { useCallback, useEffect, useMemo, useState } from 'react';

import { EmptyState } from '@/components/UI/EmptyState';
import { ErrorState } from '@/components/UI/ErrorState';
import { RefreshIcon } from '@/components/UI/Icons';
import { DashboardSkeleton } from '@/components/UI/Skeleton';
import type { ActiveRouteId } from '@/constants/app';
import type { BackendDiagnostics } from '@/hooks/useBackendStatus';
import { apiClient } from '@/services/api/api-client';
import { ApiError } from '@/services/api/api-errors';
import { websocketClient } from '@/services/websocket/websocket-client';
import type {
  AIConfiguration,
  AutomationExecutionItem,
  ExecutionStatus,
  HealthResponse,
  IntegrationHealthItem,
  IntegrationOverviewResponse,
  IntegrationProvider,
  ScheduleListResponse,
  SystemStatusResponse,
  WorkflowAnalyticsResponse,
} from '@/types/api';

import './Dashboard.css';

interface DashboardProps {
  diagnostics: BackendDiagnostics;
  onNavigate: (route: ActiveRouteId) => void;
}

const ACTIVE_EXECUTION_STATUSES = new Set<ExecutionStatus>([
  'CREATED',
  'VALIDATING',
  'AWAITING_APPROVAL',
  'READY',
  'RUNNING',
  'PAUSED',
  'CANCELLING',
]);

function formatDuration(startedAt: string | null, completedAt: string | null): string {
  if (!startedAt) {
    return '-';
  }
  const start = Date.parse(startedAt);
  if (Number.isNaN(start)) {
    return '-';
  }
  const end = completedAt ? Date.parse(completedAt) : Date.now();
  const deltaMs = Math.max(0, end - start);
  if (deltaMs < 1000) {
    return `${Math.round(deltaMs)}ms`;
  }
  return `${(deltaMs / 1000).toFixed(2)}s`;
}

export function Dashboard({ diagnostics, onNavigate }: DashboardProps) {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [systemStatus, setSystemStatus] = useState<SystemStatusResponse | null>(null);
  const [executions, setExecutions] = useState<AutomationExecutionItem[]>([]);
  const [executionsTotal, setExecutionsTotal] = useState<number>(0);
  const [analytics, setAnalytics] = useState<WorkflowAnalyticsResponse | null>(null);
  const [schedules, setSchedules] = useState<ScheduleListResponse | null>(null);
  const [integrations, setIntegrations] = useState<IntegrationOverviewResponse | null>(null);
  const [integrationHealth, setIntegrationHealth] = useState<IntegrationHealthItem[]>([]);
  const [aiConfig, setAiConfig] = useState<AIConfiguration | null>(null);
  const [pendingApprovals, setPendingApprovals] = useState<number>(0);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [hasLoadedOnce, setHasLoadedOnce] = useState<boolean>(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [lastUpdated, setLastUpdated] = useState<string | null>(null);

  const loadTelemetry = useCallback(async () => {
    setIsLoading(true);
    setLoadError(null);
    const results = await Promise.allSettled([
      apiClient.getHealth(),
      apiClient.getSystemStatus(),
      apiClient.listExecutions({ limit: 25, offset: 0 }),
      apiClient.getWorkflowAnalytics(),
      apiClient.listSchedules({ limit: 20, offset: 0 }),
      apiClient.listIntegrations(),
      Promise.all(
        (['gmail', 'google_calendar', 'github'] as IntegrationProvider[]).map((provider) =>
          apiClient.checkIntegrationHealth(provider).catch(() => [] as IntegrationHealthItem[]),
        ),
      ).then((chunks) => chunks.flat()),
      apiClient.getAIConfiguration(),
      apiClient.listApprovals('pending', 1, 0),
    ]);

    const [
      healthRes,
      statusRes,
      execRes,
      analyticsRes,
      schedulesRes,
      integrationsRes,
      intHealthRes,
      aiRes,
      approvalsRes,
    ] = results;

    if (healthRes.status === 'fulfilled') setHealth(healthRes.value);
    if (statusRes.status === 'fulfilled') setSystemStatus(statusRes.value);
    if (execRes.status === 'fulfilled') {
      setExecutions(execRes.value.items);
      setExecutionsTotal(execRes.value.total);
    }
    if (analyticsRes.status === 'fulfilled') setAnalytics(analyticsRes.value);
    if (schedulesRes.status === 'fulfilled') setSchedules(schedulesRes.value);
    if (integrationsRes.status === 'fulfilled') setIntegrations(integrationsRes.value);
    if (intHealthRes.status === 'fulfilled') setIntegrationHealth(intHealthRes.value);
    if (aiRes.status === 'fulfilled') setAiConfig(aiRes.value);
    if (approvalsRes.status === 'fulfilled') setPendingApprovals(approvalsRes.value.total);

    const fulfilledCount = results.filter((item) => item.status === 'fulfilled').length;
    if (fulfilledCount === 0) {
      const firstRejected = results.find(
        (item): item is PromiseRejectedResult => item.status === 'rejected',
      );
      const reason = firstRejected?.reason;
      setLoadError(
        reason instanceof ApiError
          ? reason.message
          : 'Unable to reach the FastAPI backend for live dashboard metrics.',
      );
    } else {
      setLastUpdated(new Date().toLocaleTimeString());
    }
    setHasLoadedOnce(true);
    setIsLoading(false);
  }, []);

  useEffect(() => {
    void loadTelemetry();
  }, [loadTelemetry]);

  useEffect(() => {
    return websocketClient.subscribe((event) => {
      if (
        event.event_type.startsWith('execution.') ||
        event.event_type.startsWith('schedule.') ||
        event.event_type.startsWith('approval.') ||
        event.event_type.startsWith('integration.') ||
        event.event_type.startsWith('ai.provider_')
      ) {
        void loadTelemetry();
      }
    });
  }, [loadTelemetry]);

  const activeExecutionsCount = useMemo(
    () => executions.filter((item) => ACTIVE_EXECUTION_STATUSES.has(item.status)).length,
    [executions],
  );

  const completedExecutionsCount = useMemo(() => {
    if (analytics) {
      return analytics.completed_executions;
    }
    return executions.filter((item) => item.status === 'COMPLETED').length;
  }, [analytics, executions]);

  const failedExecutionsCount = useMemo(() => {
    if (analytics) {
      return analytics.failed_executions;
    }
    return executions.filter(
      (item) => item.status === 'FAILED' || item.status === 'BLOCKED',
    ).length;
  }, [analytics, executions]);

  const totalAutomationsCount = useMemo(() => {
    if (analytics) {
      return Math.max(analytics.total_executions, executionsTotal);
    }
    return executionsTotal;
  }, [analytics, executionsTotal]);

  const unhealthyIntegrations = useMemo(
    () => integrationHealth.filter((item) => !item.healthy && item.connection_id !== null),
    [integrationHealth],
  );

  const recentExecutions = useMemo(() => executions.slice(0, 8), [executions]);

  if (isLoading && !hasLoadedOnce) {
    return <DashboardSkeleton />;
  }

  return (
    <div className="dashboard-page">
      <div className="dashboard-page__topbar">
        <div className="dashboard-page__sync-meta mono">
          <span>{lastUpdated ? `Synced ${lastUpdated}` : 'Telemetry pending'}</span>
          {systemStatus && <span>· Up {systemStatus.uptime_seconds.toFixed(0)}s</span>}
        </div>

        <div className="dashboard-page__topbar-actions">
          {pendingApprovals > 0 && (
            <button
              type="button"
              className="ui-btn ui-btn--danger"
              onClick={() => onNavigate('approvals')}
            >
              Review {pendingApprovals} Pending Approval{pendingApprovals === 1 ? '' : 's'}
            </button>
          )}
          <button
            type="button"
            className="ui-btn"
            disabled={isLoading || diagnostics.isRefreshing}
            onClick={() => {
              void diagnostics.refresh();
              void loadTelemetry();
            }}
          >
            <RefreshIcon />
            <span>{isLoading ? 'Syncing...' : 'Sync Dashboard'}</span>
          </button>
        </div>
      </div>

      {loadError && (
        <ErrorState
          title="Backend Connection Error"
          message={loadError}
          retryLabel="Retry Telemetry Sync"
          onRetry={() => {
            void diagnostics.refresh();
            void loadTelemetry();
          }}
        />
      )}

      <section className="ui-stat-strip" aria-label="Overview statistics">
        <div className="ui-stat-cell">
          <span className="ui-stat-label">Total Automations</span>
          <strong className="ui-stat-value">{totalAutomationsCount}</strong>
          <span className="ui-stat-meta">
            {analytics?.total_reusable_workflows ?? 0} reusable templates
          </span>
        </div>

        <div className="ui-stat-cell">
          <span className="ui-stat-label">Active Automations</span>
          <strong className="ui-stat-value">{activeExecutionsCount}</strong>
          <span className="ui-stat-meta">Running or waiting</span>
        </div>

        <div className="ui-stat-cell">
          <span className="ui-stat-label">Completed Executions</span>
          <strong className="ui-stat-value">{completedExecutionsCount}</strong>
          <span className="ui-stat-meta">
            Rate {analytics ? `${(analytics.overall_success_rate * 100).toFixed(0)}%` : '-'}
          </span>
        </div>

        <div className={`ui-stat-cell ${failedExecutionsCount > 0 ? 'ui-stat-cell--alert' : ''}`}>
          <span className="ui-stat-label">Failed Executions</span>
          <strong className="ui-stat-value">{failedExecutionsCount}</strong>
          <span className="ui-stat-meta">
            {analytics?.partially_completed_executions ?? 0} partial
          </span>
        </div>

        <div className="ui-stat-cell">
          <span className="ui-stat-label">Scheduled Workflows</span>
          <strong className="ui-stat-value">{schedules?.summary.active_schedules ?? 0}</strong>
          <span className="ui-stat-meta">
            {schedules?.summary.total_schedules ?? 0} total ·{' '}
            {schedules?.summary.paused_schedules ?? 0} paused
          </span>
        </div>

        <div className="ui-stat-cell">
          <span className="ui-stat-label">Connected Integrations</span>
          <strong className="ui-stat-value">{integrations?.connected_accounts ?? 0}</strong>
          <span className="ui-stat-meta">
            {integrations?.total_connections ?? 0} OAuth configured
          </span>
        </div>
      </section>

      <section className="dashboard-page__quick-bar" aria-label="Quick actions">
        <span className="dashboard-page__quick-title">Quick Launch</span>
        <div className="dashboard-page__quick-actions">
          <button
            type="button"
            className="ui-btn ui-btn--primary"
            onClick={() => onNavigate('assistant')}
          >
            Open AI Assistant
          </button>
          <button type="button" className="ui-btn" onClick={() => onNavigate('automations')}>
            Start Automation
          </button>
          <button
            type="button"
            className="ui-btn"
            onClick={() => onNavigate('workflow-intelligence')}
          >
            Create Workflow
          </button>
          <button type="button" className="ui-btn" onClick={() => onNavigate('scheduler')}>
            View Scheduler
          </button>
          <button type="button" className="ui-btn" onClick={() => onNavigate('integrations')}>
            Manage Integrations
          </button>
        </div>
      </section>

      <div className="dashboard-page__two-col">
        <section className="dashboard-page__panel" aria-label="Recent activity">
          <div className="dashboard-page__panel-head">
            <h2>Recent Activity</h2>
            <button type="button" className="ui-btn" onClick={() => onNavigate('history')}>
              Full History
            </button>
          </div>

          {recentExecutions.length === 0 ? (
            <EmptyState
              title="No Executions Recorded"
              description="Submit a task in AI Assistant or trigger a scheduled workflow to track run history."
              actionLabel="Open AI Assistant"
              onAction={() => onNavigate('assistant')}
            />
          ) : (
            <div className="ui-table-wrap">
              <table className="ui-table">
                <thead>
                  <tr>
                    <th>Run</th>
                    <th>Status</th>
                    <th>Steps</th>
                    <th>Duration</th>
                    <th>Timestamp</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {recentExecutions.map((exec) => {
                    const isFailure = exec.status === 'FAILED' || exec.status === 'BLOCKED';
                    return (
                      <tr key={exec.id}>
                        <td className="mono">{exec.id.slice(0, 8)}</td>
                        <td>
                          <span
                            className={`dashboard-page__status-pill mono ${
                              isFailure ? 'dashboard-page__status-pill--critical' : ''
                            }`}
                          >
                            {exec.status}
                          </span>
                        </td>
                        <td className="mono">
                          {exec.completed_steps}/{exec.total_steps}
                        </td>
                        <td className="mono">
                          {formatDuration(exec.started_at, exec.completed_at)}
                        </td>
                        <td className="mono dashboard-page__cell-detail">
                          {new Date(exec.created_at).toLocaleString()}
                        </td>
                        <td>
                          <button
                            type="button"
                            className="ui-btn ui-btn--ghost"
                            onClick={() => onNavigate('history')}
                          >
                            Inspect
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="dashboard-page__panel" aria-label="System health">
          <div className="dashboard-page__panel-head">
            <h2>System Health</h2>
            <button type="button" className="ui-btn" onClick={() => onNavigate('settings')}>
              Configure
            </button>
          </div>

          <div className="dashboard-page__health-list">
            <div className="dashboard-page__health-item">
              <div>
                <div className="dashboard-page__health-title">Backend API</div>
                <div className="dashboard-page__health-detail mono">
                  {health ? `v${health.version} · ${health.environment}` : 'Checking'}
                </div>
              </div>
              <span
                className={`dashboard-page__status-pill mono ${
                  diagnostics.connectionState === 'disconnected'
                    ? 'dashboard-page__status-pill--critical'
                    : ''
                }`}
              >
                {diagnostics.connectionState.toUpperCase()}
              </span>
            </div>

            <div className="dashboard-page__health-item">
              <div>
                <div className="dashboard-page__health-title">AI Provider</div>
                <div className="dashboard-page__health-detail mono">
                  {aiConfig
                    ? `${aiConfig.selected_provider_id} · ${
                        aiConfig.selected_model_id ?? 'unselected'
                      }`
                    : 'Not loaded'}
                </div>
              </div>
              <span
                className={`dashboard-page__status-pill mono ${
                  aiConfig?.active_provider?.connection_status === 'error' ||
                  aiConfig?.active_provider?.connection_status === 'quota_exhausted'
                    ? 'dashboard-page__status-pill--critical'
                    : ''
                }`}
              >
                {aiConfig?.active_provider?.connection_status.toUpperCase() ?? 'UNKNOWN'}
              </span>
            </div>

            <div className="dashboard-page__health-item">
              <div>
                <div className="dashboard-page__health-title">Database Storage</div>
                <div className="dashboard-page__health-detail mono">
                  {systemStatus
                    ? `${systemStatus.database_dialect} · ${
                        systemStatus.database_connected ? 'ready' : 'disconnected'
                      }`
                    : health?.database ?? 'Unknown'}
                </div>
              </div>
              <span
                className={`dashboard-page__status-pill mono ${
                  health?.database === 'disconnected'
                    ? 'dashboard-page__status-pill--critical'
                    : ''
                }`}
              >
                {health?.database === 'connected' ? 'CONNECTED' : 'DEGRADED'}
              </span>
            </div>

            <div className="dashboard-page__health-item">
              <div>
                <div className="dashboard-page__health-title">Scheduler Engine</div>
                <div className="dashboard-page__health-detail mono">
                  {schedules
                    ? `${schedules.summary.active_schedules} active · ${schedules.summary.failed_schedules} failed`
                    : 'Unavailable'}
                </div>
              </div>
              <span
                className={`dashboard-page__status-pill mono ${
                  (schedules?.summary.failed_schedules ?? 0) > 0
                    ? 'dashboard-page__status-pill--critical'
                    : ''
                }`}
              >
                {schedules ? 'ACTIVE' : 'UNKNOWN'}
              </span>
            </div>

            <div className="dashboard-page__health-item">
              <div>
                <div className="dashboard-page__health-title">Integrations Health</div>
                <div className="dashboard-page__health-detail mono">
                  {integrations
                    ? `${integrations.connected_accounts} connected · ${unhealthyIntegrations.length} issues`
                    : 'Unavailable'}
                </div>
              </div>
              <span
                className={`dashboard-page__status-pill mono ${
                  unhealthyIntegrations.length > 0
                    ? 'dashboard-page__status-pill--critical'
                    : ''
                }`}
              >
                {unhealthyIntegrations.length > 0 ? 'ATTENTION' : 'HEALTHY'}
              </span>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
