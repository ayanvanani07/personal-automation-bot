import { useCallback, useEffect, useState, type FormEvent } from 'react';

import { ApprovalDialog } from '@/components/ApprovalDialog/ApprovalDialog';
import { EditScheduleModal } from '@/features/scheduler/EditScheduleModal';
import { ConfirmDialog } from '@/components/ConfirmDialog/ConfirmDialog';
import { LoadingScreen } from '@/components/LoadingScreen/LoadingScreen';
import { useToast } from '@/hooks/useToast';
import { apiClient } from '@/services/api/api-client';
import { ApiError } from '@/services/api/api-errors';
import { websocketClient } from '@/services/websocket/websocket-client';
import type {
  AIPlanItem,
  ApprovalItem,
  DSTResolutionPolicy,
  ScheduleAIProposalResponse,
  ScheduleApprovalPolicy,
  ScheduleExecutionItem,
  ScheduleItem,
  ScheduleMisfirePolicy,
  ScheduleNextRunResponse,
  ScheduleStatus,
  ScheduleSummaryStats,
  ScheduleTriggerType,
  ScheduleValidateResponse,
} from '@/types/api';

import './Scheduler.css';

type SchedulerTabId = 'schedules' | 'builder' | 'ai' | 'history';

interface PendingExecutionApproval {
  approval: ApprovalItem;
  executionId: string;
}

const COMMON_TIMEZONES = [
  'UTC',
  'America/New_York',
  'America/Los_Angeles',
  'Europe/London',
  'Europe/Berlin',
  'Asia/Kolkata',
  'Asia/Tokyo',
];

const STATUS_FILTER_OPTIONS: Array<{ label: string; value: ScheduleStatus | '' }> = [
  { label: 'All Statuses', value: '' },
  { label: 'ACTIVE', value: 'ACTIVE' },
  { label: 'PAUSED', value: 'PAUSED' },
  { label: 'DISABLED', value: 'DISABLED' },
  { label: 'COMPLETED', value: 'COMPLETED' },
  { label: 'FAILED', value: 'FAILED' },
  { label: 'CANCELLED', value: 'CANCELLED' },
];

export function Scheduler() {
  const { showToast } = useToast();
  const notify = useCallback(
    (title: string, variant: 'default' | 'critical' = 'default') => {
      showToast({ title, variant });
    },
    [showToast],
  );
  const [activeTab, setActiveTab] = useState<SchedulerTabId>('schedules');
  const [isLoading, setIsLoading] = useState(true);
  const [isBusy, setIsBusy] = useState(false);

  const [schedules, setSchedules] = useState<ScheduleItem[]>([]);
  const [summary, setSummary] = useState<ScheduleSummaryStats>({
    total_schedules: 0,
    active_schedules: 0,
    paused_schedules: 0,
    disabled_schedules: 0,
    failed_schedules: 0,
    completed_schedules: 0,
    cancelled_schedules: 0,
  });
  const [statusFilter, setStatusFilter] = useState<ScheduleStatus | ''>('');
  const [triggerFilter, setTriggerFilter] = useState<ScheduleTriggerType | ''>('');

  const [selectedSchedule, setSelectedSchedule] = useState<ScheduleItem | null>(null);
  const [selectedNextRuns, setSelectedNextRuns] = useState<ScheduleNextRunResponse | null>(null);
  const [selectedExecutions, setSelectedExecutions] = useState<ScheduleExecutionItem[]>([]);
  const [allExecutions, setAllExecutions] = useState<ScheduleExecutionItem[]>([]);
  const [eligiblePlans, setEligiblePlans] = useState<AIPlanItem[]>([]);

  // Builder state
  const [builderName, setBuilderName] = useState('');
  const [builderDescription, setBuilderDescription] = useState('');
  const [builderPlanId, setBuilderPlanId] = useState('');
  const [builderTriggerType, setBuilderTriggerType] = useState<ScheduleTriggerType>('cron');
  const [builderCronExpr, setBuilderCronExpr] = useState('0 9 * * 1-5');
  const [builderDateRunAt, setBuilderDateRunAt] = useState('');
  const [builderIntervalMinutes, setBuilderIntervalMinutes] = useState(15);
  const [builderTimezone, setBuilderTimezone] = useState('UTC');
  const [builderDstPolicy, setBuilderDstPolicy] = useState<DSTResolutionPolicy>('EARLIER');
  const [builderMisfirePolicy, setBuilderMisfirePolicy] = useState<ScheduleMisfirePolicy>('SKIP');
  const [builderGraceSeconds, setBuilderGraceSeconds] = useState(300);
  const [builderApprovalPolicy, setBuilderApprovalPolicy] =
    useState<ScheduleApprovalPolicy>('WAIT_FOR_APPROVAL');
  const [builderMaxRetries, setBuilderMaxRetries] = useState(0);
  const [builderBackoffSeconds, setBuilderBackoffSeconds] = useState(30);
  const [previewResult, setPreviewResult] = useState<ScheduleValidateResponse | null>(null);
  const [builderError, setBuilderError] = useState<string | null>(null);

  // AI natural-language scheduler state
  const [aiPrompt, setAiPrompt] = useState('');
  const [aiTimezone, setAiTimezone] = useState('UTC');
  const [aiProposal, setAiProposal] = useState<ScheduleAIProposalResponse | null>(null);
  const [aiError, setAiError] = useState<string | null>(null);

  // Dialogs
  const [confirmCancelTarget, setConfirmCancelTarget] = useState<ScheduleItem | null>(null);
  const [editTarget, setEditTarget] = useState<ScheduleItem | null>(null);
  const [confirmDeleteTarget, setConfirmDeleteTarget] = useState<ScheduleItem | null>(null);
  const [pendingApproval, setPendingApproval] = useState<PendingExecutionApproval | null>(null);
  const [isApprovalSubmitting, setIsApprovalSubmitting] = useState(false);

  const loadOverview = useCallback(async () => {
    try {
      const [schedRes, execRes, plansRes] = await Promise.all([
        apiClient.listSchedules({
          status: statusFilter || undefined,
          triggerType: triggerFilter || undefined,
          limit: 100,
          offset: 0,
        }),
        apiClient.listScheduleExecutions({ limit: 50, offset: 0 }),
        apiClient.listAIPlans(undefined, 50, 0),
      ]);
      setSchedules(schedRes.items);
      setSummary(schedRes.summary);
      setAllExecutions(execRes.items);

      const usablePlans = plansRes.items.filter(
        (plan) =>
          plan.is_validated &&
          plan.status !== 'blocked' &&
          plan.status !== 'validation_failed' &&
          plan.status !== 'cancelled',
      );
      setEligiblePlans(usablePlans);
      setBuilderPlanId((prev) => prev || usablePlans[0]?.id || '');
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to load scheduler state.';
      notify(msg, 'critical');
    } finally {
      setIsLoading(false);
    }
  }, [statusFilter, triggerFilter, notify]);

  const loadScheduleDetail = useCallback(async (schedule: ScheduleItem) => {
    setSelectedSchedule(schedule);
    try {
      const [nextRes, execRes] = await Promise.all([
        apiClient.getScheduleNextRun(schedule.id, 5),
        apiClient.listScheduleExecutions({ scheduleId: schedule.id, limit: 25, offset: 0 }),
      ]);
      setSelectedNextRuns(nextRes);
      setSelectedExecutions(execRes.items);
    } catch {
      setSelectedNextRuns(null);
      setSelectedExecutions([]);
    }
  }, []);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  useEffect(() => {
    const unsubscribe = websocketClient.subscribe((event) => {
      if (event.event_type.startsWith('schedule.') || event.event_type.startsWith('execution.')) {
        void loadOverview();
        if (selectedSchedule) {
          void loadScheduleDetail(selectedSchedule);
        }
      }
    });
    return unsubscribe;
  }, [loadOverview, loadScheduleDetail, selectedSchedule]);

  const buildTriggerConfiguration = (): Record<string, unknown> => {
    if (builderTriggerType === 'date') {
      return { run_at: builderDateRunAt.trim() };
    }
    if (builderTriggerType === 'interval') {
      return {
        seconds: 0,
        minutes: Number(builderIntervalMinutes) || 15,
        hours: 0,
        days: 0,
      };
    }
    return { cron_expression: builderCronExpr.trim() };
  };

  const handleValidatePreview = async () => {
    setBuilderError(null);
    setIsBusy(true);
    try {
      const res = await apiClient.validateSchedule({
        trigger_type: builderTriggerType,
        trigger_configuration: buildTriggerConfiguration(),
        timezone: builderTimezone.trim(),
        dst_policy: builderDstPolicy,
        preview_count: 5,
        plan_id: builderPlanId.trim() || null,
      });
      setPreviewResult(res);
      notify('Schedule trigger validated.');
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Validation failed.';
      setBuilderError(msg);
      setPreviewResult(null);
    } finally {
      setIsBusy(false);
    }
  };

  const handleCreateSchedule = async (event: FormEvent) => {
    event.preventDefault();
    setBuilderError(null);
    if (!builderPlanId.trim()) {
      setBuilderError('Select or enter an eligible validated AIPlan ID first.');
      return;
    }
    setIsBusy(true);
    try {
      const created = await apiClient.createSchedule({
        name: builderName.trim(),
        description: builderDescription.trim() || null,
        plan_id: builderPlanId.trim(),
        trigger_type: builderTriggerType,
        trigger_configuration: buildTriggerConfiguration(),
        timezone: builderTimezone.trim(),
        dst_policy: builderDstPolicy,
        misfire_policy: builderMisfirePolicy,
        grace_period_seconds: Number(builderGraceSeconds),
        approval_policy: builderApprovalPolicy,
        max_retries: Number(builderMaxRetries),
        retry_backoff_seconds: Number(builderBackoffSeconds),
      });
      notify(`Created schedule "${created.name}".`);
      setBuilderName('');
      setBuilderDescription('');
      setPreviewResult(null);
      setActiveTab('schedules');
      await loadOverview();
      await loadScheduleDetail(created);
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to create schedule.';
      setBuilderError(msg);
    } finally {
      setIsBusy(false);
    }
  };

  const handleLifecycleAction = async (
    schedule: ScheduleItem,
    action: 'pause' | 'resume' | 'enable' | 'disable' | 'trigger',
  ) => {
    setIsBusy(true);
    try {
      if (action === 'pause') {
        const updated = await apiClient.pauseSchedule(schedule.id);
        await loadScheduleDetail(updated);
        notify(`Paused "${schedule.name}".`);
      } else if (action === 'resume') {
        const updated = await apiClient.resumeSchedule(schedule.id);
        await loadScheduleDetail(updated);
        notify(`Resumed "${schedule.name}".`);
      } else if (action === 'enable') {
        const updated = await apiClient.enableSchedule(schedule.id);
        await loadScheduleDetail(updated);
        notify(`Enabled "${schedule.name}".`);
      } else if (action === 'disable') {
        const updated = await apiClient.disableSchedule(schedule.id);
        await loadScheduleDetail(updated);
        notify(`Disabled "${schedule.name}".`);
      } else {
        const runRes = await apiClient.triggerScheduleNow(schedule.id);
        notify(`Triggered "${schedule.name}" (${runRes.execution_status}).`);
        await loadScheduleDetail(schedule);
      }
      await loadOverview();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : `Failed to ${action} schedule.`;
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  const handleConfirmCancel = async () => {
    if (!confirmCancelTarget) {
      return;
    }
    setIsBusy(true);
    try {
      const updated = await apiClient.cancelSchedule(confirmCancelTarget.id);
      notify(`Cancelled "${updated.name}".`);
      setConfirmCancelTarget(null);
      await loadOverview();
      await loadScheduleDetail(updated);
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to cancel schedule.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!confirmDeleteTarget) {
      return;
    }
    setIsBusy(true);
    try {
      const res = await apiClient.deleteSchedule(confirmDeleteTarget.id);
      notify(
        `Deleted "${res.name}" (${res.preserved_executions} history record(s) preserved).`,
      );
      if (selectedSchedule?.id === confirmDeleteTarget.id) {
        setSelectedSchedule(null);
        setSelectedNextRuns(null);
        setSelectedExecutions([]);
      }
      setConfirmDeleteTarget(null);
      await loadOverview();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to delete schedule.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  const handleProposeFromAI = async (event: FormEvent) => {
    event.preventDefault();
    setAiError(null);
    setAiProposal(null);
    setIsBusy(true);
    try {
      const res = await apiClient.proposeSchedule({
        message: aiPrompt.trim(),
        timezone: aiTimezone.trim(),
      });
      setAiProposal(res);
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'AI schedule proposal failed.';
      setAiError(msg);
    } finally {
      setIsBusy(false);
    }
  };

  const handleConfirmProposal = async () => {
    if (!aiProposal?.draft || !aiProposal.validated_plan) {
      return;
    }
    setIsBusy(true);
    setAiError(null);
    try {
      const created = await apiClient.confirmScheduleProposal({
        confirmed: true,
        name: aiProposal.draft.name,
        description: aiProposal.draft.description,
        plan_id: aiProposal.validated_plan.id,
        trigger_type: aiProposal.draft.trigger_type,
        trigger_configuration: aiProposal.draft.trigger_configuration,
        timezone: aiProposal.draft.timezone,
        dst_policy: aiProposal.draft.dst_policy,
        misfire_policy: aiProposal.draft.misfire_policy,
        grace_period_seconds: 300,
        approval_policy: aiProposal.draft.approval_policy,
        max_retries: 0,
        retry_backoff_seconds: 30,
      });
      notify(`Confirmed & created schedule "${created.name}".`);
      setAiProposal(null);
      setAiPrompt('');
      setActiveTab('schedules');
      await loadOverview();
      await loadScheduleDetail(created);
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to confirm schedule.';
      setAiError(msg);
    } finally {
      setIsBusy(false);
    }
  };

  const handleOpenPendingApproval = async (execItem: ScheduleExecutionItem) => {
    if (!execItem.execution_id) {
      return;
    }
    setIsBusy(true);
    try {
      const [detail, pendingList] = await Promise.all([
        apiClient.getExecution(execItem.execution_id),
        apiClient.listApprovals('pending', 50, 0),
      ]);
      const match = detail.task_id
        ? pendingList.items.find((a) => a.task_id === detail.task_id)
        : undefined;
      if (!match) {
        notify(
          'No pending approval found (it may have expired or already been decided).',
          'critical',
        );
        await loadOverview();
        return;
      }
      setPendingApproval({ approval: match, executionId: execItem.execution_id });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Could not inspect approval.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  const handleApproveExecution = async (approvalId: string) => {
    if (!pendingApproval) {
      return;
    }
    setIsApprovalSubmitting(true);
    try {
      await apiClient.approveRequest(approvalId);
      await apiClient.resumeExecution(pendingApproval.executionId);
      setPendingApproval(null);
      notify('Approved & resumed scheduled execution.');
      await loadOverview();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Approval resume failed.';
      notify(msg, 'critical');
    } finally {
      setIsApprovalSubmitting(false);
    }
  };

  const handleRejectExecution = async (approvalId: string, reason?: string) => {
    if (!pendingApproval) {
      return;
    }
    setIsApprovalSubmitting(true);
    try {
      await apiClient.rejectRequest(approvalId, reason);
      setPendingApproval(null);
      notify('Rejected scheduled execution approval.');
      await loadOverview();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to reject approval.';
      notify(msg, 'critical');
    } finally {
      setIsApprovalSubmitting(false);
    }
  };

  const handleTriggerDueNow = async () => {
    setIsBusy(true);
    try {
      const res = await apiClient.triggerDueSchedules();
      notify(`Evaluated due schedules (${res.length} execution record(s)).`);
      await loadOverview();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed evaluating due schedules.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  if (isLoading) {
    return <LoadingScreen message="Loading scheduler workspace..." />;
  }

  return (
    <div className="scheduler-page">
      <section className="scheduler-page__kpis" aria-label="Scheduler summary counts">
        <div className="scheduler-page__kpi-card">
          <span className="scheduler-page__kpi-label">Total</span>
          <span className="scheduler-page__kpi-value">{summary.total_schedules}</span>
        </div>
        <div className="scheduler-page__kpi-card">
          <span className="scheduler-page__kpi-label">Active</span>
          <span className="scheduler-page__kpi-value">{summary.active_schedules}</span>
        </div>
        <div className="scheduler-page__kpi-card">
          <span className="scheduler-page__kpi-label">Paused</span>
          <span className="scheduler-page__kpi-value">{summary.paused_schedules}</span>
        </div>
        <div className="scheduler-page__kpi-card">
          <span className="scheduler-page__kpi-label">Disabled</span>
          <span className="scheduler-page__kpi-value">{summary.disabled_schedules}</span>
        </div>
        <div className="scheduler-page__kpi-card">
          <span className="scheduler-page__kpi-label">Cancelled</span>
          <span className="scheduler-page__kpi-value">{summary.cancelled_schedules}</span>
        </div>
        <div className="scheduler-page__kpi-card">
          <span className="scheduler-page__kpi-label">Completed</span>
          <span className="scheduler-page__kpi-value">{summary.completed_schedules}</span>
        </div>
        <div className="scheduler-page__kpi-card">
          <span className="scheduler-page__kpi-label">Failed</span>
          <span className="scheduler-page__kpi-value">{summary.failed_schedules}</span>
        </div>
      </section>

      <div className="scheduler-page__toolbar">
        <div className="scheduler-page__tabs" role="tablist" aria-label="Scheduler views">
          {(
            [
              { id: 'schedules', label: 'Schedules & Upcoming' },
              { id: 'builder', label: 'Schedule Builder' },
              { id: 'ai', label: 'AI Schedule Assistant' },
              { id: 'history', label: 'Execution History' },
            ] as const
          ).map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={activeTab === tab.id}
              className={`scheduler-page__tab ${
                activeTab === tab.id ? 'scheduler-page__tab--active' : ''
              }`}
              onClick={() => setActiveTab(tab.id)}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <div className="scheduler-page__btn-group">
          <button
            type="button"
            className="scheduler-page__btn"
            disabled={isBusy}
            onClick={() => void handleTriggerDueNow()}
          >
            Evaluate Due Now
          </button>
          <button
            type="button"
            className="scheduler-page__btn"
            disabled={isBusy}
            onClick={() => void loadOverview()}
          >
            Refresh
          </button>
        </div>
      </div>

      {activeTab === 'schedules' && (
        <>
          <section className="scheduler-page__panel">
            <div className="scheduler-page__panel-header">
              <div>
                <h2>Managed Schedules</h2>
                <p className="scheduler-page__hint">
                  All scheduled runs execute through AutomationEngine &amp; ToolRegistry security
                  enforcement.
                </p>
              </div>
              <div className="scheduler-page__filters">
                <select
                  aria-label="Filter by status"
                  className="scheduler-page__select"
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value as ScheduleStatus | '')}
                >
                  {STATUS_FILTER_OPTIONS.map((opt) => (
                    <option key={opt.label} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="Filter by trigger type"
                  className="scheduler-page__select"
                  value={triggerFilter}
                  onChange={(e) => setTriggerFilter(e.target.value as ScheduleTriggerType | '')}
                >
                  <option value="">All Trigger Types</option>
                  <option value="cron">Cron</option>
                  <option value="interval">Interval</option>
                  <option value="date">One-Time</option>
                </select>
              </div>
            </div>

            {schedules.length === 0 ? (
              <div className="scheduler-page__empty">
                No schedules found. Use Schedule Builder or AI Schedule Assistant to create one.
              </div>
            ) : (
              <div className="scheduler-page__list">
                {schedules.map((sched) => {
                  const isSelected = selectedSchedule?.id === sched.id;
                  const canPause = sched.status === 'ACTIVE';
                  const canResume = sched.status === 'PAUSED';
                  const canEnable = sched.status === 'DISABLED';
                  const canDisable = sched.status === 'ACTIVE' || sched.status === 'PAUSED';
                  const canCancel =
                    sched.status === 'ACTIVE' ||
                    sched.status === 'PAUSED' ||
                    sched.status === 'DISABLED';

                  return (
                    <article
                      key={sched.id}
                      className={`scheduler-page__card ${
                        isSelected ? 'scheduler-page__card--selected' : ''
                      }`}
                    >
                      <div className="scheduler-page__card-top">
                        <div>
                          <h3 className="scheduler-page__card-title">{sched.name}</h3>
                          {sched.description && (
                            <p className="scheduler-page__hint">{sched.description}</p>
                          )}
                        </div>
                        <div className="scheduler-page__badges">
                          <span className="scheduler-page__badge">{sched.trigger_type}</span>
                          <span className="scheduler-page__badge">{sched.timezone}</span>
                          {sched.requires_approval && (
                            <span className="scheduler-page__badge scheduler-page__badge--accent">
                              Approval Gated ({sched.approval_policy})
                            </span>
                          )}
                          <span
                            className={`scheduler-page__badge ${
                              sched.status === 'FAILED'
                                ? 'scheduler-page__badge--danger'
                                : sched.status === 'ACTIVE'
                                  ? 'scheduler-page__badge--accent'
                                  : ''
                            }`}
                          >
                            {sched.status}
                          </span>
                        </div>
                      </div>

                      <div className="scheduler-page__meta-grid mono">
                        <span>Next Local: {sched.next_run_local ?? 'None'}</span>
                        <span>Next UTC: {sched.next_run_at ?? 'None'}</span>
                        <span>Misfire: {sched.misfire_policy}</span>
                        <span>DST: {sched.dst_policy}</span>
                        <span>Retries: {sched.max_retries}</span>
                        <span>Trigger: {JSON.stringify(sched.trigger_configuration)}</span>
                      </div>

                      {sched.last_error && (
                        <div className="scheduler-page__banner scheduler-page__banner--danger">
                          Last Error: {sched.last_error}
                        </div>
                      )}

                      <div className="scheduler-page__actions">
                        <button
                          type="button"
                          className="scheduler-page__btn"
                          onClick={() => void loadScheduleDetail(sched)}
                        >
                          Inspect Runs &amp; History
                        </button>
                        {canPause && (
                          <button
                            type="button"
                            className="scheduler-page__btn"
                            disabled={isBusy}
                            onClick={() => void handleLifecycleAction(sched, 'pause')}
                          >
                            Pause
                          </button>
                        )}
                        {canResume && (
                          <button
                            type="button"
                            className="scheduler-page__btn scheduler-page__btn--primary"
                            disabled={isBusy}
                            onClick={() => void handleLifecycleAction(sched, 'resume')}
                          >
                            Resume
                          </button>
                        )}
                        {canEnable && (
                          <button
                            type="button"
                            className="scheduler-page__btn scheduler-page__btn--primary"
                            disabled={isBusy}
                            onClick={() => void handleLifecycleAction(sched, 'enable')}
                          >
                            Enable
                          </button>
                        )}
                        {canDisable && (
                          <button
                            type="button"
                            className="scheduler-page__btn"
                            disabled={isBusy}
                            onClick={() => void handleLifecycleAction(sched, 'disable')}
                          >
                            Disable
                          </button>
                        )}
                        {sched.status === 'ACTIVE' && (
                          <button
                            type="button"
                            className="scheduler-page__btn"
                            disabled={isBusy}
                            onClick={() => void handleLifecycleAction(sched, 'trigger')}
                          >
                            Run Now
                          </button>
                        )}
                        {canCancel && (
                          <button
                            type="button"
                            className="scheduler-page__btn"
                            disabled={isBusy}
                            onClick={() => setConfirmCancelTarget(sched)}
                          >
                            Cancel
                          </button>
                        )}
                        <button
                          type="button"
                          className="scheduler-page__btn"
                          disabled={isBusy || sched.status === 'CANCELLED'}
                          onClick={() => setEditTarget(sched)}
                        >
                          Edit
                        </button>
                        <button
                          type="button"
                          className="scheduler-page__btn scheduler-page__btn--danger"
                          disabled={isBusy}
                          onClick={() => setConfirmDeleteTarget(sched)}
                        >
                          Delete
                        </button>
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
          </section>

          {selectedSchedule && (
            <section className="scheduler-page__panel">
              <div className="scheduler-page__panel-header">
                <div>
                  <h3>Schedule Inspector: {selectedSchedule.name}</h3>
                  <p className="scheduler-page__hint mono">ID: {selectedSchedule.id}</p>
                </div>
                <button
                  type="button"
                  className="scheduler-page__btn"
                  onClick={() => setSelectedSchedule(null)}
                >
                  Close Inspector
                </button>
              </div>

              {selectedNextRuns && (
                <>
                  <h4>Upcoming Occurrences ({selectedNextRuns.timezone})</h4>
                  {selectedNextRuns.upcoming_runs.length === 0 ? (
                    <div className="scheduler-page__banner">No upcoming future occurrences.</div>
                  ) : (
                    <ul className="scheduler-page__upcoming-list">
                      {selectedNextRuns.upcoming_runs.map((run) => (
                        <li key={run.utc_time} className="scheduler-page__upcoming-item">
                          <span>Local: {run.local_time}</span>
                          <span>UTC: {run.utc_time}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </>
              )}

              <h4>Recent Executions</h4>
              {selectedExecutions.length === 0 ? (
                <div className="scheduler-page__banner">No recorded occurrences yet.</div>
              ) : (
                <div className="scheduler-page__table-wrap">
                  <table className="scheduler-page__table">
                    <thead>
                      <tr>
                        <th>Scheduled (UTC)</th>
                        <th>Status</th>
                        <th>Retries</th>
                        <th>Summary / Error</th>
                      </tr>
                    </thead>
                    <tbody>
                      {selectedExecutions.map((item) => (
                        <tr key={item.id}>
                          <td className="mono">{item.scheduled_time}</td>
                          <td className="mono">{item.execution_status}</td>
                          <td className="mono">{item.retry_count}</td>
                          <td>{item.error_information || item.result_summary || '-'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          )}
        </>
      )}

      {activeTab === 'builder' && (
        <section className="scheduler-page__panel">
          <div className="scheduler-page__panel-header">
            <div>
              <h2>Create Automation Schedule</h2>
              <p className="scheduler-page__hint">
                Bind a validated AIPlan to a timezone-aware one-time, interval, or cron schedule.
              </p>
            </div>
          </div>

          <form onSubmit={(e) => void handleCreateSchedule(e)} className="scheduler-page__list">
            <div className="scheduler-page__grid">
              <div className="scheduler-page__field">
                <label htmlFor="sched-name">Schedule Name</label>
                <input
                  id="sched-name"
                  required
                  className="scheduler-page__input"
                  value={builderName}
                  onChange={(e) => setBuilderName(e.target.value)}
                  placeholder="Daily Workspace System Check"
                />
              </div>

              <div className="scheduler-page__field">
                <label htmlFor="sched-plan">Validated AIPlan</label>
                <select
                  id="sched-plan"
                  className="scheduler-page__select"
                  value={builderPlanId}
                  onChange={(e) => setBuilderPlanId(e.target.value)}
                >
                  <option value="">-- Select Validated Plan --</option>
                  {eligiblePlans.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.summary} ({p.status})
                    </option>
                  ))}
                </select>
              </div>

              <div className="scheduler-page__field">
                <label htmlFor="sched-plan-id-raw">Or Plan UUID</label>
                <input
                  id="sched-plan-id-raw"
                  className="scheduler-page__input mono"
                  value={builderPlanId}
                  onChange={(e) => setBuilderPlanId(e.target.value)}
                  placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
                />
              </div>
            </div>

            <div className="scheduler-page__field">
              <label htmlFor="sched-desc">Description</label>
              <input
                id="sched-desc"
                className="scheduler-page__input"
                value={builderDescription}
                onChange={(e) => setBuilderDescription(e.target.value)}
                placeholder="Optional operational description"
              />
            </div>

            <div className="scheduler-page__grid">
              <div className="scheduler-page__field">
                <label htmlFor="sched-type">Schedule Type</label>
                <select
                  id="sched-type"
                  className="scheduler-page__select"
                  value={builderTriggerType}
                  onChange={(e) => setBuilderTriggerType(e.target.value as ScheduleTriggerType)}
                >
                  <option value="cron">Cron (Recurring)</option>
                  <option value="interval">Interval</option>
                  <option value="date">One-Time Date/Time</option>
                </select>
              </div>

              {builderTriggerType === 'cron' && (
                <div className="scheduler-page__field">
                  <label htmlFor="sched-cron">Cron Expression (min hr dom mon dow)</label>
                  <input
                    id="sched-cron"
                    className="scheduler-page__input mono"
                    value={builderCronExpr}
                    onChange={(e) => setBuilderCronExpr(e.target.value)}
                    placeholder="0 9 * * 1-5"
                  />
                </div>
              )}

              {builderTriggerType === 'interval' && (
                <div className="scheduler-page__field">
                  <label htmlFor="sched-interval-mins">Interval Minutes (&gt;= 1)</label>
                  <input
                    id="sched-interval-mins"
                    type="number"
                    min={1}
                    max={525600}
                    className="scheduler-page__input mono"
                    value={builderIntervalMinutes}
                    onChange={(e) => setBuilderIntervalMinutes(Number(e.target.value))}
                  />
                </div>
              )}

              {builderTriggerType === 'date' && (
                <div className="scheduler-page__field">
                  <label htmlFor="sched-run-at">One-Time Run Timestamp (ISO-8601)</label>
                  <input
                    id="sched-run-at"
                    className="scheduler-page__input mono"
                    value={builderDateRunAt}
                    onChange={(e) => setBuilderDateRunAt(e.target.value)}
                    placeholder="2027-01-15T09:00:00"
                  />
                </div>
              )}

              <div className="scheduler-page__field">
                <label htmlFor="sched-tz">IANA Timezone</label>
                <input
                  id="sched-tz"
                  list="iana-timezones"
                  className="scheduler-page__input mono"
                  value={builderTimezone}
                  onChange={(e) => setBuilderTimezone(e.target.value)}
                />
                <datalist id="iana-timezones">
                  {COMMON_TIMEZONES.map((tz) => (
                    <option key={tz} value={tz} />
                  ))}
                </datalist>
              </div>
            </div>

            <div className="scheduler-page__grid">
              <div className="scheduler-page__field">
                <label htmlFor="sched-dst">DST Resolution Policy</label>
                <select
                  id="sched-dst"
                  className="scheduler-page__select"
                  value={builderDstPolicy}
                  onChange={(e) => setBuilderDstPolicy(e.target.value as DSTResolutionPolicy)}
                >
                  <option value="EARLIER">EARLIER (default)</option>
                  <option value="LATER">LATER</option>
                  <option value="SKIP">SKIP</option>
                  <option value="RAISE">RAISE</option>
                </select>
              </div>

              <div className="scheduler-page__field">
                <label htmlFor="sched-misfire">Misfire Policy</label>
                <select
                  id="sched-misfire"
                  className="scheduler-page__select"
                  value={builderMisfirePolicy}
                  onChange={(e) =>
                    setBuilderMisfirePolicy(e.target.value as ScheduleMisfirePolicy)
                  }
                >
                  <option value="SKIP">SKIP</option>
                  <option value="RUN_ONCE_AFTER_RESTART">RUN_ONCE_AFTER_RESTART</option>
                  <option value="RUN_IF_WITHIN_GRACE_PERIOD">RUN_IF_WITHIN_GRACE_PERIOD</option>
                </select>
              </div>

              <div className="scheduler-page__field">
                <label htmlFor="sched-grace">Grace Period (seconds)</label>
                <input
                  id="sched-grace"
                  type="number"
                  min={0}
                  max={86400}
                  className="scheduler-page__input mono"
                  value={builderGraceSeconds}
                  onChange={(e) => setBuilderGraceSeconds(Number(e.target.value))}
                />
              </div>

              <div className="scheduler-page__field">
                <label htmlFor="sched-approval">Approval Policy</label>
                <select
                  id="sched-approval"
                  className="scheduler-page__select"
                  value={builderApprovalPolicy}
                  onChange={(e) =>
                    setBuilderApprovalPolicy(e.target.value as ScheduleApprovalPolicy)
                  }
                >
                  <option value="WAIT_FOR_APPROVAL">WAIT_FOR_APPROVAL (Default)</option>
                  <option value="SKIP_IF_APPROVAL_REQUIRED">SKIP_IF_APPROVAL_REQUIRED</option>
                </select>
              </div>

              <div className="scheduler-page__field">
                <label htmlFor="sched-retries">Max Retries (0-5, Safe Only)</label>
                <input
                  id="sched-retries"
                  type="number"
                  min={0}
                  max={5}
                  className="scheduler-page__input mono"
                  value={builderMaxRetries}
                  onChange={(e) => setBuilderMaxRetries(Number(e.target.value))}
                />
              </div>

              <div className="scheduler-page__field">
                <label htmlFor="sched-backoff">Retry Base Backoff (seconds)</label>
                <input
                  id="sched-backoff"
                  type="number"
                  min={5}
                  max={3600}
                  className="scheduler-page__input mono"
                  value={builderBackoffSeconds}
                  onChange={(e) => setBuilderBackoffSeconds(Number(e.target.value))}
                />
              </div>
            </div>

            {builderError && (
              <div className="scheduler-page__banner scheduler-page__banner--danger">
                {builderError}
              </div>
            )}

            <div className="scheduler-page__btn-group">
              <button
                type="button"
                className="scheduler-page__btn"
                disabled={isBusy}
                onClick={() => void handleValidatePreview()}
              >
                Validate &amp; Preview Next 5 Runs
              </button>
              <button
                type="submit"
                className="scheduler-page__btn scheduler-page__btn--primary"
                disabled={isBusy}
              >
                Create Schedule
              </button>
            </div>
          </form>

          {previewResult && (
            <div className="scheduler-page__list">
              <div className="scheduler-page__banner">
                Trigger Valid ({previewResult.trigger_type}, {previewResult.timezone}).{' '}
                {previewResult.requires_approval
                  ? 'Linked plan requires approval per occurrence.'
                  : 'No approval blockers detected.'}
              </div>
              {previewResult.warnings.map((warn) => (
                <div key={warn} className="scheduler-page__banner scheduler-page__banner--danger">
                  {warn}
                </div>
              ))}
              <ul className="scheduler-page__upcoming-list">
                {previewResult.upcoming_runs.map((run) => (
                  <li key={run.utc_time} className="scheduler-page__upcoming-item">
                    <span>Local: {run.local_time}</span>
                    <span>UTC: {run.utc_time}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>
      )}

      {activeTab === 'ai' && (
        <section className="scheduler-page__panel">
          <div className="scheduler-page__panel-header">
            <div>
              <h2>AI Natural-Language Schedule Assistant</h2>
              <p className="scheduler-page__hint">
                Uses your active free-tier AI provider (Ollama default) to propose a validated
                schedule draft. Nothing is saved or activated until you explicitly confirm.
              </p>
            </div>
          </div>

          <form onSubmit={(e) => void handleProposeFromAI(e)} className="scheduler-page__list">
            <div className="scheduler-page__field">
              <label htmlFor="ai-sched-prompt">Instruction &amp; Cadence</label>
              <textarea
                id="ai-sched-prompt"
                required
                className="scheduler-page__textarea"
                value={aiPrompt}
                onChange={(e) => setAiPrompt(e.target.value)}
                placeholder="Check system information every weekday at 9 AM"
              />
            </div>

            <div className="scheduler-page__grid">
              <div className="scheduler-page__field">
                <label htmlFor="ai-sched-tz">Target Timezone (IANA)</label>
                <input
                  id="ai-sched-tz"
                  list="iana-timezones"
                  className="scheduler-page__input mono"
                  value={aiTimezone}
                  onChange={(e) => setAiTimezone(e.target.value)}
                />
              </div>
            </div>

            {aiError && (
              <div className="scheduler-page__banner scheduler-page__banner--danger">{aiError}</div>
            )}

            <div className="scheduler-page__btn-group">
              <button
                type="submit"
                className="scheduler-page__btn scheduler-page__btn--primary"
                disabled={isBusy || !aiPrompt.trim()}
              >
                {isBusy ? 'Generating Proposal...' : 'Propose Schedule (Preview Only)'}
              </button>
            </div>
          </form>

          {aiProposal && (
            <div className="scheduler-page__list">
              <div className="scheduler-page__banner">
                Proposal Only (not persisted yet) — Provider: {aiProposal.provider_id}
                {aiProposal.model_id ? ` (${aiProposal.model_id})` : ''}
              </div>

              {aiProposal.requires_clarification && aiProposal.clarification_question && (
                <div className="scheduler-page__banner">
                  Clarification needed: {aiProposal.clarification_question}
                </div>
              )}

              {aiProposal.warnings.map((w) => (
                <div key={w} className="scheduler-page__banner scheduler-page__banner--danger">
                  {w}
                </div>
              ))}

              {aiProposal.draft && aiProposal.validated_plan && !aiProposal.requires_clarification && (
                <div className="scheduler-page__card">
                  <div className="scheduler-page__card-top">
                    <h3 className="scheduler-page__card-title">{aiProposal.draft.name}</h3>
                    <span className="scheduler-page__badge">{aiProposal.draft.trigger_type}</span>
                  </div>
                  <p className="scheduler-page__hint">{aiProposal.draft.description}</p>
                  <div className="scheduler-page__meta-grid mono">
                    <span>Trigger: {JSON.stringify(aiProposal.draft.trigger_configuration)}</span>
                    <span>Timezone: {aiProposal.draft.timezone}</span>
                    <span>Plan Steps: {aiProposal.validated_plan.steps.length}</span>
                    <span>Approval Policy: {aiProposal.draft.approval_policy}</span>
                  </div>
                  {aiProposal.upcoming_runs.length > 0 && (
                    <ul className="scheduler-page__upcoming-list">
                      {aiProposal.upcoming_runs.map((run) => (
                        <li key={run.utc_time} className="scheduler-page__upcoming-item">
                          <span>Local: {run.local_time}</span>
                          <span>UTC: {run.utc_time}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                  <div className="scheduler-page__btn-group">
                    <button
                      type="button"
                      className="scheduler-page__btn scheduler-page__btn--primary"
                      disabled={isBusy || !aiProposal.validated_plan.is_validated}
                      onClick={() => void handleConfirmProposal()}
                    >
                      Confirm &amp; Create Schedule
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
        </section>
      )}

      {activeTab === 'history' && (
        <section className="scheduler-page__panel">
          <div className="scheduler-page__panel-header">
            <div>
              <h2>Execution History &amp; Approvals</h2>
              <p className="scheduler-page__hint">
                Persistent occurrence history is retained even after schedules are cancelled or
                deleted.
              </p>
            </div>
          </div>

          {allExecutions.length === 0 ? (
            <div className="scheduler-page__empty">No scheduled execution history recorded yet.</div>
          ) : (
            <div className="scheduler-page__table-wrap">
              <table className="scheduler-page__table">
                <thead>
                  <tr>
                    <th>Schedule</th>
                    <th>Scheduled Time (UTC)</th>
                    <th>Status</th>
                    <th>Retries</th>
                    <th>Duration</th>
                    <th>Outcome / Error</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {allExecutions.map((item) => (
                    <tr key={item.id}>
                      <td>
                        <div>{item.schedule_name}</div>
                        {item.schedule_id === null && (
                          <span className="scheduler-page__badge">Schedule Deleted</span>
                        )}
                      </td>
                      <td className="mono">{item.scheduled_time}</td>
                      <td>
                        <span
                          className={`scheduler-page__badge ${
                            item.execution_status === 'FAILED' || item.execution_status === 'BLOCKED'
                              ? 'scheduler-page__badge--danger'
                              : item.execution_status === 'AWAITING_APPROVAL' ||
                                  item.execution_status === 'COMPLETED'
                                ? 'scheduler-page__badge--accent'
                                : ''
                          }`}
                        >
                          {item.execution_status}
                        </span>
                      </td>
                      <td className="mono">{item.retry_count}</td>
                      <td className="mono">
                        {item.duration_seconds !== null ? `${item.duration_seconds}s` : '-'}
                      </td>
                      <td>
                        {item.error_information || item.result_summary || item.recovery_reason || '-'}
                      </td>
                      <td>
                        {item.execution_status === 'AWAITING_APPROVAL' && item.execution_id ? (
                          <button
                            type="button"
                            className="scheduler-page__btn scheduler-page__btn--primary"
                            disabled={isBusy}
                            onClick={() => void handleOpenPendingApproval(item)}
                          >
                            Review Approval
                          </button>
                        ) : (
                          '-'
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      <ConfirmDialog
        open={confirmCancelTarget !== null}
        title="Cancel Schedule"
        description={
          confirmCancelTarget
            ? `Cancel schedule "${confirmCancelTarget.name}"? Future runs will stop, and execution history will be preserved.`
            : ''
        }
        confirmLabel="Cancel Schedule"
        isSubmitting={isBusy}
        onConfirm={() => void handleConfirmCancel()}
        onCancel={() => setConfirmCancelTarget(null)}
      />

      <ConfirmDialog
        open={confirmDeleteTarget !== null}
        title="Delete Schedule"
        description={
          confirmDeleteTarget
            ? `Delete schedule "${confirmDeleteTarget.name}"? Its execution logs and audit history will remain preserved.`
            : ''
        }
        confirmLabel="Delete Schedule"
        variant="danger"
        isSubmitting={isBusy}
        onConfirm={() => void handleConfirmDelete()}
        onCancel={() => setConfirmDeleteTarget(null)}
      />

      <ApprovalDialog
        approval={pendingApproval?.approval ?? null}
        isSubmitting={isApprovalSubmitting}
        onApprove={(id) => void handleApproveExecution(id)}
        onReject={(id, reason) => void handleRejectExecution(id, reason)}
        onClose={() => setPendingApproval(null)}
      />

      <EditScheduleModal
        schedule={editTarget}
        onClose={() => setEditTarget(null)}
        onSaved={(updated) => {
          void loadOverview();
          void loadScheduleDetail(updated);
        }}
      />
    </div>
  );
}
