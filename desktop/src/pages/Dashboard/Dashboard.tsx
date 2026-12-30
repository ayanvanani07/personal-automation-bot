import { useCallback, useEffect, useMemo, useState } from 'react';

import { EmptyState } from '@/components/UI/EmptyState';
import { ErrorState } from '@/components/UI/ErrorState';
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
    return 'Not started';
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

  return (
    <div className="dashboard-page">
      <div className="dashboard-page__header-bar">
        <p className="dashboard-page__subnote">
          Live operational metrics directly from SQLite, AutomationEngine, APScheduler, AI
          providers, and OAuth integrations.
          {lastUpdated ? ` Last synced ${lastUpdated}.` : ''}
        </p>
        <button
          type="button"
          className="dashboard-page__refresh-btn"
          disabled={isLoading || diagnostics.isRefreshing}
          onClick={() => {
            void diagnostics.refresh();
            void loadTelemetry();
          }}
        >
          {isLoading ? 'Syncing Telemetry...' : 'Sync Dashboard'}
        </button>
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

      <section className="dashboard-page__kpi-grid" aria-label="Overview statistics">
        <article className="dashboard-page__kpi-card">
          <span className="dashboard-page__kpi-label">Total Automations</span>
          <strong className="dashboard-page__kpi-value mono">{totalAutomationsCount}</strong>
          <span className="dashboard-page__kpi-meta">
            {analytics?.total_reusable_workflows ?? 0} reusable workflow templates
          </span>
        </article>

        <article className="dashboard-page__kpi-card">
          <span className="dashboard-page__kpi-label">Active Automations</span>
          <strong className="dashboard-page__kpi-value mono">{activeExecutionsCount}</strong>
          <span className="dashboard-page__kpi-meta">
            Running, queued, paused, or awaiting approval
          </span>
        </article>

        <article className="dashboard-page__kpi-card">
          <span className="dashboard-page__kpi-label">Completed Executions</span>
          <strong className="dashboard-page__kpi-value mono">{completedExecutionsCount}</strong>
          <span className="dashboard-page__kpi-meta">
            Success rate{' '}
            {analytics ? `${(analytics.overall_success_rate * 100).toFixed(0)}%` : '-'}
          </span>
        </article>

        <article
          className={`dashboard-page__kpi-card ${
            failedExecutionsCount > 0 ? 'dashboard-page__kpi-card--alert' : ''
          }`}
        >
          <span className="dashboard-page__kpi-label">Failed Executions</span>
          <strong className="dashboard-page__kpi-value mono">{failedExecutionsCount}</strong>
          <span className="dashboard-page__kpi-meta">
            {analytics?.partially_completed_executions ?? 0} partial completions
          </span>
        </article>

        <article className="dashboard-page__kpi-card">
          <span className="dashboard-page__kpi-label">Scheduled Workflows</span>
          <strong className="dashboard-page__kpi-value mono">
            {schedules?.summary.active_schedules ?? 0}
          </strong>
          <span className="dashboard-page__kpi-meta">
            {schedules?.summary.total_schedules ?? 0} total ·{' '}
            {schedules?.summary.paused_schedules ?? 0} paused
          </span>
        </article>

        <article className="dashboard-page__kpi-card">
          <span className="dashboard-page__kpi-label">Connected Integrations</span>
          <strong className="dashboard-page__kpi-value mono">
            {integrations?.connected_accounts ?? 0}
          </strong>
          <span className="dashboard-page__kpi-meta">
            {integrations?.total_connections ?? 0} total OAuth connections
          </span>
        </article>
      </section>

      <section className="dashboard-page__panel" aria-label="Quick actions">
        <div className="dashboard-page__panel-head">
          <h2>Quick Actions</h2>
          {pendingApprovals > 0 && (
            <button
              type="button"
              className="dashboard-page__refresh-btn"
              onClick={() => onNavigate('approvals')}
            >
              Review {pendingApprovals} Pending Approval{pendingApprovals === 1 ? '' : 's'}
            </button>
          )}
        </div>

        <div className="dashboard-page__actions-grid">
          <button
            type="button"
            className="dashboard-page__action-btn"
            onClick={() => onNavigate('automations')}
          >
            <span className="dashboard-page__action-title">Start Automation</span>
            <span className="dashboard-page__action-desc">
              Launch Windows apps, inspect files, or manage active runs
            </span>
          </button>

          <button
            type="button"
            className="dashboard-page__action-btn"
            onClick={() => onNavigate('assistant')}
          >
            <span className="dashboard-page__action-title">Open AI Assistant</span>
            <span className="dashboard-page__action-desc">
              Generate, review, and approve structured multi-step plans
            </span>
          </button>

          <button
            type="button"
            className="dashboard-page__action-btn"
            onClick={() => onNavigate('workflow-intelligence')}
          >
            <span className="dashboard-page__action-title">Create Workflow</span>
            <span className="dashboard-page__action-desc">
              Save reusable templates from verified patterns &amp; analytics
            </span>
          </button>

          <button
            type="button"
            className="dashboard-page__action-btn"
            onClick={() => onNavigate('scheduler')}
          >
            <span className="dashboard-page__action-title">View Scheduler</span>
            <span className="dashboard-page__action-desc">
              Manage recurring cron, interval, and one-time automations
            </span>
          </button>

          <button
            type="button"
            className="dashboard-page__action-btn"
            onClick={() => onNavigate('integrations')}
          >
            <span className="dashboard-page__action-title">Manage Integrations</span>
            <span className="dashboard-page__action-desc">
              Connect and interact with Gmail, Calendar, and GitHub
            </span>
          </button>
        </div>
      </section>

      <div className="dashboard-page__two-col">
        <section className="dashboard-page__panel" aria-label="Recent activity">
          <div className="dashboard-page__panel-head">
            <h2>Recent Activity</h2>
            <button
              type="button"
              className="dashboard-page__refresh-btn"
              onClick={() => onNavigate('history')}
            >
              Open Full History
            </button>
          </div>

          {recentExecutions.length === 0 ? (
            <EmptyState
              title="No Automation Executions Recorded"
              description="Ask the AI Assistant to build an automation plan or run a scheduled workflow to see live execution history here."
              actionLabel="Open AI Assistant"
              onAction={() => onNavigate('assistant')}
            />
          ) : (
            <div className="dashboard-page__activity-list">
              {recentExecutions.map((exec) => {
                const isFailure = exec.status === 'FAILED' || exec.status === 'BLOCKED';
                return (
                  <article key={exec.id} className="dashboard-page__activity-row">
                    <div className="dashboard-page__activity-top">
                      <span className="mono">Execution {exec.id.slice(0, 8)}</span>
                      <span
                        className={`dashboard-page__status-pill mono ${
                          isFailure ? 'dashboard-page__status-pill--critical' : ''
                        }`}
                      >
                        {exec.status}
                      </span>
                    </div>
                    <div className="dashboard-page__activity-meta mono">
                      <span>
                        Steps: {exec.completed_steps}/{exec.total_steps}
                      </span>
                      <span>Duration: {formatDuration(exec.started_at, exec.completed_at)}</span>
                      <span>{new Date(exec.created_at).toLocaleString()}</span>
                    </div>
                    <div className="dashboard-page__activity-top">
                      <span className="dashboard-page__kpi-meta">
                        {exec.error_message ||
                          exec.latest_event ||
                          (exec.dry_run ? 'Dry-run simulation' : 'Standard authorized run')}
                      </span>
                      <button
                        type="button"
                        className="dashboard-page__refresh-btn"
                        onClick={() => onNavigate('history')}
                      >
                        Inspect
                      </button>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>

        <section className="dashboard-page__panel" aria-label="System health">
          <div className="dashboard-page__panel-head">
            <h2>System Health</h2>
            <button
              type="button"
              className="dashboard-page__refresh-btn"
              onClick={() => onNavigate('settings')}
            >
              Configure
            </button>
          </div>

          <div className="dashboard-page__health-list">
            <div className="dashboard-page__health-item">
              <div>
                <div className="dashboard-page__health-title">Backend API</div>
                <div className="dashboard-page__health-detail mono">
                  {health ? `v${health.version} · ${health.environment}` : 'Awaiting health check'}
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
                        aiConfig.selected_model_id ?? 'no model selected'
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
                        systemStatus.database_connected ? 'read/write ready' : 'disconnected'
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
                    : 'Scheduler telemetry unavailable'}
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
                    : 'Integration status unavailable'}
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
