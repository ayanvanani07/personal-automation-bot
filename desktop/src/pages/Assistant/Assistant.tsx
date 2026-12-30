import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';

import { ApprovalDialog } from '@/components/ApprovalDialog/ApprovalDialog';
import { ConfirmDialog } from '@/components/ConfirmDialog/ConfirmDialog';
import { LoadingScreen } from '@/components/LoadingScreen/LoadingScreen';
import { PlanPreview } from '@/features/assistant/PlanPreview';
import { useToast } from '@/hooks/useToast';
import { apiClient } from '@/services/api/api-client';
import { ApiError } from '@/services/api/api-errors';
import { websocketClient } from '@/services/websocket/websocket-client';
import type {
  AIConfiguration,
  AIPlanItem,
  ApprovalItem,
  AutomationExecutionDetailItem,
  AutomationExecutionItem,
  ConversationItem,
  ExecutionLogItem,
  MessageItem,
} from '@/types/api';

import './Assistant.css';

const SAMPLE_PROMPTS = [
  'Check system information and current CPU/RAM usage',
  'Search workspace files under artifacts/reports',
  'Delete the old files.',
];

export function Assistant() {
  const { showToast } = useToast();
  const inputRef = useRef<HTMLTextAreaElement | null>(null);

  const [conversations, setConversations] = useState<ConversationItem[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<MessageItem[]>([]);
  const [activePlan, setActivePlan] = useState<AIPlanItem | null>(null);
  const [activeExecution, setActiveExecution] =
    useState<AutomationExecutionDetailItem | null>(null);
  const [executionLogs, setExecutionLogs] = useState<ExecutionLogItem[]>([]);
  const [executionHistory, setExecutionHistory] = useState<AutomationExecutionItem[]>([]);
  const [aiConfig, setAiConfig] = useState<AIConfiguration | null>(null);

  const [promptInput, setPromptInput] = useState('');
  const [isInitialLoading, setIsInitialLoading] = useState(true);
  const [isSending, setIsSending] = useState(false);
  const [isPlanBusy, setIsPlanBusy] = useState(false);
  const [isExecutionBusy, setIsExecutionBusy] = useState(false);
  const [isApprovalSubmitting, setIsApprovalSubmitting] = useState(false);
  const [liveStage, setLiveStage] = useState<string>('Ready');
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [cancelPlanTarget, setCancelPlanTarget] = useState<string | null>(null);
  const [cancelExecutionTarget, setCancelExecutionTarget] = useState<string | null>(null);
  const [reviewApproval, setReviewApproval] = useState<ApprovalItem | null>(null);

  const loadExecutionDetails = useCallback(async (executionId: string) => {
    try {
      const [detail, logsRes] = await Promise.all([
        apiClient.getExecution(executionId),
        apiClient.listExecutionLogs(executionId, 30, 0),
      ]);
      setActiveExecution(detail);
      setExecutionLogs(logsRes.items);
    } catch {
      // Keep UI responsive if execution log lookup is unavailable momentarily.
    }
  }, []);

  const loadConversationThread = useCallback(
    async (conversationId: string) => {
      try {
        const [msgRes, plansRes, execListRes] = await Promise.all([
          apiClient.listConversationMessages(conversationId, 100, 0),
          apiClient.listAIPlans(conversationId, 10, 0),
          apiClient.listExecutions({ conversationId, limit: 20, offset: 0 }),
        ]);
        const latestPlan = plansRes.items[0] ?? null;
        setMessages(msgRes.items);
        setActivePlan(latestPlan);
        setExecutionHistory(execListRes.items);

        if (latestPlan) {
          const matchingRun = execListRes.items.find((item) => item.plan_id === latestPlan.id);
          if (matchingRun) {
            await loadExecutionDetails(matchingRun.id);
          } else {
            setActiveExecution(null);
            setExecutionLogs([]);
          }
        } else {
          setActiveExecution(null);
          setExecutionLogs([]);
        }
      } catch (error) {
        const msg = error instanceof ApiError ? error.message : 'Failed to load conversation history.';
        setErrorBanner(msg);
      }
    },
    [loadExecutionDetails],
  );

  const loadWorkspaceData = useCallback(async () => {
    try {
      const [convRes, cfgRes] = await Promise.all([
        apiClient.listConversations(30, 0),
        apiClient.getAIConfiguration(),
      ]);
      setConversations(convRes.items);
      setAiConfig(cfgRes);

      if (convRes.items.length > 0) {
        const targetId = activeConversationId ?? convRes.items[0].id;
        setActiveConversationId(targetId);
        await loadConversationThread(targetId);
      }
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to initialize AI Assistant.';
      showToast({ title: 'Assistant Load Failed', message: msg, variant: 'critical' });
    } finally {
      setIsInitialLoading(false);
    }
  }, [activeConversationId, loadConversationThread, showToast]);

  useEffect(() => {
    void loadWorkspaceData();
  }, [loadWorkspaceData]);

  useEffect(() => {
    const unsubscribe = websocketClient.subscribe((event) => {
      switch (event.event_type) {
        case 'ai.provider_request_started':
          setLiveStage(`Contacting ${String(event.payload.provider_id ?? 'provider')}...`);
          break;
        case 'ai.intent_detected':
          setLiveStage(`Intent: ${String(event.payload.intent ?? 'unknown')}`);
          break;
        case 'ai.clarification_required':
          setLiveStage('Clarification needed');
          break;
        case 'ai.plan_generated':
          setLiveStage('Plan proposed — validating...');
          break;
        case 'ai.plan_validation_completed':
          setLiveStage(`Validation: ${String(event.payload.status ?? 'complete')}`);
          break;
        case 'ai.orchestration_failed':
          setLiveStage(`Stopped (${String(event.payload.error_code ?? 'error')})`);
          break;
        case 'ai.provider_status_changed':
        case 'ai.provider_quota_exhausted':
        case 'ai.provider_connection_failed':
          void apiClient.getAIConfiguration().then(setAiConfig).catch(() => {});
          break;
        case 'execution.created':
        case 'execution.validation_started':
        case 'execution.validation_completed':
        case 'execution.started':
        case 'execution.step_started':
        case 'execution.step_completed':
        case 'execution.step_failed':
        case 'execution.step_skipped':
        case 'execution.progress_updated':
        case 'execution.awaiting_approval':
        case 'execution.cancellation_requested':
        case 'execution.cancelled':
        case 'execution.completed':
        case 'execution.partially_completed':
        case 'execution.failed':
        case 'execution.blocked': {
          const eventExecId =
            typeof event.payload.execution_id === 'string' ? event.payload.execution_id : null;
          const eventPlanId =
            typeof event.payload.plan_id === 'string' ? event.payload.plan_id : null;
          const stepId = typeof event.payload.step_id === 'string' ? event.payload.step_id : null;
          setLiveStage(
            stepId ? `${event.event_type} (${stepId})` : String(event.event_type),
          );
          if (
            eventExecId &&
            (eventExecId === activeExecution?.id || (activePlan && eventPlanId === activePlan.id))
          ) {
            void loadExecutionDetails(eventExecId);
          }
          break;
        }
        default:
          break;
      }
    });
    return () => unsubscribe();
  }, [activeExecution?.id, activePlan, loadExecutionDetails]);

  const handleSelectConversation = async (conversationId: string) => {
    setErrorBanner(null);
    setActiveConversationId(conversationId);
    await loadConversationThread(conversationId);
  };

  const handleNewConversation = () => {
    setActiveConversationId(null);
    setMessages([]);
    setActivePlan(null);
    setActiveExecution(null);
    setExecutionLogs([]);
    setExecutionHistory([]);
    setErrorBanner(null);
    setLiveStage('New session ready');
    inputRef.current?.focus();
  };

  const handleSend = async (event: FormEvent) => {
    event.preventDefault();
    const trimmed = promptInput.trim();
    if (!trimmed || isSending) {
      return;
    }

    setIsSending(true);
    setErrorBanner(null);
    setLiveStage('Understanding request...');

    try {
      const result = activeConversationId
        ? await apiClient.aiContinueConversation(activeConversationId, trimmed)
        : await apiClient.aiChat({ message: trimmed });

      setPromptInput('');
      setActiveConversationId(result.conversation_id);
      if (result.plan) {
        setActivePlan(result.plan);
        setActiveExecution(null);
        setExecutionLogs([]);
      }
      const [convRes, msgRes, execListRes] = await Promise.all([
        apiClient.listConversations(30, 0),
        apiClient.listConversationMessages(result.conversation_id, 100, 0),
        apiClient.listExecutions({ conversationId: result.conversation_id, limit: 20, offset: 0 }),
      ]);
      setConversations(convRes.items);
      setMessages(msgRes.items);
      setExecutionHistory(execListRes.items);
      setLiveStage(
        result.plan
          ? `Intent: ${result.classification.intent} (${result.plan.status})`
          : `Intent: ${result.classification.intent}`,
      );
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'AI orchestration failed.';
      setErrorBanner(msg);
      setLiveStage('Request failed');
      showToast({ title: 'Assistant Error', message: msg, variant: 'critical' });
    } finally {
      setIsSending(false);
    }
  };

  const handleRefreshPlan = async (planId: string) => {
    setIsPlanBusy(true);
    try {
      const refreshed = await apiClient.getAIPlan(planId);
      setActivePlan(refreshed);
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to refresh plan.';
      showToast({ title: 'Refresh Failed', message: msg, variant: 'critical' });
    } finally {
      setIsPlanBusy(false);
    }
  };

  const handleValidatePlan = async (planId: string) => {
    setIsPlanBusy(true);
    try {
      const validation = await apiClient.validateAIPlan(planId);
      setActivePlan(validation.plan);
      showToast({
        title: validation.is_valid ? 'Plan Validated' : 'Validation Issues Found',
        message: validation.is_valid
          ? `Plan status: ${validation.status}.`
          : validation.errors.join(' ') || `Plan status: ${validation.status}.`,
        variant: validation.is_valid ? 'default' : 'critical',
      });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Plan validation failed.';
      showToast({ title: 'Validation Error', message: msg, variant: 'critical' });
    } finally {
      setIsPlanBusy(false);
    }
  };

  const handleCancelPlan = async (planId: string) => {
    setIsPlanBusy(true);
    try {
      const cancelled = await apiClient.cancelAIPlan(planId);
      setActivePlan(cancelled);
      setCancelPlanTarget(null);
      showToast({
        title: 'Plan Cancelled',
        message: `Cancelled plan '${cancelled.summary}'.`,
        variant: 'default',
      });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Cancel failed.';
      showToast({ title: 'Cancel Failed', message: msg, variant: 'critical' });
    } finally {
      setIsPlanBusy(false);
    }
  };

  const syncExecutionAndHistory = useCallback(
    async (execDetail: AutomationExecutionDetailItem) => {
      setActiveExecution(execDetail);
      const [logsRes, historyRes] = await Promise.all([
        apiClient.listExecutionLogs(execDetail.id, 30, 0),
        activeConversationId
          ? apiClient.listExecutions({ conversationId: activeConversationId, limit: 20, offset: 0 })
          : Promise.resolve({ items: [], total: 0, limit: 20, offset: 0 }),
      ]);
      setExecutionLogs(logsRes.items);
      if (activeConversationId) {
        setExecutionHistory(historyRes.items);
      }
    },
    [activeConversationId],
  );

  const handleStartExecution = async (planId: string) => {
    setIsExecutionBusy(true);
    try {
      const execDetail = await apiClient.createExecution({ plan_id: planId, auto_start: true });
      await syncExecutionAndHistory(execDetail);
      showToast({
        title: `Execution ${execDetail.status}`,
        message:
          execDetail.status === 'AWAITING_APPROVAL'
            ? 'Review required approval to authorize protected steps.'
            : `Completed ${execDetail.completed_steps}/${execDetail.total_steps} step(s).`,
        variant: execDetail.status === 'FAILED' || execDetail.status === 'BLOCKED' ? 'critical' : 'default',
      });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to start execution.';
      showToast({ title: 'Execution Error', message: msg, variant: 'critical' });
    } finally {
      setIsExecutionBusy(false);
    }
  };

  const handleResumeExecution = async (executionId: string) => {
    setIsExecutionBusy(true);
    try {
      const execDetail = await apiClient.resumeExecution(executionId);
      await syncExecutionAndHistory(execDetail);
      showToast({
        title: `Execution ${execDetail.status}`,
        message: `Completed ${execDetail.completed_steps}/${execDetail.total_steps} step(s).`,
        variant: execDetail.status === 'FAILED' || execDetail.status === 'BLOCKED' ? 'critical' : 'default',
      });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to resume execution.';
      showToast({ title: 'Resume Error', message: msg, variant: 'critical' });
    } finally {
      setIsExecutionBusy(false);
    }
  };

  const handleCancelExecution = async (executionId: string) => {
    setIsExecutionBusy(true);
    try {
      const cancelled = await apiClient.cancelExecution(executionId, 'Cancelled from Assistant UI.');
      await syncExecutionAndHistory(cancelled);
      setCancelExecutionTarget(null);
      showToast({
        title: 'Execution Cancelled',
        message: `Status: ${cancelled.status}. Completed results remain preserved.`,
        variant: 'default',
      });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to cancel execution.';
      showToast({ title: 'Cancel Error', message: msg, variant: 'critical' });
    } finally {
      setIsExecutionBusy(false);
    }
  };

  const handleRetryExecution = async (executionId: string) => {
    setIsExecutionBusy(true);
    try {
      const retried = await apiClient.retryExecution(executionId);
      await syncExecutionAndHistory(retried);
      showToast({
        title: `Retry ${retried.status}`,
        message: `Completed ${retried.completed_steps}/${retried.total_steps} step(s).`,
        variant: retried.status === 'FAILED' || retried.status === 'BLOCKED' ? 'critical' : 'default',
      });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Retry rejected.';
      showToast({ title: 'Retry Error', message: msg, variant: 'critical' });
    } finally {
      setIsExecutionBusy(false);
    }
  };

  const handleOpenApprovalReview = async (approvalId: string) => {
    try {
      const approval = await apiClient.getApproval(approvalId);
      setReviewApproval(approval);
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to load approval snapshot.';
      showToast({ title: 'Approval Load Error', message: msg, variant: 'critical' });
    }
  };

  const handleApproveAndResume = async (approvalId: string) => {
    setIsApprovalSubmitting(true);
    try {
      await apiClient.approveRequest(approvalId);
      setReviewApproval(null);
      if (activeExecution) {
        const resumed = await apiClient.resumeExecution(activeExecution.id);
        await syncExecutionAndHistory(resumed);
        showToast({
          title: `Execution ${resumed.status}`,
          message: 'Single-use approval verified & consumed cleanly.',
          variant: resumed.status === 'FAILED' || resumed.status === 'BLOCKED' ? 'critical' : 'default',
        });
      }
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Approval action failed.';
      showToast({ title: 'Approval Error', message: msg, variant: 'critical' });
    } finally {
      setIsApprovalSubmitting(false);
    }
  };

  const handleRejectApproval = async (approvalId: string, reason?: string) => {
    setIsApprovalSubmitting(true);
    try {
      await apiClient.rejectRequest(approvalId, reason);
      setReviewApproval(null);
      if (activeExecution) {
        await loadExecutionDetails(activeExecution.id);
      }
      showToast({
        title: 'Approval Rejected',
        message: 'Step remains unauthorized until approved or cancelled.',
        variant: 'critical',
      });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Rejection failed.';
      showToast({ title: 'Rejection Error', message: msg, variant: 'critical' });
    } finally {
      setIsApprovalSubmitting(false);
    }
  };

  const handleSelectHistoryExecution = async (executionId: string) => {
    setIsExecutionBusy(true);
    try {
      const execDetail = await apiClient.getExecution(executionId);
      const matchingPlan = await apiClient.getAIPlan(execDetail.plan_id);
      setActivePlan(matchingPlan);
      await syncExecutionAndHistory(execDetail);
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to load execution run.';
      showToast({ title: 'History Load Error', message: msg, variant: 'critical' });
    } finally {
      setIsExecutionBusy(false);
    }
  };

  if (isInitialLoading) {
    return <LoadingScreen message="Loading AI Assistant & plan workspace..." />;
  }

  const providerLabel = aiConfig
    ? `${aiConfig.selected_provider_id}${aiConfig.selected_model_id ? ` / ${aiConfig.selected_model_id}` : ''}`
    : 'ollama';

  return (
    <div className="assistant-page">
      <aside className="assistant-page__sidebar" aria-label="Conversations">
        <button
          type="button"
          className="assistant-page__new-btn"
          onClick={handleNewConversation}
        >
          + New Conversation
        </button>
        <div className="assistant-page__conv-list">
          {conversations.length === 0 ? (
            <p className="plan-preview__empty">No conversations saved yet.</p>
          ) : (
            conversations.map((conv) => (
              <button
                key={conv.id}
                type="button"
                className={`assistant-page__conv-item ${
                  conv.id === activeConversationId ? 'assistant-page__conv-item--active' : ''
                }`}
                onClick={() => void handleSelectConversation(conv.id)}
              >
                <span className="assistant-page__conv-title">{conv.title}</span>
                <span className="assistant-page__conv-time mono">
                  {new Date(conv.updated_at).toLocaleTimeString()}
                </span>
              </button>
            ))
          )}
        </div>
      </aside>

      <section className="assistant-page__chat" aria-label="AI Chat & Orchestration">
        <header className="assistant-page__chat-header">
          <span className="assistant-page__provider-badge mono">
            Provider: {providerLabel}
          </span>
          <span className="assistant-page__stage mono">{liveStage}</span>
        </header>

        {errorBanner && (
          <div className="assistant-page__error" role="alert">
            {errorBanner}
          </div>
        )}

        <div className="assistant-page__messages">
          {messages.length === 0 ? (
            <div className="assistant-page__empty">
              <h3>Intent Understanding &amp; Safe Execution</h3>
              <p>
                Describe what you want to automate. The AI will classify intent, clarify missing
                details, propose a policy-checked plan, and let you run approved steps securely.
              </p>
              <div className="assistant-page__chips">
                {SAMPLE_PROMPTS.map((sample) => (
                  <button
                    key={sample}
                    type="button"
                    className="assistant-page__chip"
                    onClick={() => {
                      setPromptInput(sample);
                      inputRef.current?.focus();
                    }}
                  >
                    {sample}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            messages.map((msg) => (
              <article
                key={msg.id}
                className={`assistant-page__bubble assistant-page__bubble--${
                  msg.role === 'user' ? 'user' : 'assistant'
                }`}
              >
                <div className="assistant-page__bubble-role mono">
                  <span>{msg.role.toUpperCase()}</span>
                  <span>
                    {typeof msg.metadata?.intent === 'string' ? `${msg.metadata.intent} · ` : ''}
                    {new Date(msg.created_at).toLocaleTimeString()}
                  </span>
                </div>
                <p className="assistant-page__bubble-content">{msg.content}</p>
              </article>
            ))
          )}
        </div>

        <form className="assistant-page__composer" onSubmit={(e) => void handleSend(e)}>
          <textarea
            ref={inputRef}
            className="assistant-page__input"
            aria-label="Natural-language instruction"
            placeholder="Describe a task or answer a clarification question..."
            value={promptInput}
            onChange={(e) => setPromptInput(e.target.value)}
            disabled={isSending}
          />
          <button
            type="submit"
            className="assistant-page__send-btn"
            disabled={isSending || !promptInput.trim()}
          >
            {isSending ? 'Planning...' : 'Send'}
          </button>
        </form>
      </section>

      <PlanPreview
        plan={activePlan}
        execution={activeExecution}
        executionLogs={executionLogs}
        executionHistory={executionHistory}
        isBusy={isPlanBusy || isSending}
        isExecutionBusy={isExecutionBusy}
        onRefresh={(planId) => void handleRefreshPlan(planId)}
        onValidate={(planId) => void handleValidatePlan(planId)}
        onRequestClarification={(question) => {
          if (question && !promptInput.trim()) {
            setPromptInput('Clarification: ');
          }
          inputRef.current?.focus();
        }}
        onCancel={(planId) => setCancelPlanTarget(planId)}
        onStartExecution={(planId) => void handleStartExecution(planId)}
        onResumeExecution={(executionId) => void handleResumeExecution(executionId)}
        onCancelExecution={(executionId) => setCancelExecutionTarget(executionId)}
        onRetryExecution={(executionId) => void handleRetryExecution(executionId)}
        onRefreshExecution={(executionId) => void loadExecutionDetails(executionId)}
        onReviewApproval={(approvalId) => void handleOpenApprovalReview(approvalId)}
        onSelectHistoryExecution={(executionId) => void handleSelectHistoryExecution(executionId)}
      />

      <ConfirmDialog
        open={cancelPlanTarget !== null}
        title="Cancel active AI plan?"
        description="Cancelling marks this structured plan inactive so it cannot be reviewed for execution."
        confirmLabel="Cancel Plan"
        variant="danger"
        isSubmitting={isPlanBusy}
        onConfirm={() => {
          if (cancelPlanTarget) {
            void handleCancelPlan(cancelPlanTarget);
          }
        }}
        onCancel={() => setCancelPlanTarget(null)}
      />

      <ConfirmDialog
        open={cancelExecutionTarget !== null}
        title="Cancel running or waiting execution?"
        description="Unstarted steps will be marked cancelled. Any already completed steps remain recorded and are not falsely rolled back."
        confirmLabel="Cancel Execution"
        variant="danger"
        isSubmitting={isExecutionBusy}
        onConfirm={() => {
          if (cancelExecutionTarget) {
            void handleCancelExecution(cancelExecutionTarget);
          }
        }}
        onCancel={() => setCancelExecutionTarget(null)}
      />

      <ApprovalDialog
        approval={reviewApproval}
        isSubmitting={isApprovalSubmitting}
        onApprove={(id) => void handleApproveAndResume(id)}
        onReject={(id, reason) => void handleRejectApproval(id, reason)}
        onClose={() => setReviewApproval(null)}
      />
    </div>
  );
}
