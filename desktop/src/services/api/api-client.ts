import type { HealthResponse, SystemStatusResponse } from '@/types/api';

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
};
