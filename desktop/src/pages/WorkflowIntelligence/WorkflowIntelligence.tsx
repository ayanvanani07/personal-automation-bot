import { useCallback, useEffect, useState, type FormEvent } from 'react';

import { ConfirmDialog } from '@/components/ConfirmDialog/ConfirmDialog';
import { LoadingScreen } from '@/components/LoadingScreen/LoadingScreen';
import { useToast } from '@/hooks/useToast';
import { apiClient } from '@/services/api/api-client';
import { ApiError } from '@/services/api/api-errors';
import { websocketClient } from '@/services/websocket/websocket-client';
import type {
  AutomationExecutionItem,
  ReusableWorkflowItem,
  WorkflowFeedbackRating,
  WorkflowIntelligenceOverviewResponse,
  WorkflowPatternItem,
} from '@/types/api';

import './WorkflowIntelligence.css';

const FEEDBACK_RATINGS: Array<{ label: string; value: WorkflowFeedbackRating }> = [
  { label: 'Successful', value: 'successful' },
  { label: 'Partially Successful', value: 'partially_successful' },
  { label: 'Failed', value: 'failed' },
  { label: 'Not Useful', value: 'not_useful' },
  { label: 'Needs Improvement', value: 'needs_improvement' },
];

export function WorkflowIntelligence() {
  const { showToast } = useToast();
  const notify = useCallback(
    (title: string, variant: 'default' | 'critical' = 'default') => {
      showToast({ title, variant });
    },
    [showToast],
  );

  const [isLoading, setIsLoading] = useState(true);
  const [isBusy, setIsBusy] = useState(false);
  const [overview, setOverview] = useState<WorkflowIntelligenceOverviewResponse | null>(null);
  const [recentExecutions, setRecentExecutions] = useState<AutomationExecutionItem[]>([]);
  const [selectedPattern, setSelectedPattern] = useState<WorkflowPatternItem | null>(null);

  // Save pattern & edit workflow forms
  const [saveName, setSaveName] = useState('');
  const [saveDesc, setSaveDesc] = useState('');
  const [editingWorkflow, setEditingWorkflow] = useState<ReusableWorkflowItem | null>(null);
  const [editWfName, setEditWfName] = useState('');
  const [editWfDesc, setEditWfDesc] = useState('');

  // Execution feedback form
  const [fbExecutionId, setFbExecutionId] = useState('');
  const [fbRating, setFbRating] = useState<WorkflowFeedbackRating>('successful');
  const [fbText, setFbText] = useState('');

  // Delete confirmation
  const [deleteTarget, setDeleteTarget] = useState<ReusableWorkflowItem | null>(null);

  const loadOverview = useCallback(async () => {
    try {
      const [ov, execRes] = await Promise.all([
        apiClient.getWorkflowIntelligenceOverview(),
        apiClient.listExecutions({ limit: 30, offset: 0 }),
      ]);
      setOverview(ov);
      setRecentExecutions(execRes.items);
      if (execRes.items.length > 0 && !fbExecutionId) {
        setFbExecutionId(execRes.items[0].id);
      }
      if (ov.patterns.length > 0) {
        setSelectedPattern((prev) =>
          prev ? ov.patterns.find((p) => p.id === prev.id) ?? ov.patterns[0] : ov.patterns[0],
        );
      } else {
        setSelectedPattern(null);
      }
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to load workflow analytics.';
      notify(msg, 'critical');
    } finally {
      setIsLoading(false);
    }
  }, [fbExecutionId, notify]);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  useEffect(() => {
    const unsubscribe = websocketClient.subscribe((event) => {
      if (event.event_type.startsWith('workflow.') || event.event_type.startsWith('execution.')) {
        void loadOverview();
      }
    });
    return unsubscribe;
  }, [loadOverview]);

  const handleAnalyze = async () => {
    setIsBusy(true);
    try {
      const res = await apiClient.runWorkflowAnalysis();
      notify(
        `Analyzed execution history: ${res.patterns_count} pattern(s), ${res.recommendations_synced} recommendation update(s).`,
      );
      await loadOverview();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Workflow analysis failed.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  const handleAcceptRecommendation = async (recommendationId: string) => {
    setIsBusy(true);
    try {
      await apiClient.acceptWorkflowRecommendation(recommendationId, {});
      notify('Recommendation accepted and saved as a validated reusable workflow.');
      await loadOverview();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Unable to accept recommendation.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  const handleDismissRecommendation = async (recommendationId: string) => {
    setIsBusy(true);
    try {
      await apiClient.dismissWorkflowRecommendation(recommendationId, 'Dismissed from UI');
      notify('Recommendation dismissed cleanly.');
      await loadOverview();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Unable to dismiss recommendation.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  const handleSavePatternAsWorkflow = async (event: FormEvent) => {
    event.preventDefault();
    if (!selectedPattern || !saveName.trim()) {
      return;
    }
    setIsBusy(true);
    try {
      await apiClient.saveReusableWorkflow({
        name: saveName.trim(),
        description: saveDesc.trim() || selectedPattern.description || undefined,
        pattern_id: selectedPattern.id,
      });
      notify(`Saved reusable workflow "${saveName.trim()}".`);
      setSaveName('');
      setSaveDesc('');
      await loadOverview();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to save workflow template.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  const handleRunWorkflow = async (wf: ReusableWorkflowItem) => {
    setIsBusy(true);
    try {
      const run = await apiClient.runReusableWorkflow(wf.id);
      notify(
        run.status === 'AWAITING_APPROVAL'
          ? `Workflow "${wf.name}" paused awaiting user approval (Execution ${run.execution_id.slice(0, 8)}).`
          : `Workflow "${wf.name}" finished with status ${run.status} (${run.completed_steps}/${run.total_steps}).`,
        run.status === 'FAILED' || run.status === 'BLOCKED' ? 'critical' : 'default',
      );
      await loadOverview();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to launch reusable workflow.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  const handlePauseToggleWorkflow = async (wf: ReusableWorkflowItem) => {
    setIsBusy(true);
    try {
      await apiClient.updateReusableWorkflow(wf.id, { enabled: !wf.enabled });
      notify(wf.enabled ? `Paused workflow "${wf.name}".` : `Resumed workflow "${wf.name}".`);
      await loadOverview();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Unable to update workflow state.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  const handleSaveWorkflowEdit = async (event: FormEvent) => {
    event.preventDefault();
    if (!editingWorkflow) {
      return;
    }
    setIsBusy(true);
    try {
      await apiClient.updateReusableWorkflow(editingWorkflow.id, {
        name: editWfName.trim(),
        description: editWfDesc.trim() || null,
      });
      notify(`Updated workflow "${editWfName.trim()}".`);
      setEditingWorkflow(null);
      await loadOverview();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to update workflow.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  const handleConfirmDeleteWorkflow = async () => {
    if (!deleteTarget) {
      return;
    }
    setIsBusy(true);
    try {
      await apiClient.deleteReusableWorkflow(deleteTarget.id);
      notify(`Deleted reusable workflow "${deleteTarget.name}".`);
      setDeleteTarget(null);
      await loadOverview();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Delete failed.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  const handleSubmitFeedback = async (event: FormEvent) => {
    event.preventDefault();
    if (!fbExecutionId) {
      return;
    }
    setIsBusy(true);
    try {
      await apiClient.submitWorkflowFeedback({
        execution_id: fbExecutionId,
        user_rating: fbRating,
        feedback_text: fbText.trim() || null,
        workflow_pattern_id: selectedPattern?.id ?? null,
      });
      notify('Recorded workflow feedback cleanly.');
      setFbText('');
      await loadOverview();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to submit feedback.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  if (isLoading) {
    return <LoadingScreen message="Loading Workflow Intelligence & execution patterns..." />;
  }

  const analytics = overview?.analytics;
  const pendingRecs = (overview?.recommendations ?? []).filter((r) => r.status === 'pending');

  return (
    <div className="wi-page">
      <section className="wi-page__kpis" aria-label="Workflow analytics summary">
        <div className="wi-page__kpi-card">
          <span className="wi-page__kpi-label">Detected Patterns</span>
          <span className="wi-page__kpi-value">{analytics?.total_patterns_detected ?? 0}</span>
        </div>
        <div className="wi-page__kpi-card">
          <span className="wi-page__kpi-label">Reusable Workflows</span>
          <span className="wi-page__kpi-value">{analytics?.total_reusable_workflows ?? 0}</span>
        </div>
        <div className="wi-page__kpi-card">
          <span className="wi-page__kpi-label">Completed Runs</span>
          <span className="wi-page__kpi-value">{analytics?.completed_executions ?? 0}</span>
        </div>
        <div className="wi-page__kpi-card">
          <span className="wi-page__kpi-label">Failed Runs</span>
          <span className="wi-page__kpi-value">{analytics?.failed_executions ?? 0}</span>
        </div>
        <div className="wi-page__kpi-card">
          <span className="wi-page__kpi-label">Success Rate</span>
          <span className="wi-page__kpi-value">
            {analytics ? `${Math.round(analytics.overall_success_rate * 100)}%` : '0%'}
          </span>
        </div>
      </section>

      <div className="wi-page__toolbar">
        <p className="wi-page__hint">
          All patterns and suggestions are derived solely from persisted AutomationExecution runs.
          No workflow auto-executes or bypasses policy approvals.
        </p>
        <div className="wi-page__actions">
          <button
            type="button"
            className="wi-page__btn wi-page__btn--primary"
            disabled={isBusy}
            onClick={() => void handleAnalyze()}
          >
            Analyze Execution History
          </button>
          <button
            type="button"
            className="wi-page__btn"
            disabled={isBusy}
            onClick={() => void loadOverview()}
          >
            Refresh
          </button>
        </div>
      </div>

      <section className="wi-page__panel" aria-label="Workflow recommendations">
        <div className="wi-page__header">
          <div>
            <h2>Grounded Recommendations ({pendingRecs.length})</h2>
            <p className="wi-page__hint">
              Accept to save a validated reusable workflow template, or dismiss permanently.
            </p>
          </div>
        </div>

        {pendingRecs.length === 0 ? (
          <div className="wi-page__empty">
            No pending workflow recommendations yet. Repeat an automation sequence across executions
            and run analysis to surface grounded suggestions.
          </div>
        ) : (
          <div className="wi-page__list">
            {pendingRecs.map((rec) => (
              <div key={rec.id} className="wi-page__card">
                <div className="wi-page__card-top">
                  <span className="wi-page__card-title">{rec.title}</span>
                  <span className="wi-page__badge wi-page__badge--accent">
                    {rec.recommendation_type}
                  </span>
                </div>
                <p className="wi-page__hint">{rec.reason}</p>
                {rec.estimated_benefit && (
                  <p className="wi-page__hint mono">Benefit: {rec.estimated_benefit}</p>
                )}
                <div className="wi-page__actions">
                  <button
                    type="button"
                    className="wi-page__btn wi-page__btn--primary"
                    disabled={isBusy}
                    onClick={() => void handleAcceptRecommendation(rec.id)}
                  >
                    Accept &amp; Save Workflow
                  </button>
                  <button
                    type="button"
                    className="wi-page__btn"
                    disabled={isBusy}
                    onClick={() => void handleDismissRecommendation(rec.id)}
                  >
                    Dismiss
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <div className="wi-page__split">
        <section className="wi-page__panel" aria-label="Detected patterns">
          <div className="wi-page__header">
            <div>
              <h3>Detected Workflow Patterns</h3>
              <p className="wi-page__hint">Repeated tool sequences verified from real runs.</p>
            </div>
          </div>

          {(overview?.patterns.length ?? 0) === 0 ? (
            <div className="wi-page__empty">No repeated execution patterns detected yet.</div>
          ) : (
            <div className="wi-page__list">
              {overview?.patterns.map((pat) => (
                <div
                  key={pat.id}
                  className={`wi-page__card ${
                    selectedPattern?.id === pat.id ? 'wi-page__card--selected' : ''
                  }`}
                >
                  <div className="wi-page__card-top">
                    <span className="wi-page__card-title">{pat.name}</span>
                    <div className="wi-page__badges">
                      <span className="wi-page__badge">{pat.pattern_type}</span>
                      <span className="wi-page__badge">
                        {pat.execution_count} runs ({Math.round(pat.success_rate * 100)}%)
                      </span>
                    </div>
                  </div>
                  <p className="wi-page__hint">{pat.description}</p>
                  <div className="wi-page__badges">
                    {(pat.workflow_definition.tools ?? []).map((toolName, i) => (
                      <span key={`${pat.id}-${toolName}-${i}`} className="wi-page__badge">
                        {toolName}
                      </span>
                    ))}
                  </div>
                  <div className="wi-page__actions">
                    <button
                      type="button"
                      className="wi-page__btn"
                      onClick={() => {
                        setSelectedPattern(pat);
                        setSaveName(pat.name);
                        setSaveDesc(pat.description ?? '');
                      }}
                    >
                      Inspect &amp; Save Template
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}

          {selectedPattern && (
            <form className="wi-page__form" onSubmit={(e) => void handleSavePatternAsWorkflow(e)}>
              <h3>Save &quot;{selectedPattern.name}&quot; as Reusable Workflow</h3>
              <p className="wi-page__hint mono">
                Last executed:{' '}
                {selectedPattern.last_executed_at
                  ? new Date(selectedPattern.last_executed_at).toLocaleString()
                  : 'Unknown'}{' '}
                | Steps: {selectedPattern.workflow_definition.steps?.length ?? 0}
              </p>
              <input
                type="text"
                required
                className="wi-page__input"
                placeholder="Reusable workflow name"
                value={saveName}
                onChange={(e) => setSaveName(e.target.value)}
              />
              <textarea
                className="wi-page__textarea"
                placeholder="Optional workflow description"
                value={saveDesc}
                onChange={(e) => setSaveDesc(e.target.value)}
              />
              <div className="wi-page__actions">
                <button
                  type="submit"
                  className="wi-page__btn wi-page__btn--primary"
                  disabled={isBusy || !saveName.trim()}
                >
                  Save as Reusable Workflow
                </button>
              </div>
            </form>
          )}
        </section>

        <section className="wi-page__panel" aria-label="Reusable workflows and feedback">
          <div className="wi-page__header">
            <div>
              <h3>Saved Reusable Workflows</h3>
              <p className="wi-page__hint">
                Executes strictly via PlanValidator &amp; AutomationEngine.
              </p>
            </div>
          </div>

          {(overview?.workflows.length ?? 0) === 0 ? (
            <div className="wi-page__empty">No reusable workflows saved yet.</div>
          ) : (
            <div className="wi-page__list">
              {overview?.workflows.map((wf) => (
                <div key={wf.id} className="wi-page__card">
                  <div className="wi-page__card-top">
                    <span className="wi-page__card-title">{wf.name}</span>
                    <span
                      className={`wi-page__badge ${
                        wf.enabled ? 'wi-page__badge--accent' : 'wi-page__badge--danger'
                      }`}
                    >
                      {wf.enabled ? 'ENABLED' : 'PAUSED'}
                    </span>
                  </div>
                  <p className="wi-page__hint">{wf.description || 'No description provided.'}</p>
                  <div className="wi-page__badges">
                    {(wf.definition.tools ?? []).map((t, idx) => (
                      <span key={`${wf.id}-${t}-${idx}`} className="wi-page__badge">
                        {t}
                      </span>
                    ))}
                  </div>
                  <div className="wi-page__actions">
                    <button
                      type="button"
                      className="wi-page__btn wi-page__btn--primary"
                      disabled={isBusy || !wf.enabled}
                      onClick={() => void handleRunWorkflow(wf)}
                    >
                      Run Workflow
                    </button>
                    <button
                      type="button"
                      className="wi-page__btn"
                      disabled={isBusy}
                      onClick={() => void handlePauseToggleWorkflow(wf)}
                    >
                      {wf.enabled ? 'Pause' : 'Resume'}
                    </button>
                    <button
                      type="button"
                      className="wi-page__btn"
                      onClick={() => {
                        setEditingWorkflow(wf);
                        setEditWfName(wf.name);
                        setEditWfDesc(wf.description ?? '');
                      }}
                    >
                      Edit
                    </button>
                    <button
                      type="button"
                      className="wi-page__btn wi-page__btn--danger"
                      disabled={isBusy}
                      onClick={() => setDeleteTarget(wf)}
                    >
                      Delete
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}

          {editingWorkflow && (
            <form className="wi-page__form" onSubmit={(e) => void handleSaveWorkflowEdit(e)}>
              <h3>Edit Workflow &quot;{editingWorkflow.name}&quot;</h3>
              <input
                type="text"
                required
                className="wi-page__input"
                value={editWfName}
                onChange={(e) => setEditWfName(e.target.value)}
              />
              <textarea
                className="wi-page__textarea"
                value={editWfDesc}
                onChange={(e) => setEditWfDesc(e.target.value)}
              />
              <div className="wi-page__actions">
                <button
                  type="submit"
                  className="wi-page__btn wi-page__btn--primary"
                  disabled={isBusy}
                >
                  Save Edit
                </button>
                <button
                  type="button"
                  className="wi-page__btn"
                  onClick={() => setEditingWorkflow(null)}
                >
                  Cancel
                </button>
              </div>
            </form>
          )}

          <form className="wi-page__form" onSubmit={(e) => void handleSubmitFeedback(e)}>
            <h3>Execution Feedback</h3>
            <p className="wi-page__hint">
              Record outcomes to improve workflow rankings (never weakens security policy).
            </p>
            <select
              className="wi-page__select mono"
              value={fbExecutionId}
              onChange={(e) => setFbExecutionId(e.target.value)}
            >
              <option value="">Select completed execution...</option>
              {recentExecutions.map((ex) => (
                <option key={ex.id} value={ex.id}>
                  {ex.id.slice(0, 8)} - {ex.status} ({ex.completed_steps}/{ex.total_steps})
                </option>
              ))}
            </select>
            <select
              className="wi-page__select"
              value={fbRating}
              onChange={(e) => setFbRating(e.target.value as WorkflowFeedbackRating)}
            >
              {FEEDBACK_RATINGS.map((r) => (
                <option key={r.value} value={r.value}>
                  {r.label}
                </option>
              ))}
            </select>
            <textarea
              className="wi-page__textarea"
              placeholder="Optional written feedback..."
              value={fbText}
              onChange={(e) => setFbText(e.target.value)}
            />
            <div className="wi-page__actions">
              <button
                type="submit"
                className="wi-page__btn wi-page__btn--primary"
                disabled={isBusy || !fbExecutionId}
              >
                Submit Feedback
              </button>
            </div>
          </form>
        </section>
      </div>

      <section className="wi-page__panel" aria-label="Tool usage and failures analytics">
        <div className="wi-page__header">
          <div>
            <h3>Tool Frequency &amp; Reliability Analytics</h3>
            <p className="wi-page__hint">
              Observed across {analytics?.total_executions ?? 0} total execution(s) and{' '}
              {analytics?.feedback_count ?? 0} feedback entry/entries.
            </p>
          </div>
        </div>

        {(analytics?.top_tools.length ?? 0) === 0 ? (
          <div className="wi-page__empty">No tool execution telemetry recorded yet.</div>
        ) : (
          <div className="wi-page__table-wrap">
            <table className="wi-page__table">
              <thead>
                <tr>
                  <th>Tool</th>
                  <th>Runs</th>
                  <th>Succeeded</th>
                  <th>Failed</th>
                  <th>Success Rate</th>
                  <th>Avg Duration</th>
                  <th>Latest Failure</th>
                </tr>
              </thead>
              <tbody>
                {analytics?.top_tools.map((tool) => (
                  <tr key={tool.tool_name}>
                    <td className="mono">{tool.tool_name}</td>
                    <td className="mono">{tool.total_runs}</td>
                    <td className="mono">{tool.succeeded_runs}</td>
                    <td className="mono">{tool.failed_runs}</td>
                    <td className="mono">{Math.round(tool.success_rate * 100)}%</td>
                    <td className="mono">
                      {tool.avg_duration_ms !== null ? `${tool.avg_duration_ms}ms` : '-'}
                    </td>
                    <td className="mono">{tool.latest_error ?? '-'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <ConfirmDialog
        open={deleteTarget !== null}
        title="Delete Reusable Workflow"
        description={
          deleteTarget
            ? `Delete saved workflow "${deleteTarget.name}"? Past AutomationExecution audit history stays intact.`
            : ''
        }
        confirmLabel="Delete Workflow"
        variant="danger"
        isSubmitting={isBusy}
        onConfirm={() => void handleConfirmDeleteWorkflow()}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  );
}
