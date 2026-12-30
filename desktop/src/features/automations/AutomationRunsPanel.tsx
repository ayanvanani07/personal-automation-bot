import { useCallback, useEffect, useMemo, useState } from 'react';

import { ApprovalDialog } from '@/components/ApprovalDialog/ApprovalDialog';
import { ConfirmDialog } from '@/components/ConfirmDialog/ConfirmDialog';
import { EmptyState } from '@/components/UI/EmptyState';
import { ErrorState } from '@/components/UI/ErrorState';
import { SearchBar } from '@/components/UI/SearchBar';
import { DetailPanelSkeleton, TableSkeleton } from '@/components/UI/Skeleton';
import { useToast } from '@/hooks/useToast';
import { apiClient } from '@/services/api/api-client';
import { ApiError } from '@/services/api/api-errors';
import { websocketClient } from '@/services/websocket/websocket-client';
import type {
  ApprovalItem,
  AutomationExecutionDetailItem,
  AutomationExecutionItem,
  ExecutionLogItem,
  ExecutionStatus,
  ReusableWorkflowItem,
} from '@/types/api';

import './AutomationRunsPanel.css';

const TERMINAL_STATUSES = new Set<ExecutionStatus>([
  'COMPLETED',
  'PARTIALLY_COMPLETED',
  'FAILED',
  'CANCELLED',
  'BLOCKED',
]);

const RETRYABLE_STATUSES = new Set<ExecutionStatus>([
  'FAILED',
  'PARTIALLY_COMPLETED',
  'CANCELLED',
  'BLOCKED',
]);

export function AutomationRunsPanel() {
  const { showToast } = useToast();
  const [executions, setExecutions] = useState<AutomationExecutionItem[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<AutomationExecutionDetailItem | null>(null);
  const [logs, setLogs] = useState<ExecutionLogItem[]>([]);
  const [workflows, setWorkflows] = useState<ReusableWorkflowItem[]>([]);

  const [statusFilter, setStatusFilter] = useState<'ALL' | ExecutionStatus>('ALL');
  const [searchQuery, setSearchQuery] = useState('');
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [isMutating, setIsMutating] = useState(false);

  const [pendingApproval, setPendingApproval] = useState<ApprovalItem | null>(null);
  const [isApprovalSubmitting, setIsApprovalSubmitting] = useState(false);
  const [confirmDeleteTarget, setConfirmDeleteTarget] =
    useState<AutomationExecutionItem | null>(null);
  const [confirmStartWorkflow, setConfirmStartWorkflow] = useState<ReusableWorkflowItem | null>(
    null,
  );

  const loadList = useCallback(async () => {
    setLoadError(null);
    try {
      const [execRes, wfOverview] = await Promise.all([
        apiClient.listExecutions({
          status: statusFilter === 'ALL' ? undefined : statusFilter,
          limit: 50,
          offset: 0,
        }),
        apiClient.getWorkflowIntelligenceOverview(),
      ]);
      setExecutions(execRes.items);
      setWorkflows(wfOverview.workflows.filter((w) => w.enabled));
      setSelectedId((prev) => {
        if (prev && execRes.items.some((e) => e.id === prev)) return prev;
        return execRes.items[0]?.id ?? null;
      });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Unable to load automation runs.';
      setLoadError(msg);
    } finally {
      setIsLoading(false);
    }
  }, [statusFilter]);

  const loadDetail = useCallback(async (executionId: string) => {
    try {
      const [execDetail, execLogs] = await Promise.all([
        apiClient.getExecution(executionId),
        apiClient.listExecutionLogs(executionId, 40, 0),
      ]);
      setDetail(execDetail);
      setLogs(execLogs.items);
    } catch {
      // Secondary panel refresh
    }
  }, []);

  useEffect(() => {
    void loadList();
  }, [loadList]);

  useEffect(() => {
    if (selectedId) {
      void loadDetail(selectedId);
    } else {
      setDetail(null);
      setLogs([]);
    }
  }, [selectedId, loadDetail]);

  useEffect(() => {
    return websocketClient.subscribe((event) => {
      if (event.event_type.startsWith('execution.') || event.event_type.startsWith('approval.')) {
        void loadList();
        if (selectedId) {
          void loadDetail(selectedId);
        }
      }
    });
  }, [loadList, loadDetail, selectedId]);

  const filteredExecutions = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return executions;
    return executions.filter(
      (item) =>
        item.id.toLowerCase().includes(q) ||
        item.status.toLowerCase().includes(q) ||
        (item.latest_event ?? '').toLowerCase().includes(q) ||
        (item.error_message ?? '').toLowerCase().includes(q),
    );
  }, [executions, searchQuery]);

  const handleRunWorkflow = async (wf: ReusableWorkflowItem) => {
    setIsMutating(true);
    try {
      const res = await apiClient.runReusableWorkflow(wf.id);
      setConfirmStartWorkflow(null);
      setSelectedId(res.execution_id);
      await loadList();
      showToast({
        title: 'Automation Launched',
        message: `${wf.name} queued with status ${res.status}.`,
        variant: 'default',
      });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Unable to start workflow.';
      showToast({ title: 'Start Failed', message: msg, variant: 'critical' });
    } finally {
      setIsMutating(false);
    }
  };

  const handleAction = async (
    action: 'resume' | 'cancel' | 'retry',
    executionId: string,
  ) => {
    setIsMutating(true);
    try {
      const updated =
        action === 'resume'
          ? await apiClient.resumeExecution(executionId)
          : action === 'cancel'
            ? await apiClient.cancelExecution(executionId, 'Cancelled from Automation Runs')
            : await apiClient.retryExecution(executionId);
      setDetail(updated);
      await loadList();
      await loadDetail(updated.id);
      showToast({
        title: `Execution ${action.toUpperCase()}`,
        message: `Run ${updated.id.slice(0, 8)} status: ${updated.status}`,
        variant: updated.status === 'FAILED' ? 'critical' : 'default',
      });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : `Failed to ${action} execution.`;
      showToast({ title: 'Operation Failed', message: msg, variant: 'critical' });
    } finally {
      setIsMutating(false);
    }
  };

  const handleDeleteExecution = async () => {
    if (!confirmDeleteTarget) return;
    setIsMutating(true);
    try {
      await apiClient.deleteExecution(confirmDeleteTarget.id);
      setConfirmDeleteTarget(null);
      await loadList();
      showToast({
        title: 'Execution Removed',
        message: 'Removed execution record while keeping security audit logs.',
        variant: 'default',
      });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Delete failed.';
      showToast({ title: 'Delete Failed', message: msg, variant: 'critical' });
    } finally {
      setIsMutating(false);
    }
  };

  const handleOpenApproval = async (approvalId: string) => {
    try {
      const item = await apiClient.getApproval(approvalId);
      setPendingApproval(item);
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Unable to load approval.';
      showToast({ title: 'Approval Error', message: msg, variant: 'critical' });
    }
  };

  const handleApprove = async (approvalId: string) => {
    if (isApprovalSubmitting) return;
    setIsApprovalSubmitting(true);
    try {
      await apiClient.approveRequest(approvalId);
      setPendingApproval(null);
      if (detail) {
        const updated = await apiClient.resumeExecution(detail.id);
        setDetail(updated);
      }
      await loadList();
      showToast({
        title: 'Approved & Resumed',
        message: 'Authorized step execution resumed.',
        variant: 'default',
      });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Approval resume failed.';
      showToast({ title: 'Approval Failed', message: msg, variant: 'critical' });
    } finally {
      setIsApprovalSubmitting(false);
    }
  };

  const handleReject = async (approvalId: string, reason?: string) => {
    if (isApprovalSubmitting) return;
    setIsApprovalSubmitting(true);
    try {
      await apiClient.rejectRequest(approvalId, reason);
      setPendingApproval(null);
      await loadList();
      if (detail) {
        await loadDetail(detail.id);
      }
    } finally {
      setIsApprovalSubmitting(false);
    }
  };

  const progressPct = detail && detail.total_steps > 0
    ? Math.round(((detail.completed_steps + detail.skipped_steps) / detail.total_steps) * 100)
    : 0;

  return (
    <section className="automations-page__panel runs-panel">
      <div className="automations-page__panel-header">
        <div>
          <h2>Automation Executions &amp; Workflows ({filteredExecutions.length})</h2>
          <p className="automations-page__hint">
            Launch saved automations, monitor progress, review logs, resume awaiting approvals, or
            retry failed runs.
          </p>
        </div>

        <button
          type="button"
          className="automations-page__btn"
          disabled={isLoading || isMutating}
          onClick={() => void loadList()}
        >
          {isLoading ? 'Loading...' : 'Refresh Runs'}
        </button>
      </div>

      {workflows.length > 0 && (
        <div className="runs-panel__workflows">
          <span className="automations-page__hint mono">Quick Launch Saved Automations:</span>
          {workflows.map((wf) => (
            <button
              key={wf.id}
              type="button"
              className="automations-page__btn automations-page__btn--primary"
              disabled={isMutating}
              onClick={() => setConfirmStartWorkflow(wf)}
            >
              Start: {wf.name}
            </button>
          ))}
        </div>
      )}

      <div className="runs-panel__toolbar">
        <SearchBar
          value={searchQuery}
          onChange={setSearchQuery}
          placeholder="Search runs by ID, status, or event..."
          ariaLabel="Search automation runs"
        />

        <select
          aria-label="Filter runs by execution status"
          className="automations-page__input"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value as 'ALL' | ExecutionStatus)}
        >
          <option value="ALL">All Statuses</option>
          <option value="RUNNING">Running</option>
          <option value="AWAITING_APPROVAL">Awaiting Approval</option>
          <option value="PAUSED">Paused</option>
          <option value="COMPLETED">Completed</option>
          <option value="PARTIALLY_COMPLETED">Partially Completed</option>
          <option value="FAILED">Failed</option>
          <option value="CANCELLED">Cancelled</option>
          <option value="BLOCKED">Blocked</option>
        </select>
      </div>

      {loadError && (
        <ErrorState
          title="Executions Load Failed"
          message={loadError}
          retryLabel="Reload Executions"
          onRetry={() => void loadList()}
        />
      )}

      {isLoading && executions.length === 0 ? (
        <div className="runs-panel__split">
          <TableSkeleton rows={5} />
          <DetailPanelSkeleton />
        </div>
      ) : filteredExecutions.length === 0 ? (
        <EmptyState
          title="No Matching Automation Executions"
          description="Use AI Assistant, Scheduler, or saved workflow templates above to start a validated execution."
        />
      ) : (
        <div className="runs-panel__split">
          <div className="ui-table-wrap">
            <table className="ui-table">
              <thead>
                <tr>
                  <th>Run</th>
                  <th>Status</th>
                  <th>Steps</th>
                  <th>Created</th>
                </tr>
              </thead>
              <tbody>
                {filteredExecutions.map((item) => {
                  const selected = item.id === detail?.id;
                  const isFailure = item.status === 'FAILED' || item.status === 'BLOCKED';
                  return (
                    <tr
                      key={item.id}
                      className={`ui-table__row--clickable ${
                        selected ? 'ui-table__row--selected' : ''
                      }`}
                      onClick={() => setSelectedId(item.id)}
                    >
                      <td className="mono">
                        <button
                          type="button"
                          className="ui-btn ui-btn--ghost mono"
                          onClick={(e) => {
                            e.stopPropagation();
                            setSelectedId(item.id);
                          }}
                        >
                          {item.id.slice(0, 8)}
                        </button>
                      </td>
                      <td>
                        <span
                          className={`runs-panel__badge mono ${
                            isFailure ? 'runs-panel__badge--critical' : ''
                          }`}
                        >
                          {item.status}
                        </span>
                      </td>
                      <td className="mono">
                        {item.completed_steps}/{item.total_steps}
                      </td>
                      <td className="mono">{new Date(item.created_at).toLocaleString()}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="runs-panel__detail">
            {!detail ? (
              <EmptyState
                title="Select a Run"
                description="Choose an automation execution to view step telemetry, logs, and lifecycle controls."
              />
            ) : (
              <>
                <div className="runs-panel__row-top">
                  <strong className="mono">Execution {detail.id}</strong>
                  <span className="runs-panel__badge mono">{detail.status}</span>
                </div>

                <div className="runs-panel__progress-track" aria-label="Execution progress">
                  <div
                    className="runs-panel__progress-fill"
                    style={{ width: `${progressPct}%` }}
                  />
                </div>
                <div className="runs-panel__meta mono">
                  <span>Progress: {progressPct}%</span>
                  <span>
                    Completed {detail.completed_steps} · Failed {detail.failed_steps} · Skipped{' '}
                    {detail.skipped_steps}
                  </span>
                </div>

                <div className="automations-page__controls">
                  {(detail.status === 'AWAITING_APPROVAL' || detail.status === 'PAUSED') && (
                    <button
                      type="button"
                      className="automations-page__btn automations-page__btn--primary"
                      disabled={isMutating}
                      onClick={() => void handleAction('resume', detail.id)}
                    >
                      Resume Run
                    </button>
                  )}

                  {!TERMINAL_STATUSES.has(detail.status) && (
                    <button
                      type="button"
                      className="automations-page__btn automations-page__btn--danger"
                      disabled={isMutating}
                      onClick={() => void handleAction('cancel', detail.id)}
                    >
                      Cancel Execution
                    </button>
                  )}

                  {RETRYABLE_STATUSES.has(detail.status) && (
                    <button
                      type="button"
                      className="automations-page__btn"
                      disabled={isMutating}
                      onClick={() => void handleAction('retry', detail.id)}
                    >
                      Retry Failed Steps
                    </button>
                  )}

                  {TERMINAL_STATUSES.has(detail.status) && (
                    <button
                      type="button"
                      className="automations-page__btn automations-page__btn--danger"
                      disabled={isMutating}
                      onClick={() => setConfirmDeleteTarget(detail)}
                    >
                      Delete Run Record
                    </button>
                  )}
                </div>

                {detail.steps.map((step) => (
                  <div key={step.id} className="runs-panel__step">
                    <div className="runs-panel__row-top">
                      <span className="mono">
                        {step.sequence}. {step.tool_name} ({step.step_id})
                      </span>
                      <span className="runs-panel__badge mono">{step.status}</span>
                    </div>
                    <span className="automations-page__hint">{step.description}</span>
                    {step.result_summary && (
                      <span className="runs-panel__meta mono">{step.result_summary}</span>
                    )}
                    {step.error_message && (
                      <span className="automations-page__error">{step.error_message}</span>
                    )}
                    {step.status === 'AWAITING_APPROVAL' && step.approval_id && (
                      <button
                        type="button"
                        className="automations-page__btn automations-page__btn--primary"
                        onClick={() => void handleOpenApproval(step.approval_id!)}
                      >
                        Review &amp; Approve Step
                      </button>
                    )}
                  </div>
                ))}

                <div>
                  <span className="automations-page__hint mono">
                    Execution Logs ({logs.length})
                  </span>
                  <pre className="runs-panel__logs mono">
                    {logs.length === 0
                      ? 'No logs emitted for this run yet.'
                      : logs
                          .map(
                            (l) =>
                              `[${new Date(l.created_at).toLocaleTimeString()}] ${l.level} ${l.event_type}: ${l.message}`,
                          )
                          .join('\n')}
                  </pre>
                </div>
              </>
            )}
          </div>
        </div>
      )}

      <ConfirmDialog
        open={confirmStartWorkflow !== null}
        title="Launch Saved Automation"
        description={
          confirmStartWorkflow
            ? `Start workflow "${confirmStartWorkflow.name}" via AutomationEngine? Any approval-required steps will pause for confirmation.`
            : ''
        }
        confirmLabel="Launch Automation"
        isSubmitting={isMutating}
        onConfirm={() => {
          if (confirmStartWorkflow) {
            void handleRunWorkflow(confirmStartWorkflow);
          }
        }}
        onCancel={() => setConfirmStartWorkflow(null)}
      />

      <ConfirmDialog
        open={confirmDeleteTarget !== null}
        title="Delete Execution Record"
        description="Remove this completed/failed execution record? Security audit logs remain preserved."
        confirmLabel="Delete Run"
        variant="danger"
        isSubmitting={isMutating}
        onConfirm={() => void handleDeleteExecution()}
        onCancel={() => setConfirmDeleteTarget(null)}
      />

      <ApprovalDialog
        approval={pendingApproval}
        isSubmitting={isApprovalSubmitting}
        onApprove={(id) => void handleApprove(id)}
        onReject={(id, reason) => void handleReject(id, reason)}
        onClose={() => setPendingApproval(null)}
      />
    </section>
  );
}
