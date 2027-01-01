import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { ApprovalDialog } from '@/components/ApprovalDialog/ApprovalDialog';
import { ConfirmDialog } from '@/components/ConfirmDialog/ConfirmDialog';
import { EmptyState } from '@/components/UI/EmptyState';
import { ErrorState } from '@/components/UI/ErrorState';
import { MarkdownContent } from '@/components/UI/MarkdownContent';
import { SearchBar } from '@/components/UI/SearchBar';
import { ConversationSkeleton } from '@/components/UI/Skeleton';
import { PlanPreview } from '@/features/assistant/PlanPreview';
import { useToast } from '@/hooks/useToast';
import { apiClient } from '@/services/api/api-client';
import { ApiError } from '@/services/api/api-errors';
import { websocketClient } from '@/services/websocket/websocket-client';
import type {
  AIConfiguration,
  AIPlanItem,
  AIProviderStatus,
  ApprovalItem,
  AutomationExecutionDetailItem,
  AutomationExecutionItem,
  ConversationItem,
  ExecutionLogItem,
  MessageItem,
} from '@/types/api';

import './Assistant.css';

const SAMPLE_PROMPTS = [
  'Check system information and current disk space',
  'Search for files inside the Downloads folder',
  'Open a managed Chromium session to inspect https://example.com',
  'What can you help me automate safely?',
];

export function Assistant() {
  const { showToast } = useToast();
  const [conversations, setConversations] = useState<ConversationItem[]>([]);
  const [conversationSearch, setConversationSearch] = useState('');
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<MessageItem[]>([]);
  const [plans, setPlans] = useState<AIPlanItem[]>([]);
  const [activePlan, setActivePlan] = useState<AIPlanItem | null>(null);

  const [execution, setExecution] = useState<AutomationExecutionDetailItem | null>(null);
  const [executionLogs, setExecutionLogs] = useState<AutomationExecutionItem[]>([]);
  const [auditLogs, setAuditLogs] = useState<ExecutionLogItem[]>([]);

  const [aiConfig, setAiConfig] = useState<AIConfiguration | null>(null);
  const [providers, setProviders] = useState<AIProviderStatus[]>([]);

  const [promptInput, setPromptInput] = useState('');
  const [isLoadingInitial, setIsLoadingInitial] = useState(true);
  const [isLoadingMessages, setIsLoadingMessages] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [isSending, setIsSending] = useState(false);
  const [stageMessage, setStageMessage] = useState<string | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [copiedMessageId, setCopiedMessageId] = useState<string | null>(null);
  const [showJumpToLatest, setShowJumpToLatest] = useState(false);

  const [isPlanBusy, setIsPlanBusy] = useState(false);
  const [isExecutionBusy, setIsExecutionBusy] = useState(false);

  const [pendingClearConfirm, setPendingClearConfirm] = useState(false);
  const [pendingDeleteConfirm, setPendingDeleteConfirm] = useState<ConversationItem | null>(null);
  const [pendingStartConfirm, setPendingStartConfirm] = useState<AIPlanItem | null>(null);
  const [approvalModal, setApprovalModal] = useState<ApprovalItem | null>(null);
  const [isApprovalSubmitting, setIsApprovalSubmitting] = useState(false);

  const abortControllerRef = useRef<AbortController | null>(null);
  const messagesScrollRef = useRef<HTMLDivElement | null>(null);
  const isNearBottomRef = useRef<boolean>(true);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);

  const scrollToBottom = useCallback((behavior: ScrollBehavior = 'smooth') => {
    const container = messagesScrollRef.current;
    if (!container) return;
    container.scrollTo({ top: container.scrollHeight, behavior });
    isNearBottomRef.current = true;
    setShowJumpToLatest(false);
  }, []);

  const handleMessagesScroll = () => {
    const el = messagesScrollRef.current;
    if (!el) return;
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    const nearBottom = distanceFromBottom < 80;
    isNearBottomRef.current = nearBottom;
    if (nearBottom) {
      setShowJumpToLatest(false);
    }
  };

  const loadSidebarAndAI = useCallback(async () => {
    setIsLoadingInitial(true);
    setLoadError(null);
    try {
      const [convRes, cfgRes, provRes] = await Promise.all([
        apiClient.listConversations(50, 0),
        apiClient.getAIConfiguration(),
        apiClient.listAIProviders(),
      ]);
      setConversations(convRes.items);
      setAiConfig(cfgRes);
      setProviders(provRes);
      setActiveConversationId((prev) => {
        if (prev && convRes.items.some((c) => c.id === prev)) {
          return prev;
        }
        return convRes.items[0]?.id ?? null;
      });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to load AI assistant state.';
      setLoadError(msg);
    } finally {
      setIsLoadingInitial(false);
    }
  }, []);

  const loadExecutionForPlan = useCallback(async (planId: string) => {
    try {
      const listRes = await apiClient.listExecutions({ planId, limit: 15, offset: 0 });
      setExecutionLogs(listRes.items);
      const latest = listRes.items[0];
      if (!latest) {
        setExecution(null);
        setAuditLogs([]);
        return;
      }
      const [detail, logsRes] = await Promise.all([
        apiClient.getExecution(latest.id),
        apiClient.listExecutionLogs(latest.id, 30, 0),
      ]);
      setExecution(detail);
      setAuditLogs(logsRes.items);
    } catch {
      // Secondary refresh
    }
  }, []);

  const loadConversationContext = useCallback(
    async (conversationId: string) => {
      setIsLoadingMessages(true);
      try {
        const [msgRes, plansRes] = await Promise.all([
          apiClient.listConversationMessages(conversationId, 100, 0),
          apiClient.listAIPlans(conversationId, 20, 0),
        ]);
        setMessages(msgRes.items);
        setPlans(plansRes.items);
        const latestPlan = plansRes.items[0] ?? null;
        setActivePlan(latestPlan);
        if (latestPlan) {
          await loadExecutionForPlan(latestPlan.id);
        } else {
          setExecution(null);
          setExecutionLogs([]);
          setAuditLogs([]);
        }
      } catch (error) {
        const msg =
          error instanceof ApiError ? error.message : 'Unable to load conversation messages.';
        setErrorBanner(msg);
      } finally {
        setIsLoadingMessages(false);
      }
    },
    [loadExecutionForPlan],
  );

  useEffect(() => {
    void loadSidebarAndAI();
  }, [loadSidebarAndAI]);

  useEffect(() => {
    if (activeConversationId) {
      isNearBottomRef.current = true;
      void loadConversationContext(activeConversationId);
    } else {
      setMessages([]);
      setPlans([]);
      setActivePlan(null);
      setExecution(null);
      setExecutionLogs([]);
      setAuditLogs([]);
    }
  }, [activeConversationId, loadConversationContext]);

  useEffect(() => {
    if (messages.length === 0) return;
    if (isNearBottomRef.current) {
      scrollToBottom('auto');
    } else {
      setShowJumpToLatest(true);
    }
  }, [messages, scrollToBottom]);

  useEffect(() => {
    return websocketClient.subscribe((event) => {
      if (event.event_type === 'ai.provider_request_started') {
        setStageMessage('Classifying intent and generating plan...');
      } else if (event.event_type === 'ai.intent_detected') {
        const intent = String(event.payload.intent ?? '');
        setStageMessage(`Detected intent: ${intent}`);
      } else if (event.event_type === 'ai.plan_validation_completed') {
        setStageMessage('Validated against policy engine');
      } else if (
        event.event_type === 'ai.provider_status_changed' ||
        event.event_type === 'ai.provider_connection_failed' ||
        event.event_type === 'ai.provider_quota_exhausted' ||
        event.event_type === 'ai.model_availability_changed'
      ) {
        void apiClient.getAIConfiguration().then(setAiConfig).catch(() => {});
        void apiClient.listAIProviders().then(setProviders).catch(() => {});
      }

      if (
        event.event_type.startsWith('execution.') ||
        event.event_type.startsWith('approval.') ||
        event.event_type.startsWith('ai.plan_')
      ) {
        if (activePlan?.id) {
          void loadExecutionForPlan(activePlan.id);
        }
      }
    });
  }, [activePlan?.id, loadExecutionForPlan]);

  useEffect(() => () => {
    abortControllerRef.current?.abort();
  }, []);

  const filteredConversations = useMemo(() => {
    const q = conversationSearch.trim().toLowerCase();
    if (!q) return conversations;
    return conversations.filter((item) => item.title.toLowerCase().includes(q));
  }, [conversations, conversationSearch]);

  const activeConversation = useMemo(
    () => conversations.find((item) => item.id === activeConversationId) ?? null,
    [conversations, activeConversationId],
  );

  const ollamaProvider = useMemo(
    () => providers.find((item) => item.provider_id === 'ollama') ?? null,
    [providers],
  );

  const activeProvider = aiConfig?.active_provider ?? null;
  const providerHasError =
    activeProvider?.connection_status === 'error' ||
    activeProvider?.connection_status === 'disconnected' ||
    activeProvider?.connection_status === 'quota_exhausted';

  const lastUserPrompt = useMemo(() => {
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      if (messages[i].role === 'user') {
        return messages[i].content;
      }
    }
    return null;
  }, [messages]);

  const sendPrompt = async (text: string) => {
    const clean = text.trim();
    if (!clean || isSending) return;

    abortControllerRef.current?.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;

    isNearBottomRef.current = true;
    setIsSending(true);
    setErrorBanner(null);
    setStageMessage('Sending instruction to orchestrator...');

    try {
      const response = activeConversationId
        ? await apiClient.aiContinueConversation(activeConversationId, clean, controller.signal)
        : await apiClient.aiChat({ message: clean }, controller.signal);

      setPromptInput('');
      setActiveConversationId(response.conversation_id);
      const convRes = await apiClient.listConversations(50, 0);
      setConversations(convRes.items);
      await loadConversationContext(response.conversation_id);
      if (response.plan) {
        setActivePlan(response.plan);
      }
    } catch (error) {
      if (error instanceof DOMException && error.name === 'AbortError') {
        setStageMessage('Generation stopped.');
        showToast({
          title: 'Generation Stopped',
          message: 'Aborted pending AI response request.',
          variant: 'default',
        });
      } else {
        const message = error instanceof ApiError ? error.message : 'AI request failed.';
        setErrorBanner(message);
        showToast({ title: 'AI Request Error', message, variant: 'critical' });
      }
    } finally {
      abortControllerRef.current = null;
      setIsSending(false);
      setStageMessage(null);
    }
  };

  const handleStopGeneration = () => {
    abortControllerRef.current?.abort();
  };

  const handleNewConversation = async () => {
    setIsPlanBusy(true);
    try {
      const created = await apiClient.createConversation('New Assistant Session');
      setConversations((prev) => [created, ...prev]);
      setActiveConversationId(created.id);
      setMessages([]);
      setPlans([]);
      setActivePlan(null);
      setExecution(null);
      setErrorBanner(null);
      composerRef.current?.focus();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Unable to create conversation.';
      showToast({ title: 'Create Failed', message: msg, variant: 'critical' });
    } finally {
      setIsPlanBusy(false);
    }
  };

  const handleConfirmClear = async () => {
    if (!activeConversationId) return;
    setIsPlanBusy(true);
    try {
      await apiClient.clearConversation(activeConversationId);
      setPendingClearConfirm(false);
      await loadConversationContext(activeConversationId);
      showToast({
        title: 'Conversation Cleared',
        message: 'Removed messages from this conversation thread.',
        variant: 'default',
      });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Unable to clear conversation.';
      showToast({ title: 'Clear Failed', message: msg, variant: 'critical' });
    } finally {
      setIsPlanBusy(false);
    }
  };

  const handleConfirmDeleteConversation = async () => {
    if (!pendingDeleteConfirm) return;
    setIsPlanBusy(true);
    try {
      const targetId = pendingDeleteConfirm.id;
      const result = await apiClient.deleteConversation(targetId);
      setPendingDeleteConfirm(null);
      const convRes = await apiClient.listConversations(50, 0);
      setConversations(convRes.items);
      if (activeConversationId === targetId) {
        setActiveConversationId(convRes.items[0]?.id ?? null);
      }
      showToast({
        title: result.archived ? 'Conversation Archived' : 'Conversation Deleted',
        message:
          result.message ||
          (result.archived
            ? 'Execution audit history preserved; thread archived.'
            : 'Conversation removed.'),
        variant: 'default',
      });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Unable to delete conversation.';
      showToast({ title: 'Delete Failed', message: msg, variant: 'critical' });
    } finally {
      setIsPlanBusy(false);
    }
  };

  const handleCopyMessage = (message: MessageItem) => {
    void navigator.clipboard
      ?.writeText(message.content)
      .then(() => {
        setCopiedMessageId(message.id);
        window.setTimeout(() => setCopiedMessageId(null), 1500);
      })
      .catch(() => {});
  };

  const handleStartExecutionConfirmed = async (planId: string) => {
    setIsExecutionBusy(true);
    try {
      const created = await apiClient.createExecution({ plan_id: planId, dry_run: false });
      setPendingStartConfirm(null);
      setExecution(created);
      await loadExecutionForPlan(planId);
      showToast({
        title: 'Execution Started',
        message: `Execution status: ${created.status}`,
        variant: created.status === 'FAILED' || created.status === 'BLOCKED' ? 'critical' : 'default',
      });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Unable to start execution.';
      showToast({ title: 'Execution Start Failed', message: msg, variant: 'critical' });
    } finally {
      setIsExecutionBusy(false);
    }
  };

  const handleCancelExecution = async (executionId: string) => {
    setIsExecutionBusy(true);
    try {
      const updated = await apiClient.cancelExecution(executionId, 'Cancelled from AI Assistant');
      setExecution(updated);
      if (activePlan) {
        await loadExecutionForPlan(activePlan.id);
      }
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Cancellation failed.';
      showToast({ title: 'Cancel Failed', message: msg, variant: 'critical' });
    } finally {
      setIsExecutionBusy(false);
    }
  };

  const handleSelectHistoryExecution = async (executionId: string) => {
    setIsExecutionBusy(true);
    try {
      const [detail, logs] = await Promise.all([
        apiClient.getExecution(executionId),
        apiClient.listExecutionLogs(executionId, 30, 0),
      ]);
      setExecution(detail);
      setAuditLogs(logs.items);
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to load execution.';
      showToast({ title: 'Load Error', message: msg, variant: 'critical' });
    } finally {
      setIsExecutionBusy(false);
    }
  };

  const handleReviewApproval = async (approvalId: string) => {
    try {
      const item = await apiClient.getApproval(approvalId);
      setApprovalModal(item);
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Unable to load approval.';
      showToast({ title: 'Approval Error', message: msg, variant: 'critical' });
    }
  };

  const handleApproveFromModal = async (approvalId: string) => {
    if (isApprovalSubmitting) return;
    setIsApprovalSubmitting(true);
    try {
      await apiClient.approveRequest(approvalId);
      setApprovalModal(null);
      if (execution) {
        const resumed = await apiClient.resumeExecution(execution.id);
        setExecution(resumed);
        if (activePlan) {
          await loadExecutionForPlan(activePlan.id);
        }
      }
      showToast({
        title: 'Approved & Resumed',
        message: 'Approval recorded and execution resumed through ToolRegistry.',
        variant: 'default',
      });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Approval action failed.';
      showToast({ title: 'Approval Error', message: msg, variant: 'critical' });
    } finally {
      setIsApprovalSubmitting(false);
    }
  };

  const handleRejectFromModal = async (approvalId: string, reason?: string) => {
    if (isApprovalSubmitting) return;
    setIsApprovalSubmitting(true);
    try {
      await apiClient.rejectRequest(approvalId, reason);
      setApprovalModal(null);
      if (activePlan) {
        await loadExecutionForPlan(activePlan.id);
      }
      showToast({
        title: 'Approval Rejected',
        message: reason || 'Step rejected by user.',
        variant: 'critical',
      });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Rejection failed.';
      showToast({ title: 'Rejection Failed', message: msg, variant: 'critical' });
    } finally {
      setIsApprovalSubmitting(false);
    }
  };

  const handleRefreshPlan = async (planId: string) => {
    setIsPlanBusy(true);
    try {
      const updated = await apiClient.getAIPlan(planId);
      setActivePlan(updated);
      await loadExecutionForPlan(planId);
    } finally {
      setIsPlanBusy(false);
    }
  };

  const handleValidatePlan = async (planId: string) => {
    setIsPlanBusy(true);
    try {
      const res = await apiClient.validateAIPlan(planId);
      setActivePlan(res.plan);
      showToast({
        title: res.is_valid ? 'Plan Validated' : 'Validation Issues Detected',
        message: res.errors.length > 0 ? res.errors.join('; ') : 'Policy validation passed.',
        variant: res.is_valid ? 'default' : 'critical',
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
      showToast({
        title: 'Plan Cancelled',
        message: 'Structured plan cancelled before execution.',
        variant: 'default',
      });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Unable to cancel plan.';
      showToast({ title: 'Cancel Failed', message: msg, variant: 'critical' });
    } finally {
      setIsPlanBusy(false);
    }
  };

  if (loadError) {
    return (
      <ErrorState
        title="AI Assistant Workspace Unavailable"
        message={loadError}
        retryLabel="Reconnect Assistant"
        onRetry={() => void loadSidebarAndAI()}
      />
    );
  }

  return (
    <div className="assistant-page">
      <aside className="assistant-page__sidebar" aria-label="Conversations">
        <button
          type="button"
          className="assistant-page__new-btn"
          disabled={isPlanBusy || isSending}
          onClick={() => void handleNewConversation()}
        >
          + New Chat
        </button>

        <SearchBar
          value={conversationSearch}
          onChange={setConversationSearch}
          placeholder="Search threads..."
          ariaLabel="Search conversations"
        />

        <div className="assistant-page__conv-list">
          {filteredConversations.length === 0 ? (
            <p className="assistant-page__conv-time">
              {isLoadingInitial ? 'Loading threads...' : 'No matching conversations.'}
            </p>
          ) : (
            filteredConversations.map((conv) => (
              <button
                key={conv.id}
                type="button"
                className={`assistant-page__conv-item ${
                  conv.id === activeConversationId ? 'assistant-page__conv-item--active' : ''
                }`}
                onClick={() => setActiveConversationId(conv.id)}
              >
                <span className="assistant-page__conv-title">{conv.title}</span>
                <span className="assistant-page__conv-time mono">
                  {new Date(conv.updated_at).toLocaleDateString()}
                </span>
              </button>
            ))
          )}
        </div>
      </aside>

      <section className="assistant-page__chat" aria-label="Conversation panel">
        <header className="assistant-page__chat-header">
          <div className="assistant-page__header-left">
            <select
              aria-label="Switch AI provider"
              className="ui-btn mono"
              value={aiConfig?.selected_provider_id ?? 'ollama'}
              onChange={(e) => {
                const nextId = e.target.value;
                abortControllerRef.current?.abort();
                void apiClient
                  .updateAIConfiguration({ selected_provider_id: nextId })
                  .then((updatedCfg) => {
                    setAiConfig(updatedCfg);
                    showToast({
                      title: 'AI Provider Switched',
                      message: `Active provider set to '${nextId}'.`,
                      variant: 'default',
                    });
                  })
                  .catch((error) => {
                    const msg =
                      error instanceof ApiError ? error.message : 'Unable to switch AI provider.';
                    showToast({
                      title: 'Provider Switch Failed',
                      message: msg,
                      variant: 'critical',
                    });
                  });
              }}
            >
              {providers
                .filter((item) => item.is_enabled)
                .map((item) => (
                  <option key={item.provider_id} value={item.provider_id}>
                    {item.provider_name} ({item.connection_status})
                  </option>
                ))}
            </select>
            <span
              className={`assistant-page__provider-badge mono ${
                providerHasError ? 'assistant-page__provider-badge--critical' : ''
              }`}
            >
              {aiConfig?.selected_model_id ?? 'default model'}
            </span>
            {ollamaProvider && aiConfig?.selected_provider_id !== 'ollama' && (
              <span className="assistant-page__provider-badge mono">
                Ollama: {ollamaProvider.connection_status}
              </span>
            )}
          </div>

          <div className="assistant-page__header-right">
            {plans.length > 1 && (
              <select
                aria-label="Select plan version"
                className="ui-btn mono"
                value={activePlan?.id ?? ''}
                onChange={(e) => {
                  const found = plans.find((item) => item.id === e.target.value) ?? null;
                  setActivePlan(found);
                  if (found) {
                    void loadExecutionForPlan(found.id);
                  }
                }}
              >
                {plans.map((p, idx) => (
                  <option key={p.id} value={p.id}>
                    Plan #{plans.length - idx} ({p.status})
                  </option>
                ))}
              </select>
            )}

            {lastUserPrompt && (
              <button
                type="button"
                className="ui-btn"
                disabled={isSending}
                onClick={() => void sendPrompt(lastUserPrompt)}
              >
                Regenerate
              </button>
            )}

            {activeConversationId && (
              <button
                type="button"
                className="ui-btn"
                disabled={isSending || isPlanBusy || messages.length === 0}
                onClick={() => setPendingClearConfirm(true)}
              >
                Clear
              </button>
            )}

            {activeConversation && (
              <button
                type="button"
                className="ui-btn ui-btn--danger"
                disabled={isSending || isPlanBusy}
                onClick={() => setPendingDeleteConfirm(activeConversation)}
              >
                Delete Thread
              </button>
            )}
          </div>
        </header>

        {providerHasError && activeProvider?.connection_message && (
          <div className="assistant-page__error" role="status">
            <strong>Provider ({activeProvider.connection_status}):</strong>{' '}
            {activeProvider.connection_message}
          </div>
        )}

        {errorBanner && (
          <div className="assistant-page__error" role="alert">
            {errorBanner}
          </div>
        )}

        <div
          ref={messagesScrollRef}
          className="assistant-page__messages"
          onScroll={handleMessagesScroll}
        >
          {isLoadingMessages && messages.length === 0 ? (
            <ConversationSkeleton />
          ) : messages.length === 0 ? (
            <div className="assistant-page__empty">
              <h3>New Session</h3>
              <div className="assistant-page__chips">
                {SAMPLE_PROMPTS.map((sample) => (
                  <button
                    key={sample}
                    type="button"
                    className="assistant-page__chip"
                    onClick={() => void sendPrompt(sample)}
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
                className={`assistant-page__bubble ${
                  msg.role === 'user'
                    ? 'assistant-page__bubble--user'
                    : 'assistant-page__bubble--assistant'
                }`}
              >
                <div className="assistant-page__bubble-role mono">
                  <span>
                    {msg.role.toUpperCase()} · {new Date(msg.created_at).toLocaleTimeString()}
                  </span>
                  <button
                    type="button"
                    className="ui-btn ui-btn--ghost"
                    onClick={() => handleCopyMessage(msg)}
                  >
                    {copiedMessageId === msg.id ? 'Copied' : 'Copy Response'}
                  </button>
                </div>
                <MarkdownContent content={msg.content} />
              </article>
            ))
          )}

          {showJumpToLatest && (
            <button
              type="button"
              className="ui-btn ui-btn--primary assistant-page__jump-btn"
              onClick={() => scrollToBottom('smooth')}
            >
              Jump to latest
            </button>
          )}
        </div>

        {(isSending || stageMessage) && (
          <div className="assistant-page__thinking mono" role="status" aria-live="polite">
            <span className="assistant-page__dots" aria-hidden="true">
              <span className="assistant-page__dot" />
              <span className="assistant-page__dot" />
              <span className="assistant-page__dot" />
            </span>
            <span>{stageMessage ?? 'Processing instruction...'}</span>
          </div>
        )}

        <form
          className="assistant-page__composer"
          onSubmit={(e) => {
            e.preventDefault();
            void sendPrompt(promptInput);
          }}
        >
          <textarea
            ref={composerRef}
            className="assistant-page__input"
            aria-label="Message input"
            placeholder="Describe a task, ask a question, or revise the plan..."
            value={promptInput}
            onChange={(e) => setPromptInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                void sendPrompt(promptInput);
              }
            }}
          />
          <div className="assistant-page__composer-btns">
            {isSending && (
              <button
                type="button"
                className="assistant-page__stop-btn"
                onClick={handleStopGeneration}
              >
                Stop
              </button>
            )}
            <button
              type="submit"
              className="assistant-page__send-btn"
              disabled={isSending || !promptInput.trim()}
            >
              {isSending ? 'Planning...' : 'Send'}
            </button>
          </div>
        </form>
      </section>

      {activePlan ? (
        <PlanPreview
          plan={activePlan}
          execution={execution}
          executionLogs={auditLogs}
          executionHistory={executionLogs}
          isBusy={isPlanBusy}
          isExecutionBusy={isExecutionBusy}
          onRefresh={(id) => void handleRefreshPlan(id)}
          onValidate={(id) => void handleValidatePlan(id)}
          onCancel={(id) => void handleCancelPlan(id)}
          onStartExecution={(planId) => {
            if (activePlan.id === planId) {
              setPendingStartConfirm(activePlan);
            }
          }}
          onCancelExecution={(id) => void handleCancelExecution(id)}
          onSelectHistoryExecution={(id) => void handleSelectHistoryExecution(id)}
          onReviewApproval={(id) => void handleReviewApproval(id)}
          onRequestClarification={(question) => {
            setPromptInput(question ? 'Clarification: ' : 'Revise plan: ');
            composerRef.current?.focus();
          }}
        />
      ) : (
        <aside className="assistant-page__chat" aria-label="Structured plan inspector">
          <div className="assistant-page__messages">
            <EmptyState
              title="Plan Preview"
              description="Submit an instruction to inspect validated steps, risk tiers, and policy approvals."
            />
          </div>
        </aside>
      )}

      <ConfirmDialog
        open={pendingClearConfirm}
        title="Clear Conversation Messages"
        description="Remove all messages in this thread while preserving past execution audit logs?"
        confirmLabel="Clear Messages"
        variant="danger"
        isSubmitting={isPlanBusy}
        onConfirm={() => void handleConfirmClear()}
        onCancel={() => setPendingClearConfirm(false)}
      />

      <ConfirmDialog
        open={pendingDeleteConfirm !== null}
        title="Delete Conversation Thread"
        description={
          pendingDeleteConfirm
            ? `Remove "${pendingDeleteConfirm.title}"? If executions exist, it will be archived safely to protect audit integrity.`
            : ''
        }
        confirmLabel="Delete Thread"
        variant="danger"
        isSubmitting={isPlanBusy}
        onConfirm={() => void handleConfirmDeleteConversation()}
        onCancel={() => setPendingDeleteConfirm(null)}
      />

      <ConfirmDialog
        open={pendingStartConfirm !== null}
        title="Start Plan Execution"
        description={
          pendingStartConfirm
            ? `Execute "${pendingStartConfirm.summary}" through AutomationEngine? Steps flagged for approval will pause automatically until explicitly approved.`
            : ''
        }
        confirmLabel="Start Execution"
        isSubmitting={isExecutionBusy}
        onConfirm={() => {
          if (pendingStartConfirm) {
            void handleStartExecutionConfirmed(pendingStartConfirm.id);
          }
        }}
        onCancel={() => setPendingStartConfirm(null)}
      />

      <ApprovalDialog
        approval={approvalModal}
        isSubmitting={isApprovalSubmitting}
        onApprove={(id) => void handleApproveFromModal(id)}
        onReject={(id, reason) => void handleRejectFromModal(id, reason)}
        onClose={() => setApprovalModal(null)}
      />
    </div>
  );
}
