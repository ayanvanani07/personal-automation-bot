import type {
  AIConfiguration,
  AIConfigurationUpdatePayload,
  AIConnectionTestResponse,
  AIGeneratePayload,
  AIGenerateResponse,
  AIModelsListResponse,
  AIOllamaModelDeleteResponse,
  AIOllamaModelPullResponse,
  AIOllamaPullJobResponse,
  AIPlanItem,
  AIProviderPatchPayload,
  AIProviderStatus,
  AIStreamEventFrame,
  ApprovalItem,
  ApprovalStatus,
  AutomationExecutionDetailItem,
  AutomationExecutionItem,
  BrowserArtifactListResponse,
  BrowserPageContentItem,
  BrowserPageInfoItem,
  BrowserSessionItem,
  CalendarEventEntry,
  CalendarListEntry,
  ChatOrchestrationResponse,
  ConversationClearResponse,
  ConversationDeleteResponse,
  ConversationItem,
  CredentialItem,
  CustomApplicationPayload,
  DatabaseBackupItem,
  DatabaseRestoreResponse,
  DesktopSessionStatusItem,
  ExecutionCreatePayload,
  ExecutionLogItem,
  ExecutionStatus,
  FilesystemSummaryItem,
  GitHubIssueEntry,
  GitHubPullRequestEntry,
  GitHubRepositoryEntry,
  GmailMessageDetailItem,
  GmailMessageSummaryItem,
  HealthResponse,
  IntegrationConnectionItem,
  IntegrationDisconnectResponse,
  IntegrationHealthItem,
  IntegrationOverviewResponse,
  IntegrationProvider,
  IntegrationProviderSummary,
  MemoryCategoriesResponse,
  MemoryCategory,
  MemoryCreatePayload,
  MemoryDetailItem,
  MemoryItem,
  MemorySearchResponse,
  MemorySettingsResponse,
  MemorySettingsUpdatePayload,
  MemoryStatisticsResponse,
  MemoryUpdatePayload,
  MessageItem,
  NaturalLanguageSchedulePayload,
  OAuthCallbackPayload,
  OAuthStartPayload,
  OAuthStartResponse,
  PaginatedResponse,
  PlanValidationResponse,
  ReusableWorkflowItem,
  ScheduleAIProposalResponse,
  ScheduleConfirmProposalPayload,
  ScheduleCreatePayload,
  ScheduleDeleteResponse,
  ScheduleExecutionItem,
  ScheduleExecutionStatus,
  ScheduleItem,
  ScheduleListResponse,
  ScheduleNextRunResponse,
  ScheduleStatus,
  ScheduleTriggerType,
  ScheduleUpdatePayload,
  ScheduleValidatePayload,
  ScheduleValidateResponse,
  SettingItem,
  SettingPutPayload,
  SystemDiagnosticsResponse,
  SystemStatusResponse,
  TaskItem,
  ToolExecuteResponse,
  ToolItem,
  WindowInfoItem,
  WindowsApplicationItem,
  WindowsCatalogResponse,
  WorkflowAnalyticsResponse,
  WorkflowFeedbackItem,
  WorkflowFeedbackRating,
  WorkflowIntelligenceOverviewResponse,
  WorkflowPatternItem,
  WorkflowRecommendationItem,
  WorkflowRecommendationStatus,
  WorkflowRunResponse,
} from '@/types/api';

import { API_CONFIG } from './api-config';
import { normalizeUnknownApiError, parseApiErrorResponse } from './api-errors';

async function requestJson<T>(
  endpoint: string,
  init?: RequestInit,
  timeoutOverrideMs?: number,
): Promise<T> {
  const controller = new AbortController();
  const effectiveTimeout = timeoutOverrideMs ?? API_CONFIG.timeoutMs;
  const externalSignal = init?.signal;
  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort();
    } else {
      externalSignal.addEventListener('abort', () => controller.abort(), { once: true });
    }
  }
  const timeoutHandle = window.setTimeout(() => controller.abort(), effectiveTimeout);

  try {
    const response = await fetch(`${API_CONFIG.baseUrl}${endpoint}`, {
      ...init,
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        ...init?.headers,
      },
      signal: controller.signal,
    });

    if (!response.ok) {
      throw await parseApiErrorResponse(response);
    }

    if (response.status === 204) {
      return undefined as T;
    }

    return (await response.json()) as T;
  } catch (error) {
    throw normalizeUnknownApiError(error);
  } finally {
    window.clearTimeout(timeoutHandle);
  }
}

export const apiClient = {
  getHealth: (): Promise<HealthResponse> => requestJson<HealthResponse>(API_CONFIG.endpoints.health),

  getSystemStatus: (): Promise<SystemStatusResponse> =>
    requestJson<SystemStatusResponse>(API_CONFIG.endpoints.systemStatus),

  getSystemDiagnostics: (): Promise<SystemDiagnosticsResponse> =>
    requestJson<SystemDiagnosticsResponse>(API_CONFIG.endpoints.systemDiagnostics),

  exportSystemDiagnostics: (): Promise<SystemDiagnosticsResponse> =>
    requestJson<SystemDiagnosticsResponse>(API_CONFIG.endpoints.systemDiagnosticsExport),

  listSystemBackups: (): Promise<DatabaseBackupItem[]> =>
    requestJson<DatabaseBackupItem[]>(API_CONFIG.endpoints.systemBackups),

  createSystemBackup: (): Promise<DatabaseBackupItem> =>
    requestJson<DatabaseBackupItem>(API_CONFIG.endpoints.systemBackups, { method: 'POST' }),

  restoreSystemBackup: (filename: string): Promise<DatabaseRestoreResponse> =>
    requestJson<DatabaseRestoreResponse>(
      `${API_CONFIG.endpoints.systemBackups}/${encodeURIComponent(filename)}/restore`,
      { method: 'POST' },
      30000,
    ),

  listSettings: (limit = 50, offset = 0): Promise<PaginatedResponse<SettingItem>> =>
    requestJson<PaginatedResponse<SettingItem>>(
      `${API_CONFIG.endpoints.settings}?limit=${limit}&offset=${offset}`,
    ),

  putSetting: (key: string, payload: SettingPutPayload): Promise<SettingItem> =>
    requestJson<SettingItem>(
      `${API_CONFIG.endpoints.settings}/${encodeURIComponent(key)}`,
      {
        method: 'PUT',
        body: JSON.stringify(payload),
      },
    ),

  listCredentials: (): Promise<CredentialItem[]> =>
    requestJson<CredentialItem[]>(API_CONFIG.endpoints.credentials),

  putCredential: (key: string, value: string): Promise<CredentialItem> =>
    requestJson<CredentialItem>(
      `${API_CONFIG.endpoints.credentials}/${encodeURIComponent(key)}`,
      {
        method: 'PUT',
        body: JSON.stringify({ value }),
      },
    ),

  deleteCredential: (key: string): Promise<void> =>
    requestJson<void>(`${API_CONFIG.endpoints.credentials}/${encodeURIComponent(key)}`, {
      method: 'DELETE',
    }),

  listApprovals: (
    status?: ApprovalStatus,
    limit = 50,
    offset = 0,
  ): Promise<PaginatedResponse<ApprovalItem>> => {
    const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    if (status) {
      params.set('status', status);
    }
    return requestJson<PaginatedResponse<ApprovalItem>>(
      `${API_CONFIG.endpoints.approvals}?${params.toString()}`,
    );
  },

  getApproval: (approvalId: string): Promise<ApprovalItem> =>
    requestJson<ApprovalItem>(`${API_CONFIG.endpoints.approvals}/${encodeURIComponent(approvalId)}`),

  approveRequest: (approvalId: string): Promise<ApprovalItem> =>
    requestJson<ApprovalItem>(
      `${API_CONFIG.endpoints.approvals}/${encodeURIComponent(approvalId)}/approve`,
      { method: 'POST' },
    ),

  rejectRequest: (approvalId: string, reason?: string): Promise<ApprovalItem> =>
    requestJson<ApprovalItem>(
      `${API_CONFIG.endpoints.approvals}/${encodeURIComponent(approvalId)}/reject`,
      {
        method: 'POST',
        body: JSON.stringify({ reason: reason ?? null }),
      },
    ),

  listTools: (limit = 100, offset = 0): Promise<PaginatedResponse<ToolItem>> =>
    requestJson<PaginatedResponse<ToolItem>>(
      `${API_CONFIG.endpoints.tools}?limit=${limit}&offset=${offset}`,
    ),

  updateTool: (toolName: string, payload: { enabled?: boolean }): Promise<ToolItem> =>
    requestJson<ToolItem>(`${API_CONFIG.endpoints.tools}/${encodeURIComponent(toolName)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),

  executeTool: (
    toolName: string,
    payload: {
      parameters: Record<string, unknown>;
      approval_id?: string | null;
      dry_run?: boolean;
    },
  ): Promise<ToolExecuteResponse> =>
    requestJson<ToolExecuteResponse>(
      `${API_CONFIG.endpoints.tools}/${encodeURIComponent(toolName)}/execute`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    ),

  listLogs: (limit = 30, offset = 0): Promise<PaginatedResponse<ExecutionLogItem>> =>
    requestJson<PaginatedResponse<ExecutionLogItem>>(
      `${API_CONFIG.endpoints.logs}?limit=${limit}&offset=${offset}`,
    ),

  listAIProviders: (): Promise<AIProviderStatus[]> =>
    requestJson<AIProviderStatus[]>(`${API_CONFIG.endpoints.ai}/providers`),

  patchAIProvider: (
    providerId: string,
    payload: AIProviderPatchPayload,
  ): Promise<AIProviderStatus> =>
    requestJson<AIProviderStatus>(
      `${API_CONFIG.endpoints.ai}/providers/${encodeURIComponent(providerId)}`,
      {
        method: 'PATCH',
        body: JSON.stringify(payload),
      },
    ),

  testAIProviderConnection: (providerId: string): Promise<AIConnectionTestResponse> =>
    requestJson<AIConnectionTestResponse>(
      `${API_CONFIG.endpoints.ai}/providers/${encodeURIComponent(providerId)}/test-connection`,
      { method: 'POST' },
      25000,
    ),

  connectAIProvider: (providerId: string): Promise<AIConnectionTestResponse> =>
    requestJson<AIConnectionTestResponse>(
      `${API_CONFIG.endpoints.ai}/providers/${encodeURIComponent(providerId)}/connect`,
      { method: 'POST' },
      25000,
    ),

  disconnectAIProvider: (providerId: string): Promise<AIProviderStatus> =>
    requestJson<AIProviderStatus>(
      `${API_CONFIG.endpoints.ai}/providers/${encodeURIComponent(providerId)}/disconnect`,
      { method: 'POST' },
    ),

  listAIModels: (providerId?: string, includeAll = false): Promise<AIModelsListResponse> => {
    const base = providerId
      ? `${API_CONFIG.endpoints.ai}/providers/${encodeURIComponent(providerId)}/models`
      : `${API_CONFIG.endpoints.ai}/models`;
    const path = includeAll ? `${base}?include_all=true` : base;
    return requestJson<AIModelsListResponse>(path, undefined, 25000);
  },

  pullOllamaModel: (
    model: string,
    confirmDownload: boolean,
  ): Promise<AIOllamaModelPullResponse> =>
    requestJson<AIOllamaModelPullResponse>(
      `${API_CONFIG.endpoints.ai}/providers/ollama/models/pull`,
      {
        method: 'POST',
        body: JSON.stringify({ model, confirm_download: confirmDownload }),
      },
      300000,
    ),

  startOllamaModelPull: (
    model: string,
    confirmDownload: boolean,
  ): Promise<AIOllamaPullJobResponse> =>
    requestJson<AIOllamaPullJobResponse>(
      `${API_CONFIG.endpoints.ai}/providers/ollama/models/pull/start`,
      {
        method: 'POST',
        body: JSON.stringify({ model, confirm_download: confirmDownload }),
      },
      25000,
    ),

  getOllamaPullJob: (pullId: string): Promise<AIOllamaPullJobResponse> =>
    requestJson<AIOllamaPullJobResponse>(
      `${API_CONFIG.endpoints.ai}/providers/ollama/models/pull/${encodeURIComponent(pullId)}`,
    ),

  listOllamaPullJobs: (): Promise<AIOllamaPullJobResponse[]> =>
    requestJson<AIOllamaPullJobResponse[]>(
      `${API_CONFIG.endpoints.ai}/providers/ollama/models/pull/jobs`,
    ),

  cancelOllamaPullJob: (pullId: string): Promise<AIOllamaPullJobResponse> =>
    requestJson<AIOllamaPullJobResponse>(
      `${API_CONFIG.endpoints.ai}/providers/ollama/models/pull/${encodeURIComponent(pullId)}/cancel`,
      { method: 'POST' },
    ),

  deleteOllamaModel: (
    model: string,
    confirmDelete: boolean,
  ): Promise<AIOllamaModelDeleteResponse> =>
    requestJson<AIOllamaModelDeleteResponse>(
      `${API_CONFIG.endpoints.ai}/providers/ollama/models/delete`,
      {
        method: 'POST',
        body: JSON.stringify({ model, confirm_delete: confirmDelete }),
      },
      30000,
    ),

  getAIConfiguration: (): Promise<AIConfiguration> =>
    requestJson<AIConfiguration>(`${API_CONFIG.endpoints.ai}/configuration`),

  updateAIConfiguration: (
    payload: AIConfigurationUpdatePayload,
  ): Promise<AIConfiguration> =>
    requestJson<AIConfiguration>(`${API_CONFIG.endpoints.ai}/configuration`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),

  generateAITest: (
    payload: AIGeneratePayload,
    signal?: AbortSignal,
  ): Promise<AIGenerateResponse> =>
    requestJson<AIGenerateResponse>(
      `${API_CONFIG.endpoints.ai}/generate`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
        signal,
      },
      65000,
    ),

  streamAITest: async (
    payload: AIGeneratePayload,
    onFrame: (frame: AIStreamEventFrame) => void,
    signal?: AbortSignal,
  ): Promise<void> => {
    let response: Response;
    try {
      response = await fetch(`${API_CONFIG.baseUrl}${API_CONFIG.endpoints.ai}/generate/stream`, {
        method: 'POST',
        headers: {
          Accept: 'text/event-stream',
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(payload),
        signal,
      });
    } catch (error) {
      throw normalizeUnknownApiError(error);
    }

    if (!response.ok) {
      throw await parseApiErrorResponse(response);
    }

    const reader = response.body?.getReader();
    if (!reader) {
      return;
    }

    const decoder = new TextDecoder();
    let buffer = '';
    let doneDelivered = false;
    while (true) {
      const { value, done } = await reader.read();
      if (done) {
        break;
      }
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop() ?? '';
      for (const rawLine of lines) {
        const line = rawLine.trim();
        if (!line.startsWith('data:')) {
          continue;
        }
        const jsonPart = line.slice(5).trim();
        if (!jsonPart || jsonPart === '[DONE]') {
          continue;
        }
        const parsed = JSON.parse(jsonPart) as AIStreamEventFrame;
        if (parsed.type === 'done') {
          if (doneDelivered) {
            continue;
          }
          doneDelivered = true;
        }
        onFrame(parsed);
      }
    }
  },

  listConversations: (
    limit = 30,
    offset = 0,
    status: 'active' | 'archived' = 'active',
  ): Promise<PaginatedResponse<ConversationItem>> =>
    requestJson<PaginatedResponse<ConversationItem>>(
      `${API_CONFIG.endpoints.conversations}?status=${encodeURIComponent(status)}&limit=${limit}&offset=${offset}`,
    ),

  createConversation: (title: string): Promise<ConversationItem> =>
    requestJson<ConversationItem>(API_CONFIG.endpoints.conversations, {
      method: 'POST',
      body: JSON.stringify({ title }),
    }),

  clearConversation: (conversationId: string): Promise<ConversationClearResponse> =>
    requestJson<ConversationClearResponse>(
      `${API_CONFIG.endpoints.conversations}/${encodeURIComponent(conversationId)}/clear`,
      { method: 'POST' },
    ),

  deleteConversation: (conversationId: string): Promise<ConversationDeleteResponse> =>
    requestJson<ConversationDeleteResponse>(
      `${API_CONFIG.endpoints.conversations}/${encodeURIComponent(conversationId)}`,
      { method: 'DELETE' },
    ),

  listTasks: (limit = 50, offset = 0): Promise<PaginatedResponse<TaskItem>> =>
    requestJson<PaginatedResponse<TaskItem>>(`/tasks?limit=${limit}&offset=${offset}`),

  listConversationMessages: (
    conversationId: string,
    limit = 100,
    offset = 0,
  ): Promise<PaginatedResponse<MessageItem>> =>
    requestJson<PaginatedResponse<MessageItem>>(
      `${API_CONFIG.endpoints.conversations}/${encodeURIComponent(conversationId)}/messages?limit=${limit}&offset=${offset}`,
    ),

  aiChat: (
    payload: {
      message: string;
      conversation_id?: string | null;
      title?: string | null;
      provider_id?: string | null;
      model_id?: string | null;
    },
    signal?: AbortSignal,
  ): Promise<ChatOrchestrationResponse> =>
    requestJson<ChatOrchestrationResponse>(
      `${API_CONFIG.endpoints.ai}/chat`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
        signal,
      },
      125000,
    ),

  aiContinueConversation: (
    conversationId: string,
    message: string,
    signal?: AbortSignal,
  ): Promise<ChatOrchestrationResponse> =>
    requestJson<ChatOrchestrationResponse>(
      `${API_CONFIG.endpoints.ai}/conversations/${encodeURIComponent(conversationId)}/continue`,
      {
        method: 'POST',
        body: JSON.stringify({ message }),
        signal,
      },
      125000,
    ),

  listAIPlans: (
    conversationId?: string,
    limit = 20,
    offset = 0,
  ): Promise<PaginatedResponse<AIPlanItem>> => {
    const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    if (conversationId) {
      params.set('conversation_id', conversationId);
    }
    return requestJson<PaginatedResponse<AIPlanItem>>(
      `${API_CONFIG.endpoints.ai}/plans?${params.toString()}`,
    );
  },

  getAIPlan: (planId: string): Promise<AIPlanItem> =>
    requestJson<AIPlanItem>(`${API_CONFIG.endpoints.ai}/plans/${encodeURIComponent(planId)}`),

  validateAIPlan: (planId: string): Promise<PlanValidationResponse> =>
    requestJson<PlanValidationResponse>(
      `${API_CONFIG.endpoints.ai}/plans/${encodeURIComponent(planId)}/validate`,
      { method: 'POST' },
    ),

  cancelAIPlan: (planId: string): Promise<AIPlanItem> =>
    requestJson<AIPlanItem>(
      `${API_CONFIG.endpoints.ai}/plans/${encodeURIComponent(planId)}/cancel`,
      { method: 'POST' },
    ),

  createExecution: (
    payload: ExecutionCreatePayload,
  ): Promise<AutomationExecutionDetailItem> =>
    requestJson<AutomationExecutionDetailItem>(
      API_CONFIG.endpoints.executions,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
      125000,
    ),

  listExecutions: (params?: {
    status?: ExecutionStatus;
    conversationId?: string;
    planId?: string;
    limit?: number;
    offset?: number;
  }): Promise<PaginatedResponse<AutomationExecutionItem>> => {
    const query = new URLSearchParams({
      limit: String(params?.limit ?? 20),
      offset: String(params?.offset ?? 0),
    });
    if (params?.status) {
      query.set('status', params.status);
    }
    if (params?.conversationId) {
      query.set('conversation_id', params.conversationId);
    }
    if (params?.planId) {
      query.set('plan_id', params.planId);
    }
    return requestJson<PaginatedResponse<AutomationExecutionItem>>(
      `${API_CONFIG.endpoints.executions}?${query.toString()}`,
    );
  },

  getExecution: (executionId: string): Promise<AutomationExecutionDetailItem> =>
    requestJson<AutomationExecutionDetailItem>(
      `${API_CONFIG.endpoints.executions}/${encodeURIComponent(executionId)}`,
    ),

  resumeExecution: (
    executionId: string,
    approvalIds: Record<string, string> = {},
  ): Promise<AutomationExecutionDetailItem> =>
    requestJson<AutomationExecutionDetailItem>(
      `${API_CONFIG.endpoints.executions}/${encodeURIComponent(executionId)}/resume`,
      {
        method: 'POST',
        body: JSON.stringify({ approval_ids: approvalIds }),
      },
      125000,
    ),

  cancelExecution: (
    executionId: string,
    reason?: string,
  ): Promise<AutomationExecutionDetailItem> =>
    requestJson<AutomationExecutionDetailItem>(
      `${API_CONFIG.endpoints.executions}/${encodeURIComponent(executionId)}/cancel`,
      {
        method: 'POST',
        body: JSON.stringify({ reason: reason ?? null }),
      },
    ),

  retryExecution: (
    executionId: string,
    stepIds?: string[],
  ): Promise<AutomationExecutionDetailItem> =>
    requestJson<AutomationExecutionDetailItem>(
      `${API_CONFIG.endpoints.executions}/${encodeURIComponent(executionId)}/retry`,
      {
        method: 'POST',
        body: JSON.stringify({
          step_ids: stepIds ?? null,
          confirm_safe_retry: true,
        }),
      },
      125000,
    ),

  listExecutionLogs: (
    executionId: string,
    limit = 30,
    offset = 0,
  ): Promise<PaginatedResponse<ExecutionLogItem>> =>
    requestJson<PaginatedResponse<ExecutionLogItem>>(
      `${API_CONFIG.endpoints.executions}/${encodeURIComponent(executionId)}/logs?limit=${limit}&offset=${offset}`,
    ),

  deleteExecution: (
    executionId: string,
  ): Promise<{ deleted: boolean; execution_id: string }> =>
    requestJson<{ deleted: boolean; execution_id: string }>(
      `${API_CONFIG.endpoints.executions}/${encodeURIComponent(executionId)}`,
      { method: 'DELETE' },
    ),

  getDesktopSession: (): Promise<DesktopSessionStatusItem> =>
    requestJson<DesktopSessionStatusItem>(`${API_CONFIG.endpoints.windows}/session`),

  listWindowsApplications: (refresh = false): Promise<WindowsCatalogResponse> =>
    requestJson<WindowsCatalogResponse>(
      `${API_CONFIG.endpoints.windows}/applications?refresh=${String(refresh)}`,
    ),

  refreshWindowsApplications: (): Promise<WindowsCatalogResponse> =>
    requestJson<WindowsCatalogResponse>(
      `${API_CONFIG.endpoints.windows}/applications/refresh`,
      { method: 'POST' },
    ),

  registerCustomApplication: (
    payload: CustomApplicationPayload,
  ): Promise<WindowsApplicationItem> =>
    requestJson<WindowsApplicationItem>(
      `${API_CONFIG.endpoints.windows}/applications/custom`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    ),

  deleteCustomApplication: (appId: string): Promise<void> =>
    requestJson<void>(
      `${API_CONFIG.endpoints.windows}/applications/custom/${encodeURIComponent(appId)}`,
      { method: 'DELETE' },
    ),

  listVisibleWindows: (filters?: {
    titleContains?: string;
    processName?: string;
  }): Promise<WindowInfoItem[]> => {
    const query = new URLSearchParams();
    if (filters?.titleContains) {
      query.set('title_contains', filters.titleContains);
    }
    if (filters?.processName) {
      query.set('process_name', filters.processName);
    }
    const qs = query.toString();
    return requestJson<WindowInfoItem[]>(
      `${API_CONFIG.endpoints.windows}/windows${qs ? `?${qs}` : ''}`,
    );
  },

  getFilesystemSummary: (path = '.'): Promise<FilesystemSummaryItem> =>
    requestJson<FilesystemSummaryItem>(
      `${API_CONFIG.endpoints.windows}/filesystem/summary?path=${encodeURIComponent(path)}`,
    ),

  listBrowserSessions: (): Promise<BrowserSessionItem[]> =>
    requestJson<BrowserSessionItem[]>(`${API_CONFIG.endpoints.browser}/sessions`),

  createBrowserSession: (payload: {
    session_name?: string;
    headless?: boolean | null;
  }): Promise<BrowserSessionItem> =>
    requestJson<BrowserSessionItem>(
      `${API_CONFIG.endpoints.browser}/sessions`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
      25000,
    ),

  getBrowserSession: (sessionId: string): Promise<BrowserSessionItem> =>
    requestJson<BrowserSessionItem>(
      `${API_CONFIG.endpoints.browser}/sessions/${encodeURIComponent(sessionId)}`,
    ),

  closeBrowserSession: (sessionId: string): Promise<BrowserSessionItem> =>
    requestJson<BrowserSessionItem>(
      `${API_CONFIG.endpoints.browser}/sessions/${encodeURIComponent(sessionId)}`,
      { method: 'DELETE' },
    ),

  createBrowserPage: (sessionId: string, url?: string): Promise<BrowserPageInfoItem> =>
    requestJson<BrowserPageInfoItem>(
      `${API_CONFIG.endpoints.browser}/sessions/${encodeURIComponent(sessionId)}/pages`,
      {
        method: 'POST',
        body: JSON.stringify({ url: url ?? null }),
      },
      25000,
    ),

  activateBrowserPage: (sessionId: string, pageId: string): Promise<BrowserSessionItem> =>
    requestJson<BrowserSessionItem>(
      `${API_CONFIG.endpoints.browser}/sessions/${encodeURIComponent(sessionId)}/pages/${encodeURIComponent(pageId)}/activate`,
      { method: 'POST' },
    ),

  closeBrowserPage: (sessionId: string, pageId: string): Promise<BrowserSessionItem> =>
    requestJson<BrowserSessionItem>(
      `${API_CONFIG.endpoints.browser}/sessions/${encodeURIComponent(sessionId)}/pages/${encodeURIComponent(pageId)}`,
      { method: 'DELETE' },
    ),

  inspectBrowserPageContent: (
    sessionId: string,
    pageId?: string,
  ): Promise<BrowserPageContentItem> => {
    const query = pageId ? `?page_id=${encodeURIComponent(pageId)}` : '';
    return requestJson<BrowserPageContentItem>(
      `${API_CONFIG.endpoints.browser}/sessions/${encodeURIComponent(sessionId)}/content${query}`,
      undefined,
      20000,
    );
  },

  listBrowserArtifacts: (): Promise<BrowserArtifactListResponse> =>
    requestJson<BrowserArtifactListResponse>(`${API_CONFIG.endpoints.browser}/artifacts`),

  resolveBrowserArtifactUrl: (artifactUrl: string): string =>
    new URL(artifactUrl, API_CONFIG.baseUrl).toString(),

  listSchedules: (params?: {
    status?: ScheduleStatus;
    triggerType?: ScheduleTriggerType;
    limit?: number;
    offset?: number;
  }): Promise<ScheduleListResponse> => {
    const query = new URLSearchParams({
      limit: String(params?.limit ?? 50),
      offset: String(params?.offset ?? 0),
    });
    if (params?.status) {
      query.set('status', params.status);
    }
    if (params?.triggerType) {
      query.set('trigger_type', params.triggerType);
    }
    return requestJson<ScheduleListResponse>(
      `${API_CONFIG.endpoints.schedules}?${query.toString()}`,
    );
  },

  getSchedule: (scheduleId: string): Promise<ScheduleItem> =>
    requestJson<ScheduleItem>(
      `${API_CONFIG.endpoints.schedules}/${encodeURIComponent(scheduleId)}`,
    ),

  createSchedule: (payload: ScheduleCreatePayload): Promise<ScheduleItem> =>
    requestJson<ScheduleItem>(API_CONFIG.endpoints.schedules, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  updateSchedule: (scheduleId: string, payload: ScheduleUpdatePayload): Promise<ScheduleItem> =>
    requestJson<ScheduleItem>(
      `${API_CONFIG.endpoints.schedules}/${encodeURIComponent(scheduleId)}`,
      {
        method: 'PUT',
        body: JSON.stringify(payload),
      },
    ),

  validateSchedule: (payload: ScheduleValidatePayload): Promise<ScheduleValidateResponse> =>
    requestJson<ScheduleValidateResponse>(`${API_CONFIG.endpoints.schedules}/validate`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  pauseSchedule: (scheduleId: string): Promise<ScheduleItem> =>
    requestJson<ScheduleItem>(
      `${API_CONFIG.endpoints.schedules}/${encodeURIComponent(scheduleId)}/pause`,
      { method: 'POST' },
    ),

  resumeSchedule: (scheduleId: string): Promise<ScheduleItem> =>
    requestJson<ScheduleItem>(
      `${API_CONFIG.endpoints.schedules}/${encodeURIComponent(scheduleId)}/resume`,
      { method: 'POST' },
    ),

  enableSchedule: (scheduleId: string): Promise<ScheduleItem> =>
    requestJson<ScheduleItem>(
      `${API_CONFIG.endpoints.schedules}/${encodeURIComponent(scheduleId)}/enable`,
      { method: 'POST' },
    ),

  disableSchedule: (scheduleId: string): Promise<ScheduleItem> =>
    requestJson<ScheduleItem>(
      `${API_CONFIG.endpoints.schedules}/${encodeURIComponent(scheduleId)}/disable`,
      { method: 'POST' },
    ),

  cancelSchedule: (scheduleId: string): Promise<ScheduleItem> =>
    requestJson<ScheduleItem>(
      `${API_CONFIG.endpoints.schedules}/${encodeURIComponent(scheduleId)}/cancel`,
      { method: 'POST' },
    ),

  triggerScheduleNow: (scheduleId: string): Promise<ScheduleExecutionItem> =>
    requestJson<ScheduleExecutionItem>(
      `${API_CONFIG.endpoints.schedules}/${encodeURIComponent(scheduleId)}/trigger`,
      { method: 'POST' },
      125000,
    ),

  triggerDueSchedules: (): Promise<ScheduleExecutionItem[]> =>
    requestJson<ScheduleExecutionItem[]>(
      `${API_CONFIG.endpoints.schedules}/trigger-due`,
      { method: 'POST' },
      125000,
    ),

  deleteSchedule: (scheduleId: string): Promise<ScheduleDeleteResponse> =>
    requestJson<ScheduleDeleteResponse>(
      `${API_CONFIG.endpoints.schedules}/${encodeURIComponent(scheduleId)}`,
      { method: 'DELETE' },
    ),

  getScheduleNextRun: (scheduleId: string, count = 5): Promise<ScheduleNextRunResponse> =>
    requestJson<ScheduleNextRunResponse>(
      `${API_CONFIG.endpoints.schedules}/${encodeURIComponent(scheduleId)}/next-run?count=${count}`,
    ),

  listScheduleExecutions: (params?: {
    scheduleId?: string;
    status?: ScheduleExecutionStatus;
    limit?: number;
    offset?: number;
  }): Promise<PaginatedResponse<ScheduleExecutionItem>> => {
    const query = new URLSearchParams({
      limit: String(params?.limit ?? 50),
      offset: String(params?.offset ?? 0),
    });
    if (params?.status) {
      query.set('status', params.status);
    }
    const base = params?.scheduleId
      ? `${API_CONFIG.endpoints.schedules}/${encodeURIComponent(params.scheduleId)}/executions`
      : `${API_CONFIG.endpoints.schedules}/executions`;
    return requestJson<PaginatedResponse<ScheduleExecutionItem>>(`${base}?${query.toString()}`);
  },

  proposeSchedule: (payload: NaturalLanguageSchedulePayload): Promise<ScheduleAIProposalResponse> =>
    requestJson<ScheduleAIProposalResponse>(
      `${API_CONFIG.endpoints.schedules}/propose`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
      125000,
    ),

  confirmScheduleProposal: (payload: ScheduleConfirmProposalPayload): Promise<ScheduleItem> =>
    requestJson<ScheduleItem>(`${API_CONFIG.endpoints.schedules}/confirm`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  listIntegrations: (): Promise<IntegrationOverviewResponse> =>
    requestJson<IntegrationOverviewResponse>(API_CONFIG.endpoints.integrations),

  getIntegrationProvider: (provider: IntegrationProvider): Promise<IntegrationProviderSummary> =>
    requestJson<IntegrationProviderSummary>(
      `${API_CONFIG.endpoints.integrations}/${encodeURIComponent(provider)}`,
    ),

  checkIntegrationHealth: (
    provider: IntegrationProvider,
    connectionId?: string,
  ): Promise<IntegrationHealthItem[]> => {
    const query = connectionId ? `?connection_id=${encodeURIComponent(connectionId)}` : '';
    return requestJson<IntegrationHealthItem[]>(
      `${API_CONFIG.endpoints.integrations}/${encodeURIComponent(provider)}/health${query}`,
    );
  },

  startIntegrationOAuth: (
    provider: IntegrationProvider,
    payload: OAuthStartPayload = {},
  ): Promise<OAuthStartResponse> =>
    requestJson<OAuthStartResponse>(
      `${API_CONFIG.endpoints.integrations}/oauth/${encodeURIComponent(provider)}/start`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    ),

  completeIntegrationOAuthCallback: (
    provider: IntegrationProvider,
    payload: OAuthCallbackPayload,
  ): Promise<IntegrationConnectionItem> =>
    requestJson<IntegrationConnectionItem>(
      `${API_CONFIG.endpoints.integrations}/oauth/${encodeURIComponent(provider)}/callback`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
      25000,
    ),

  reconnectIntegration: (
    provider: IntegrationProvider,
    connectionId?: string,
    payload?: OAuthStartPayload,
  ): Promise<OAuthStartResponse> => {
    const query = connectionId ? `?connection_id=${encodeURIComponent(connectionId)}` : '';
    return requestJson<OAuthStartResponse>(
      `${API_CONFIG.endpoints.integrations}/${encodeURIComponent(provider)}/reconnect${query}`,
      {
        method: 'POST',
        body: payload ? JSON.stringify(payload) : undefined,
      },
    );
  },

  disconnectIntegration: (
    provider: IntegrationProvider,
    connectionId: string,
  ): Promise<IntegrationDisconnectResponse> =>
    requestJson<IntegrationDisconnectResponse>(
      `${API_CONFIG.endpoints.integrations}/${encodeURIComponent(provider)}/connections/${encodeURIComponent(connectionId)}`,
      { method: 'DELETE' },
    ),

  listGmailMessages: (params?: {
    connectionId?: string;
    unreadOnly?: boolean;
    q?: string;
    maxResults?: number;
  }): Promise<{ messages: GmailMessageSummaryItem[]; untrusted_source: boolean }> => {
    const query = new URLSearchParams({
      max_results: String(params?.maxResults ?? 15),
    });
    if (params?.connectionId) {
      query.set('connection_id', params.connectionId);
    }
    if (params?.q && params.q.trim()) {
      query.set('q', params.q.trim());
      return requestJson<{ messages: GmailMessageSummaryItem[]; untrusted_source: boolean }>(
        `${API_CONFIG.endpoints.integrations}/gmail/messages/search?${query.toString()}`,
      );
    }
    if (params?.unreadOnly) {
      query.set('unread_only', 'true');
    }
    return requestJson<{ messages: GmailMessageSummaryItem[]; untrusted_source: boolean }>(
      `${API_CONFIG.endpoints.integrations}/gmail/messages?${query.toString()}`,
    );
  },

  getGmailMessage: (
    messageId: string,
    connectionId?: string,
  ): Promise<{ message: GmailMessageDetailItem; untrusted_source: boolean }> => {
    const qs = connectionId ? `?connection_id=${encodeURIComponent(connectionId)}` : '';
    return requestJson<{ message: GmailMessageDetailItem; untrusted_source: boolean }>(
      `${API_CONFIG.endpoints.integrations}/gmail/messages/${encodeURIComponent(messageId)}${qs}`,
    );
  },

  createGmailDraft: (payload: {
    to: string[];
    subject: string;
    body_text: string;
    connection_id?: string | null;
  }): Promise<{ draft_id: string }> =>
    requestJson<{ draft_id: string }>(`${API_CONFIG.endpoints.integrations}/gmail/drafts`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  listCalendarCalendars: (
    connectionId?: string,
  ): Promise<{ calendars: CalendarListEntry[] }> => {
    const qs = connectionId ? `?connection_id=${encodeURIComponent(connectionId)}` : '';
    return requestJson<{ calendars: CalendarListEntry[] }>(
      `${API_CONFIG.endpoints.integrations}/google_calendar/calendars${qs}`,
    );
  },

  listCalendarEvents: (params?: {
    connectionId?: string;
    calendarId?: string;
    q?: string;
    maxResults?: number;
  }): Promise<{ events: CalendarEventEntry[]; untrusted_source: boolean }> => {
    const query = new URLSearchParams({
      calendar_id: params?.calendarId ?? 'primary',
      max_results: String(params?.maxResults ?? 20),
    });
    if (params?.connectionId) {
      query.set('connection_id', params.connectionId);
    }
    if (params?.q && params.q.trim()) {
      query.set('q', params.q.trim());
    }
    return requestJson<{ events: CalendarEventEntry[]; untrusted_source: boolean }>(
      `${API_CONFIG.endpoints.integrations}/google_calendar/events?${query.toString()}`,
    );
  },

  listGitHubRepositories: (params?: {
    connectionId?: string;
    q?: string;
    perPage?: number;
  }): Promise<{ repositories: GitHubRepositoryEntry[]; untrusted_source: boolean }> => {
    const query = new URLSearchParams({ per_page: String(params?.perPage ?? 20) });
    if (params?.connectionId) {
      query.set('connection_id', params.connectionId);
    }
    if (params?.q && params.q.trim()) {
      query.set('q', params.q.trim());
    }
    return requestJson<{ repositories: GitHubRepositoryEntry[]; untrusted_source: boolean }>(
      `${API_CONFIG.endpoints.integrations}/github/repositories?${query.toString()}`,
    );
  },

  listGitHubIssues: (
    repositorySlug: string,
    state: 'open' | 'closed' | 'all' = 'open',
    connectionId?: string,
  ): Promise<{ issues: GitHubIssueEntry[]; untrusted_source: boolean }> => {
    const [owner, repo] = repositorySlug.split('/');
    const query = new URLSearchParams({ state });
    if (connectionId) {
      query.set('connection_id', connectionId);
    }
    return requestJson<{ issues: GitHubIssueEntry[]; untrusted_source: boolean }>(
      `${API_CONFIG.endpoints.integrations}/github/repositories/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/issues?${query.toString()}`,
    );
  },

  listGitHubPullRequests: (
    repositorySlug: string,
    state: 'open' | 'closed' | 'all' = 'open',
    connectionId?: string,
  ): Promise<{ pull_requests: GitHubPullRequestEntry[]; untrusted_source: boolean }> => {
    const [owner, repo] = repositorySlug.split('/');
    const query = new URLSearchParams({ state });
    if (connectionId) {
      query.set('connection_id', connectionId);
    }
    return requestJson<{ pull_requests: GitHubPullRequestEntry[]; untrusted_source: boolean }>(
      `${API_CONFIG.endpoints.integrations}/github/repositories/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/pulls?${query.toString()}`,
    );
  },

  listMemories: (params?: {
    category?: MemoryCategory;
    approved?: boolean;
    archived?: boolean;
    q?: string;
    limit?: number;
    offset?: number;
  }): Promise<PaginatedResponse<MemoryItem>> => {
    const query = new URLSearchParams({
      limit: String(params?.limit ?? 50),
      offset: String(params?.offset ?? 0),
    });
    if (params?.category) {
      query.set('category', params.category);
    }
    if (params?.approved !== undefined) {
      query.set('approved', String(params.approved));
    }
    if (params?.archived !== undefined) {
      query.set('archived', String(params.archived));
    }
    if (params?.q && params.q.trim()) {
      query.set('q', params.q.trim());
    }
    return requestJson<PaginatedResponse<MemoryItem>>(
      `${API_CONFIG.endpoints.memory}?${query.toString()}`,
    );
  },

  getMemory: (memoryId: string): Promise<MemoryDetailItem> =>
    requestJson<MemoryDetailItem>(`${API_CONFIG.endpoints.memory}/${encodeURIComponent(memoryId)}`),

  createMemory: (payload: MemoryCreatePayload): Promise<MemoryItem> =>
    requestJson<MemoryItem>(API_CONFIG.endpoints.memory, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  updateMemory: (memoryId: string, payload: MemoryUpdatePayload): Promise<MemoryItem> =>
    requestJson<MemoryItem>(`${API_CONFIG.endpoints.memory}/${encodeURIComponent(memoryId)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),

  deleteMemory: (memoryId: string): Promise<{ deleted: boolean; memory_id: string }> =>
    requestJson<{ deleted: boolean; memory_id: string }>(
      `${API_CONFIG.endpoints.memory}/${encodeURIComponent(memoryId)}`,
      { method: 'DELETE' },
    ),

  archiveMemory: (memoryId: string): Promise<MemoryItem> =>
    requestJson<MemoryItem>(
      `${API_CONFIG.endpoints.memory}/${encodeURIComponent(memoryId)}/archive`,
      { method: 'POST' },
    ),

  restoreMemory: (memoryId: string): Promise<MemoryItem> =>
    requestJson<MemoryItem>(
      `${API_CONFIG.endpoints.memory}/${encodeURIComponent(memoryId)}/restore`,
      { method: 'POST' },
    ),

  searchMemories: (
    q: string,
    category?: MemoryCategory,
    includeUnapproved = false,
  ): Promise<MemorySearchResponse> => {
    const query = new URLSearchParams({
      q,
      include_unapproved: String(includeUnapproved),
    });
    if (category) {
      query.set('category', category);
    }
    return requestJson<MemorySearchResponse>(
      `${API_CONFIG.endpoints.memory}/search?${query.toString()}`,
    );
  },

  getMemoryCategories: (): Promise<MemoryCategoriesResponse> =>
    requestJson<MemoryCategoriesResponse>(`${API_CONFIG.endpoints.memory}/categories`),

  getMemoryStatistics: (): Promise<MemoryStatisticsResponse> =>
    requestJson<MemoryStatisticsResponse>(`${API_CONFIG.endpoints.memory}/statistics`),

  getMemorySettings: (): Promise<MemorySettingsResponse> =>
    requestJson<MemorySettingsResponse>(`${API_CONFIG.endpoints.memory}/settings`),

  updateMemorySettings: (payload: MemorySettingsUpdatePayload): Promise<MemorySettingsResponse> =>
    requestJson<MemorySettingsResponse>(`${API_CONFIG.endpoints.memory}/settings`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),

  clearTemporaryMemories: (): Promise<{ deleted_count: number }> =>
    requestJson<{ deleted_count: number }>(
      `${API_CONFIG.endpoints.memory}/temporary?confirm=true`,
      { method: 'DELETE' },
    ),

  clearAllMemories: (confirmationPhrase: string): Promise<{ deleted_count: number }> =>
    requestJson<{ deleted_count: number }>(`${API_CONFIG.endpoints.memory}/clear-all`, {
      method: 'POST',
      body: JSON.stringify({
        confirm: true,
        confirmation_phrase: confirmationPhrase,
      }),
    }),

  getWorkflowIntelligenceOverview: (): Promise<WorkflowIntelligenceOverviewResponse> =>
    requestJson<WorkflowIntelligenceOverviewResponse>(
      `${API_CONFIG.endpoints.workflowIntelligence}/overview`,
    ),

  runWorkflowAnalysis: (): Promise<{ patterns_count: number; recommendations_synced: number }> =>
    requestJson<{ patterns_count: number; recommendations_synced: number }>(
      `${API_CONFIG.endpoints.workflowIntelligence}/analyze`,
      { method: 'POST' },
    ),

  listWorkflowPatterns: (): Promise<WorkflowPatternItem[]> =>
    requestJson<WorkflowPatternItem[]>(`${API_CONFIG.endpoints.workflowIntelligence}/patterns`),

  listWorkflowRecommendations: (
    status?: WorkflowRecommendationStatus,
  ): Promise<WorkflowRecommendationItem[]> => {
    const query = status ? `?status=${encodeURIComponent(status)}` : '';
    return requestJson<WorkflowRecommendationItem[]>(
      `${API_CONFIG.endpoints.workflowIntelligence}/recommendations${query}`,
    );
  },

  acceptWorkflowRecommendation: (
    recommendationId: string,
    payload: { workflow_name?: string | null; description?: string | null } = {},
  ): Promise<WorkflowRecommendationItem> =>
    requestJson<WorkflowRecommendationItem>(
      `${API_CONFIG.endpoints.workflowIntelligence}/recommendations/${encodeURIComponent(recommendationId)}/accept`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    ),

  dismissWorkflowRecommendation: (
    recommendationId: string,
    reason?: string,
  ): Promise<WorkflowRecommendationItem> =>
    requestJson<WorkflowRecommendationItem>(
      `${API_CONFIG.endpoints.workflowIntelligence}/recommendations/${encodeURIComponent(recommendationId)}/dismiss`,
      {
        method: 'POST',
        body: JSON.stringify({ reason: reason ?? null }),
      },
    ),

  submitWorkflowFeedback: (payload: {
    execution_id: string;
    user_rating: WorkflowFeedbackRating;
    feedback_text?: string | null;
    workflow_pattern_id?: string | null;
    workflow_id?: string | null;
  }): Promise<WorkflowFeedbackItem> =>
    requestJson<WorkflowFeedbackItem>(`${API_CONFIG.endpoints.workflowIntelligence}/feedback`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getWorkflowAnalytics: (): Promise<WorkflowAnalyticsResponse> =>
    requestJson<WorkflowAnalyticsResponse>(
      `${API_CONFIG.endpoints.workflowIntelligence}/analytics`,
    ),

  saveReusableWorkflow: (payload: {
    name: string;
    description?: string | null;
    pattern_id?: string | null;
    steps?: Array<Record<string, unknown>> | null;
  }): Promise<ReusableWorkflowItem> =>
    requestJson<ReusableWorkflowItem>(`${API_CONFIG.endpoints.workflowIntelligence}/workflows`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  updateReusableWorkflow: (
    workflowId: string,
    payload: { name?: string; description?: string | null; enabled?: boolean },
  ): Promise<ReusableWorkflowItem> =>
    requestJson<ReusableWorkflowItem>(
      `${API_CONFIG.endpoints.workflowIntelligence}/workflows/${encodeURIComponent(workflowId)}`,
      {
        method: 'PATCH',
        body: JSON.stringify(payload),
      },
    ),

  deleteReusableWorkflow: (
    workflowId: string,
  ): Promise<{ deleted: boolean; workflow_id: string }> =>
    requestJson<{ deleted: boolean; workflow_id: string }>(
      `${API_CONFIG.endpoints.workflowIntelligence}/workflows/${encodeURIComponent(workflowId)}`,
      { method: 'DELETE' },
    ),

  runReusableWorkflow: (
    workflowId: string,
    parameterOverrides?: Record<string, Record<string, unknown>>,
  ): Promise<WorkflowRunResponse> =>
    requestJson<WorkflowRunResponse>(
      `${API_CONFIG.endpoints.workflowIntelligence}/workflows/${encodeURIComponent(workflowId)}/run`,
      {
        method: 'POST',
        body: JSON.stringify({
          dry_run: false,
          auto_start: true,
          ...(parameterOverrides ? { parameter_overrides: parameterOverrides } : {}),
        }),
      },
      125000,
    ),
};
