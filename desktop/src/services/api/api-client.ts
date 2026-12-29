import type {
  ApprovalItem,
  ApprovalStatus,
  CredentialItem,
  ExecutionLogItem,
  HealthResponse,
  PaginatedResponse,
  SettingItem,
  SettingPutPayload,
  SystemStatusResponse,
  ToolExecuteResponse,
  ToolItem,
} from '@/types/api';

import { API_CONFIG } from './api-config';
import { normalizeUnknownApiError, parseApiErrorResponse } from './api-errors';

async function requestJson<T>(endpoint: string, init?: RequestInit): Promise<T> {
  const controller = new AbortController();
  const timeoutHandle = window.setTimeout(() => controller.abort(), API_CONFIG.timeoutMs);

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

  listTools: (limit = 50, offset = 0): Promise<PaginatedResponse<ToolItem>> =>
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
};
