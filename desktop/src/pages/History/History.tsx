import { useCallback, useEffect, useState } from 'react';

import { ConfirmDialog } from '@/components/ConfirmDialog/ConfirmDialog';
import { EmptyState } from '@/components/UI/EmptyState';
import { ErrorState } from '@/components/UI/ErrorState';
import { Pagination } from '@/components/UI/Pagination';
import { SearchBar } from '@/components/UI/SearchBar';
import { PageSkeleton } from '@/components/UI/Skeleton';
import { useToast } from '@/hooks/useToast';
import { apiClient } from '@/services/api/api-client';
import { ApiError } from '@/services/api/api-errors';
import { websocketClient } from '@/services/websocket/websocket-client';
import type {
  AutomationExecutionDetailItem,
  AutomationExecutionItem,
  ExecutionLogItem,
  ExecutionStatus,
  TaskItem,
} from '@/types/api';

import './History.css';

type HistoryTabId = 'executions' | 'tasks' | 'audit';

const STATUS_OPTIONS: Array<{ label: string; value: ExecutionStatus | '' }> = [
  { label: 'All Execution Statuses', value: '' },
  { label: 'COMPLETED', value: 'COMPLETED' },
  { label: 'AWAITING_APPROVAL', value: 'AWAITING_APPROVAL' },
  { label: 'RUNNING', value: 'RUNNING' },
  { label: 'PAUSED', value: 'PAUSED' },
  { label: 'FAILED', value: 'FAILED' },
  { label: 'PARTIALLY_COMPLETED', value: 'PARTIALLY_COMPLETED' },
  { label: 'BLOCKED', value: 'BLOCKED' },
  { label: 'CANCELLED', value: 'CANCELLED' },
];

export function History() {
  const { showToast } = useToast();
  const [activeTab, setActiveTab] = useState<HistoryTabId>('executions');
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [isBusy, setIsBusy] = useState(false);

  const [executions, setExecutions] = useState<AutomationExecutionItem[]>([]);
  const [execTotal, setExecTotal] = useState(0);
  const [execOffset, setExecOffset] = useState(0);
  const [statusFilter, setStatusFilter] = useState<ExecutionStatus | ''>('');
  const [searchTerm, setSearchTerm] = useState('');

  const [selectedDetail, setSelectedDetail] = useState<AutomationExecutionDetailItem | null>(null);
  const [selectedLogs, setSelectedLogs] = useState<ExecutionLogItem[]>([]);

  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [auditLogs, setAuditLogs] = useState<ExecutionLogItem[]>([]);
  const [deleteTarget, setDeleteTarget] = useState<AutomationExecutionItem | null>(null);

  const loadHistory = useCallback(async () => {
    setLoadError(null);
    try {
      const [execRes, tasksRes, logsRes] = await Promise.all([
        apiClient.listExecutions({
          status: statusFilter || undefined,
          limit: 25,
          offset: execOffset,
        }),
        apiClient.listTasks(30, 0),
        apiClient.listLogs(50, 0),
      ]);
      setExecutions(execRes.items);
      setExecTotal(execRes.total);
      setTasks(tasksRes.items);
      setAuditLogs(logsRes.items);
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to load execution history.';
      setLoadError(msg);
    } finally {
      setIsLoading(false);
    }
  }, [statusFilter, execOffset]);

  const inspectExecution = useCallback(
    async (executionId: string) => {
      try {
        const [detail, logsRes] = await Promise.all([
          apiClient.getExecution(executionId),
          apiClient.listExecutionLogs(executionId, 40, 0),
        ]);
        setSelectedDetail(detail);
        setSelectedLogs(logsRes.items);
      } catch (error) {
        const msg = error instanceof ApiError ? error.message : 'Unable to load execution detail.';
        showToast({ title: 'Detail Load Failed', message: msg, variant: 'critical' });
      }
    },
    [showToast],
  );

  useEffect(() => {
    void loadHistory();
  }, [loadHistory]);

  useEffect(() => {
    const unsubscribe = websocketClient.subscribe((event) => {
      if (event.event_type.startsWith('execution.') || event.event_type === 'audit.created') {
        void loadHistory();
        if (selectedDetail && event.payload.execution_id === selectedDetail.id) {
          void inspectExecution(selectedDetail.id);
        }
      }
    });
    return unsubscribe;
  }, [loadHistory, inspectExecution, selectedDetail]);

  const handleAction = async (
    executionId: string,
    action: 'resume' | 'cancel' | 'retry',
  ) => {
    setIsBusy(true);
    try {
      const updated =
        action === 'resume'
          ? await apiClient.resumeExecution(executionId)
          : action === 'cancel'
            ? await apiClient.cancelExecution(executionId, 'Cancelled from Execution History')
            : await apiClient.retryExecution(executionId);
      setSelectedDetail(updated);
      showToast({
        title: `Execution ${updated.status}`,
        message: `Action '${action}' applied.`,
        variant: 'default',
      });
      await loadHistory();
      await inspectExecution(executionId);
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : `Failed to ${action} execution.`;
      showToast({ title: 'Action Failed', message: msg, variant: 'critical' });
    } finally {
      setIsBusy(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) {
      return;
    }
    setIsBusy(true);
    try {
      await apiClient.deleteExecution(deleteTarget.id);
      if (selectedDetail?.id === deleteTarget.id) {
        setSelectedDetail(null);
        setSelectedLogs([]);
      }
      setDeleteTarget(null);
      showToast({
        title: 'Execution Removed',
        message: 'Terminal execution record removed.',
        variant: 'default',
      });
      await loadHistory();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Unable to delete execution.';
      showToast({ title: 'Delete Failed', message: msg, variant: 'critical' });
    } finally {
      setIsBusy(false);
    }
  };

  if (isLoading) {
    return <PageSkeleton split />;
  }

  const normalizedQuery = searchTerm.trim().toLowerCase();
  const visibleExecutions = normalizedQuery
    ? executions.filter(
        (ex) =>
          ex.id.toLowerCase().includes(normalizedQuery) ||
          ex.status.toLowerCase().includes(normalizedQuery) ||
          (ex.error_message ?? '').toLowerCase().includes(normalizedQuery),
      )
    : executions;

  const terminalStates = new Set([
    'COMPLETED',
    'PARTIALLY_COMPLETED',
    'FAILED',
    'BLOCKED',
    'CANCELLED',
  ]);

  return (
    <div className="history-page">
      <div className="history-page__toolbar">
        <div className="history-page__tabs" role="tablist" aria-label="History sections">
          {(
            [
              { id: 'executions', label: `Automation Runs (${execTotal})` },
              { id: 'tasks', label: `Tasks (${tasks.length})` },
              { id: 'audit', label: `Audit Logs (${auditLogs.length})` },
            ] as const
          ).map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={activeTab === tab.id}
              className={`history-page__tab ${activeTab === tab.id ? 'history-page__tab--active' : ''}`}
              onClick={() => setActiveTab(tab.id)}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <button type="button" className="history-page__btn" onClick={() => void loadHistory()}>
          Refresh
        </button>
      </div>

      {loadError && <ErrorState message={loadError} onRetry={() => void loadHistory()} />}

      {activeTab === 'executions' && (
        <div className="history-page__split">
          <section className="history-page__panel" aria-label="Automation executions">
            <h2>Execution Runs</h2>
            <div className="history-page__filters">
              <SearchBar
                value={searchTerm}
                onChange={setSearchTerm}
                placeholder="Filter by execution ID, status, or error..."
                ariaLabel="Filter executions"
              />
              <select
                className="history-page__select"
                aria-label="Filter by execution status"
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value as ExecutionStatus | '');
                  setExecOffset(0);
                }}
              >
                {STATUS_OPTIONS.map((opt) => (
                  <option key={opt.label} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            {visibleExecutions.length === 0 ? (
              <EmptyState
                title="No Matching Executions"
                description="Execute a validated plan from the Assistant or Workflow Intelligence workspaces to inspect runs here."
              />
            ) : (
              <div className="ui-table-wrap">
                <table className="ui-table">
                  <thead>
                    <tr>
                      <th>Execution ID</th>
                      <th>Status</th>
                      <th>Steps</th>
                      <th>Created</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visibleExecutions.map((ex) => {
                      const isBad = ex.status === 'FAILED' || ex.status === 'BLOCKED';
                      const isGood = ex.status === 'COMPLETED';
                      return (
                        <tr
                          key={ex.id}
                          className={`ui-table__row--clickable ${
                            selectedDetail?.id === ex.id ? 'ui-table__row--selected' : ''
                          }`}
                          onClick={() => void inspectExecution(ex.id)}
                        >
                          <td className="mono">
                            <button
                              type="button"
                              className="ui-btn ui-btn--ghost mono"
                              onClick={(e) => {
                                e.stopPropagation();
                                void inspectExecution(ex.id);
                              }}
                            >
                              {ex.id.slice(0, 12)}
                            </button>
                          </td>
                          <td>
                            <span
                              className={`history-page__badge ${
                                isBad
                                  ? 'history-page__badge--danger'
                                  : isGood
                                    ? 'history-page__badge--accent'
                                    : ''
                              }`}
                            >
                              {ex.status}
                            </span>
                          </td>
                          <td className="mono">
                            {ex.completed_steps}/{ex.total_steps} ({ex.failed_steps} failed)
                          </td>
                          <td className="mono">{new Date(ex.created_at).toLocaleString()}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}

            <Pagination
              total={execTotal}
              limit={25}
              offset={execOffset}
              onPageChange={(next) => setExecOffset(next)}
            />
          </section>

          <section className="history-page__panel" aria-label="Execution details">
            {!selectedDetail ? (
              <EmptyState
                title="Select an Execution"
                description="Choose an automation run on the left to inspect step telemetry, audit logs, and recovery controls."
              />
            ) : (
              <>
                <div className="history-page__item-top">
                  <div>
                    <h3>Run {selectedDetail.id.slice(0, 8)}</h3>
                    <p className="history-page__hint mono">Plan: {selectedDetail.plan_id}</p>
                  </div>
                  <span className="history-page__badge">{selectedDetail.status}</span>
                </div>

                <div
                  className="history-page__progress-track"
                  role="progressbar"
                  aria-valuenow={
                    selectedDetail.total_steps > 0
                      ? Math.round(
                          ((selectedDetail.completed_steps +
                            selectedDetail.failed_steps +
                            selectedDetail.skipped_steps) /
                            selectedDetail.total_steps) *
                            100,
                        )
                      : 0
                  }
                  aria-valuemin={0}
                  aria-valuemax={100}
                >
                  <div
                    className="history-page__progress-fill"
                    style={{
                      width: `${
                        selectedDetail.total_steps > 0
                          ? Math.min(
                              100,
                              Math.round(
                                ((selectedDetail.completed_steps +
                                  selectedDetail.failed_steps +
                                  selectedDetail.skipped_steps) /
                                  selectedDetail.total_steps) *
                                  100,
                              ),
                            )
                          : 0
                      }%`,
                    }}
                  />
                </div>

                <div className="history-page__actions">
                  {(selectedDetail.status === 'READY' ||
                    selectedDetail.status === 'PAUSED' ||
                    selectedDetail.status === 'AWAITING_APPROVAL') && (
                    <button
                      type="button"
                      className="history-page__btn history-page__btn--primary"
                      disabled={isBusy}
                      onClick={() => void handleAction(selectedDetail.id, 'resume')}
                    >
                      Resume Run
                    </button>
                  )}
                  {(selectedDetail.status === 'FAILED' ||
                    selectedDetail.status === 'PARTIALLY_COMPLETED') && (
                    <button
                      type="button"
                      className="history-page__btn"
                      disabled={isBusy}
                      onClick={() => void handleAction(selectedDetail.id, 'retry')}
                    >
                      Retry Safe Failed Steps
                    </button>
                  )}
                  {!terminalStates.has(selectedDetail.status) && (
                    <button
                      type="button"
                      className="history-page__btn history-page__btn--danger"
                      disabled={isBusy}
                      onClick={() => void handleAction(selectedDetail.id, 'cancel')}
                    >
                      Cancel Run
                    </button>
                  )}
                  {terminalStates.has(selectedDetail.status) && (
                    <button
                      type="button"
                      className="history-page__btn history-page__btn--danger"
                      disabled={isBusy}
                      onClick={() => setDeleteTarget(selectedDetail)}
                    >
                      Delete Run
                    </button>
                  )}
                </div>

                <div className="history-page__table-wrap">
                  <table className="history-page__table">
                    <thead>
                      <tr>
                        <th>#</th>
                        <th>Tool</th>
                        <th>Status</th>
                        <th>Risk</th>
                        <th>Duration</th>
                        <th>Summary</th>
                      </tr>
                    </thead>
                    <tbody>
                      {selectedDetail.steps.map((step) => (
                        <tr key={step.id}>
                          <td className="mono">{step.sequence}</td>
                          <td className="mono">{step.tool_name}</td>
                          <td className="mono">{step.status}</td>
                          <td className="mono">{step.risk_level.toUpperCase()}</td>
                          <td className="mono">
                            {step.duration_ms !== null ? `${step.duration_ms}ms` : '-'}
                          </td>
                          <td>{step.error_message || step.result_summary || step.description}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                <h3>Step &amp; Security Audit Logs ({selectedLogs.length})</h3>
                <div className="history-page__list">
                  {selectedLogs.map((log) => (
                    <div key={log.id} className="history-page__item">
                      <div className="history-page__item-top">
                        <span className="mono">{log.event_type}</span>
                        <span className="history-page__badge">{log.level}</span>
                      </div>
                      <p className="history-page__hint">{log.message}</p>
                    </div>
                  ))}
                </div>
              </>
            )}
          </section>
        </div>
      )}

      {activeTab === 'tasks' && (
        <section className="history-page__panel">
          <h2>Persisted Automation Tasks</h2>
          {tasks.length === 0 ? (
            <EmptyState
              title="No Tasks Yet"
              description="Submitted automation executions automatically record ordered tasks here."
            />
          ) : (
            <div className="history-page__table-wrap">
              <table className="history-page__table">
                <thead>
                  <tr>
                    <th>Title</th>
                    <th>Status</th>
                    <th>Priority</th>
                    <th>Created</th>
                    <th>Error</th>
                  </tr>
                </thead>
                <tbody>
                  {tasks.map((task) => (
                    <tr key={task.id}>
                      <td>{task.title}</td>
                      <td className="mono">{task.status.toUpperCase()}</td>
                      <td className="mono">{task.priority}</td>
                      <td className="mono">{new Date(task.created_at).toLocaleString()}</td>
                      <td>{task.error_message ?? '-'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {activeTab === 'audit' && (
        <section className="history-page__panel">
          <h2>System &amp; Security Audit Trail</h2>
          {auditLogs.length === 0 ? (
            <EmptyState
              title="No Audit Logs Recorded"
              description="Tool authorizations, approvals, policy blocks, and executions emit sanitized logs here."
            />
          ) : (
            <div className="history-page__table-wrap">
              <table className="history-page__table">
                <thead>
                  <tr>
                    <th>Level</th>
                    <th>Event Type</th>
                    <th>Message</th>
                    <th>Timestamp</th>
                  </tr>
                </thead>
                <tbody>
                  {auditLogs.map((entry) => (
                    <tr key={entry.id}>
                      <td className="mono">{entry.level}</td>
                      <td className="mono">{entry.event_type}</td>
                      <td>{entry.message}</td>
                      <td className="mono">{new Date(entry.created_at).toLocaleString()}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      <ConfirmDialog
        open={deleteTarget !== null}
        title="Delete Execution Record"
        description={
          deleteTarget
            ? `Remove finished execution ${deleteTarget.id.slice(0, 8)} (${deleteTarget.status})? Historical security audit logs remain preserved.`
            : ''
        }
        confirmLabel="Delete Run"
        variant="danger"
        isSubmitting={isBusy}
        onConfirm={() => void handleConfirmDelete()}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  );
}
