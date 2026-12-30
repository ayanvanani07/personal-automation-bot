import { useState } from 'react';

import type {
  AIPlanItem,
  AIPlanStatus,
  AutomationExecutionDetailItem,
  AutomationExecutionItem,
  AutomationExecutionStepItem,
  ExecutionLogItem,
  ExecutionStatus,
  ExecutionStepStatus,
} from '@/types/api';

import './PlanPreview.css';

interface PlanPreviewProps {
  plan: AIPlanItem | null;
  execution?: AutomationExecutionDetailItem | null;
  executionLogs?: ExecutionLogItem[];
  executionHistory?: AutomationExecutionItem[];
  isBusy: boolean;
  isExecutionBusy?: boolean;
  onRefresh: (planId: string) => void;
  onValidate: (planId: string) => void;
  onRequestClarification: (question: string | null) => void;
  onCancel: (planId: string) => void;
  onStartExecution?: (planId: string) => void;
  onResumeExecution?: (executionId: string) => void;
  onCancelExecution?: (executionId: string) => void;
  onRetryExecution?: (executionId: string) => void;
  onRefreshExecution?: (executionId: string) => void;
  onReviewApproval?: (approvalId: string) => void;
  onSelectHistoryExecution?: (executionId: string) => void;
}

function formatPlanStatusLabel(status: AIPlanStatus): string {
  switch (status) {
    case 'proposed':
      return 'AI PROPOSAL';
    case 'clarification_required':
      return 'CLARIFICATION NEEDED';
    case 'validated':
      return 'VALIDATED PLAN';
    case 'awaiting_approval':
      return 'APPROVAL REQUIRED';
    case 'blocked':
      return 'BLOCKED BY POLICY';
    case 'validation_failed':
      return 'VALIDATION FAILED';
    case 'cancelled':
      return 'CANCELLED';
  }
}

function getStatusClass(status: AIPlanStatus): string {
  if (status === 'validated') {
    return 'plan-preview__status-pill--validated';
  }
  if (status === 'awaiting_approval') {
    return 'plan-preview__status-pill--approval';
  }
  if (status === 'blocked' || status === 'validation_failed') {
    return 'plan-preview__status-pill--blocked';
  }
  return '';
}

function getExecutionStatusClass(status: ExecutionStatus | ExecutionStepStatus): string {
  if (status === 'COMPLETED' || status === 'SUCCEEDED' || status === 'READY') {
    return 'plan-preview__status-pill--validated';
  }
  if (status === 'AWAITING_APPROVAL' || status === 'RUNNING' || status === 'CANCELLING') {
    return 'plan-preview__status-pill--approval';
  }
  if (status === 'FAILED' || status === 'BLOCKED') {
    return 'plan-preview__status-pill--blocked';
  }
  return '';
}

function formatDurationMs(startedAt: string | null, completedAt: string | null): string {
  if (!startedAt) {
    return '-';
  }
  const start = new Date(startedAt).getTime();
  const end = completedAt ? new Date(completedAt).getTime() : Date.now();
  const diffMs = Math.max(0, end - start);
  if (diffMs < 1000) {
    return `${diffMs}ms`;
  }
  return `${(diffMs / 1000).toFixed(2)}s`;
}

export function PlanPreview({
  plan,
  execution = null,
  executionLogs = [],
  executionHistory = [],
  isBusy,
  isExecutionBusy = false,
  onRefresh,
  onValidate,
  onRequestClarification,
  onCancel,
  onStartExecution,
  onResumeExecution,
  onCancelExecution,
  onRetryExecution,
  onRefreshExecution,
  onReviewApproval,
  onSelectHistoryExecution,
}: PlanPreviewProps) {
  const [expandedStepIds, setExpandedStepIds] = useState<Record<string, boolean>>({});
  const [showLogsAndHistory, setShowLogsAndHistory] = useState(false);

  const toggleStepDetails = (stepId: string) => {
    setExpandedStepIds((prev) => ({ ...prev, [stepId]: !prev[stepId] }));
  };

  if (!plan) {
    return (
      <aside className="plan-preview" aria-label="Structured plan and execution workspace">
        <div className="plan-preview__header">
          <div className="plan-preview__title-row">
            <h2 className="plan-preview__heading">Plan &amp; Execution</h2>
            <span className="plan-preview__status-pill mono">NO ACTIVE PLAN</span>
          </div>
          <p className="plan-preview__boundary-note">
            Plans are validated and authorized deterministically before registered tools can run.
          </p>
        </div>
        <p className="plan-preview__empty">
          Submit an actionable request in chat (for example, inspecting system information or
          searching files inside workspace storage) to generate a structured plan, inspect policy
          checks, and run approved actions safely.
        </p>

        {executionHistory.length > 0 && onSelectHistoryExecution && (
          <section className="plan-preview__history">
            <h3 className="plan-preview__subhead">Recent Executions</h3>
            <div className="plan-preview__history-list">
              {executionHistory.slice(0, 5).map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className="plan-preview__history-item"
                  onClick={() => onSelectHistoryExecution(item.id)}
                >
                  <span className="mono">{item.status}</span>
                  <span className="mono">
                    {item.completed_steps}/{item.total_steps} steps
                  </span>
                </button>
              ))}
            </div>
          </section>
        )}
      </aside>
    );
  }

  const isCancelled = plan.status === 'cancelled';
  const canStartExecution =
    Boolean(onStartExecution) &&
    execution === null &&
    plan.is_validated &&
    (plan.status === 'validated' || plan.status === 'awaiting_approval') &&
    plan.steps.length > 0;

  const executionStepsByStepId = new Map<string, AutomationExecutionStepItem>();
  if (execution) {
    for (const execStep of execution.steps) {
      executionStepsByStepId.set(execStep.step_id, execStep);
    }
  }

  const pendingApprovalStep =
    execution?.steps.find(
      (step) => step.status === 'AWAITING_APPROVAL' && step.approval_id !== null,
    ) ?? null;

  const canResumeExecution =
    Boolean(onResumeExecution) &&
    execution !== null &&
    (execution.status === 'READY' ||
      execution.status === 'AWAITING_APPROVAL' ||
      execution.status === 'PAUSED');

  const canCancelExecution =
    Boolean(onCancelExecution) &&
    execution !== null &&
    (execution.status === 'CREATED' ||
      execution.status === 'VALIDATING' ||
      execution.status === 'READY' ||
      execution.status === 'AWAITING_APPROVAL' ||
      execution.status === 'RUNNING' ||
      execution.status === 'PAUSED');

  const hasRetryableStep =
    execution !== null &&
    (execution.status === 'FAILED' || execution.status === 'PARTIALLY_COMPLETED') &&
    execution.steps.some(
      (step) =>
        step.status === 'FAILED' &&
        !step.is_destructive &&
        !step.requires_approval &&
        step.error_code !== 'POLICY_BLOCKED',
    );

  const finishedCount = execution
    ? execution.completed_steps + execution.failed_steps + execution.skipped_steps
    : 0;
  const progressPct =
    execution && execution.total_steps > 0
      ? Math.min(100, Math.round((finishedCount / execution.total_steps) * 100))
      : 0;

  return (
    <aside className="plan-preview" aria-label="Structured plan and execution workspace">
      <div className="plan-preview__header">
        <div className="plan-preview__title-row">
          <h2 className="plan-preview__heading">Plan &amp; Execution</h2>
          <span className={`plan-preview__status-pill mono ${getStatusClass(plan.status)}`}>
            {formatPlanStatusLabel(plan.status)}
          </span>
        </div>
        <div className="plan-preview__badges">
          <span className="plan-preview__tag mono">{plan.intent}</span>
          <span className="plan-preview__tag mono">{Math.round(plan.confidence * 100)}% CONF</span>
          <span className="plan-preview__tag mono">{plan.estimated_complexity}</span>
          <span className="plan-preview__tag mono">
            {plan.is_validated ? 'SERVER VERIFIED' : 'UNVERIFIED'}
          </span>
        </div>
        <p className="plan-preview__boundary-note">
          Every execution step is revalidated server-side via PermissionManager before running.
        </p>
      </div>

      <p className="plan-preview__summary">{plan.summary}</p>
      <p className="plan-preview__explanation">{plan.user_explanation}</p>

      {plan.requires_clarification && plan.clarification_question && (
        <div className="plan-preview__banner" role="status">
          <strong>Clarification Question:</strong> {plan.clarification_question}
        </div>
      )}

      {plan.validation_errors && plan.validation_errors.length > 0 && (
        <div className="plan-preview__banner plan-preview__banner--critical" role="alert">
          <strong>Blocked / Validation Findings:</strong>
          <ul>
            {plan.validation_errors.map((err, idx) => (
              <li key={idx}>{err}</li>
            ))}
          </ul>
        </div>
      )}

      {execution && (
        <section className="plan-preview__execution-card" aria-label="Execution progress">
          <div className="plan-preview__title-row">
            <h3 className="plan-preview__subhead">Execution Run</h3>
            <span
              className={`plan-preview__status-pill mono ${getExecutionStatusClass(execution.status)}`}
            >
              {execution.status}
            </span>
          </div>

          <div
            className="plan-preview__progress-track"
            role="progressbar"
            aria-valuenow={progressPct}
            aria-valuemin={0}
            aria-valuemax={100}
          >
            <div className="plan-preview__progress-fill" style={{ width: `${progressPct}%` }} />
          </div>

          <div className="plan-preview__exec-stats mono">
            <span>TOTAL: {execution.total_steps}</span>
            <span>DONE: {execution.completed_steps}</span>
            <span>FAILED: {execution.failed_steps}</span>
            <span>SKIPPED: {execution.skipped_steps}</span>
            <span>
              DURATION: {formatDurationMs(execution.started_at, execution.completed_at)}
            </span>
          </div>

          <div className="plan-preview__exec-meta mono">
            <span>STEP: {execution.current_step_id ?? 'idle'}</span>
            <span>EVENT: {execution.latest_event ?? 'none'}</span>
          </div>

          {execution.recovery_note && (
            <p className="plan-preview__boundary-note">{execution.recovery_note}</p>
          )}

          {execution.error_message && (
            <div className="plan-preview__banner plan-preview__banner--critical" role="alert">
              {execution.error_message}
            </div>
          )}

          <div className="plan-preview__exec-controls">
            {pendingApprovalStep && pendingApprovalStep.approval_id && onReviewApproval && (
              <button
                type="button"
                className="plan-preview__btn plan-preview__btn--primary"
                disabled={isBusy || isExecutionBusy}
                onClick={() => onReviewApproval(pendingApprovalStep.approval_id!)}
              >
                Review Required Approval ({pendingApprovalStep.step_id})
              </button>
            )}
            {canResumeExecution && onResumeExecution && (
              <button
                type="button"
                className="plan-preview__btn plan-preview__btn--primary"
                disabled={isBusy || isExecutionBusy}
                onClick={() => onResumeExecution(execution.id)}
              >
                {execution.status === 'READY' ? 'Run Steps' : 'Resume Execution'}
              </button>
            )}
            {hasRetryableStep && onRetryExecution && (
              <button
                type="button"
                className="plan-preview__btn"
                disabled={isBusy || isExecutionBusy}
                onClick={() => onRetryExecution(execution.id)}
              >
                Retry Safe Failed Steps
              </button>
            )}
            {onRefreshExecution && (
              <button
                type="button"
                className="plan-preview__btn"
                disabled={isBusy || isExecutionBusy}
                onClick={() => onRefreshExecution(execution.id)}
              >
                Refresh Run
              </button>
            )}
            {canCancelExecution && onCancelExecution && (
              <button
                type="button"
                className="plan-preview__btn plan-preview__btn--danger"
                disabled={isBusy || isExecutionBusy}
                onClick={() => onCancelExecution(execution.id)}
              >
                Cancel Execution
              </button>
            )}
          </div>
        </section>
      )}

      {plan.steps.length === 0 ? (
        <p className="plan-preview__empty">
          No tool execution steps are scheduled on this plan record.
        </p>
      ) : (
        <div className="plan-preview__steps">
          {plan.steps.map((step) => {
            const execStep = executionStepsByStepId.get(step.step_id);
            const isExpanded = Boolean(expandedStepIds[step.step_id]);

            return (
              <article
                key={step.id}
                className={`plan-preview__step ${
                  step.validation_status === 'blocked' || execStep?.status === 'BLOCKED'
                    ? 'plan-preview__step--blocked'
                    : ''
                }`}
              >
                <div className="plan-preview__step-top">
                  <span className="plan-preview__step-tool mono">
                    {step.sequence}. {step.tool_name} ({step.step_id})
                  </span>
                  {execStep ? (
                    <span
                      className={`plan-preview__status-pill mono ${getExecutionStatusClass(execStep.status)}`}
                    >
                      {execStep.status}
                    </span>
                  ) : (
                    <span
                      className={`plan-preview__status-pill mono ${
                        step.validation_status === 'blocked'
                          ? 'plan-preview__status-pill--blocked'
                          : step.requires_approval
                            ? 'plan-preview__status-pill--approval'
                            : 'plan-preview__status-pill--validated'
                      }`}
                    >
                      {step.validation_status === 'blocked'
                        ? 'BLOCKED'
                        : step.requires_approval
                          ? 'AWAITING APPROVAL'
                          : 'ALLOWED'}
                    </span>
                  )}
                </div>

                <p className="plan-preview__step-desc">{step.description}</p>

                <div className="plan-preview__step-meta mono">
                  <span>RISK: {(execStep?.risk_level ?? step.risk_level).toUpperCase()}</span>
                  <span>
                    POLICY: {(execStep?.policy_decision ?? step.policy_decision).toUpperCase()}
                  </span>
                  <span>
                    DEPS: {step.depends_on.length > 0 ? step.depends_on.join(', ') : 'none'}
                  </span>
                  {execStep?.duration_ms != null && (
                    <span>{execStep.duration_ms.toFixed(1)}ms</span>
                  )}
                </div>

                {step.policy_reason && (
                  <p className="plan-preview__boundary-note">{step.policy_reason}</p>
                )}

                {execStep?.result_summary && (
                  <p className="plan-preview__step-result">{execStep.result_summary}</p>
                )}

                {execStep?.error_message && (
                  <div className="plan-preview__banner plan-preview__banner--critical">
                    <strong>{execStep.error_code ?? 'ERROR'}:</strong> {execStep.error_message}
                  </div>
                )}

                <div className="plan-preview__step-actions">
                  <button
                    type="button"
                    className="plan-preview__link-btn mono"
                    onClick={() => toggleStepDetails(step.step_id)}
                  >
                    {isExpanded ? 'Hide Details' : 'Step Details'}
                  </button>
                  {execStep?.status === 'AWAITING_APPROVAL' &&
                    execStep.approval_id &&
                    onReviewApproval && (
                      <button
                        type="button"
                        className="plan-preview__btn plan-preview__btn--primary"
                        disabled={isBusy || isExecutionBusy}
                        onClick={() => onReviewApproval(execStep.approval_id!)}
                      >
                        Review Approval
                      </button>
                    )}
                </div>

                {isExpanded && (
                  <div className="plan-preview__step-details">
                    {execStep && (
                      <div className="plan-preview__step-meta mono">
                        <span>
                          STARTED:{' '}
                          {execStep.started_at
                            ? new Date(execStep.started_at).toLocaleTimeString()
                            : 'pending'}
                        </span>
                        <span>
                          ENDED:{' '}
                          {execStep.completed_at
                            ? new Date(execStep.completed_at).toLocaleTimeString()
                            : '-'}
                        </span>
                        <span>RETRIES: {execStep.retry_count}</span>
                        <span>DESTRUCTIVE: {execStep.is_destructive ? 'YES' : 'NO'}</span>
                      </div>
                    )}
                    <pre className="plan-preview__params mono">
                      {JSON.stringify(
                        execStep?.resolved_parameters ?? step.parameters,
                        null,
                        2,
                      )}
                    </pre>
                    {execStep?.output_data != null && (
                      <pre className="plan-preview__params mono">
                        {JSON.stringify(execStep.output_data, null, 2)}
                      </pre>
                    )}
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}

      {(executionLogs.length > 0 || executionHistory.length > 0) && (
        <section className="plan-preview__history">
          <button
            type="button"
            className="plan-preview__link-btn mono"
            onClick={() => setShowLogsAndHistory((prev) => !prev)}
          >
            {showLogsAndHistory
              ? 'Hide Execution History & Audit Logs'
              : `Execution History (${executionHistory.length}) & Logs (${executionLogs.length})`}
          </button>

          {showLogsAndHistory && (
            <div className="plan-preview__history-body">
              {executionHistory.length > 0 && onSelectHistoryExecution && (
                <div className="plan-preview__history-list">
                  {executionHistory.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      className={`plan-preview__history-item ${
                        execution?.id === item.id ? 'plan-preview__history-item--active' : ''
                      }`}
                      onClick={() => onSelectHistoryExecution(item.id)}
                    >
                      <span className="mono">{item.status}</span>
                      <span className="mono">
                        {item.completed_steps}/{item.total_steps} ·{' '}
                        {new Date(item.created_at).toLocaleTimeString()}
                      </span>
                    </button>
                  ))}
                </div>
              )}

              {executionLogs.length > 0 && (
                <ul className="plan-preview__log-list">
                  {executionLogs.slice(0, 12).map((entry) => (
                    <li key={entry.id} className="plan-preview__log-item">
                      <span className="mono">{entry.event_type}</span>
                      <span>{entry.message}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </section>
      )}

      <div className="plan-preview__actions">
        {canStartExecution && onStartExecution && (
          <button
            type="button"
            className="plan-preview__btn plan-preview__btn--primary"
            disabled={isBusy || isExecutionBusy}
            onClick={() => onStartExecution(plan.id)}
          >
            {isExecutionBusy ? 'Starting...' : 'Start Execution'}
          </button>
        )}
        <button
          type="button"
          className="plan-preview__btn"
          disabled={isBusy || isExecutionBusy}
          onClick={() => onRefresh(plan.id)}
        >
          Refresh Status
        </button>
        <button
          type="button"
          className="plan-preview__btn"
          disabled={isBusy || isCancelled || isExecutionBusy}
          onClick={() => onValidate(plan.id)}
        >
          Re-Validate
        </button>
        <button
          type="button"
          className="plan-preview__btn"
          disabled={isBusy || isCancelled || isExecutionBusy}
          onClick={() => onRequestClarification(plan.clarification_question)}
        >
          Clarify in Chat
        </button>
        <button
          type="button"
          className="plan-preview__btn plan-preview__btn--danger"
          disabled={isBusy || isCancelled || execution !== null}
          onClick={() => onCancel(plan.id)}
        >
          Cancel Plan
        </button>
      </div>
    </aside>
  );
}
