import type { ApiErrorPayload } from '@/types/api';

export class ApiError extends Error {
  public readonly status: number | null;
  public readonly code: string;
  public readonly isNetworkError: boolean;

  constructor(
    message: string,
    options: {
      status?: number | null;
      code?: string;
      isNetworkError?: boolean;
    } = {},
  ) {
    super(message);
    this.name = 'ApiError';
    this.status = options.status ?? null;
    this.code = options.code ?? 'api_error';
    this.isNetworkError = options.isNetworkError ?? false;
  }
}

export async function parseApiErrorResponse(response: Response): Promise<ApiError> {
  try {
    const payload = (await response.json()) as Partial<ApiErrorPayload>;
    if (payload.message) {
      return new ApiError(payload.message, {
        status: response.status,
        code: payload.error ?? `http_${response.status}`,
      });
    }
  } catch {
    // Fall back to HTTP status text when body is not JSON.
  }

  return new ApiError(`Request failed with status ${response.status}`, {
    status: response.status,
    code: `http_${response.status}`,
  });
}

export function normalizeUnknownApiError(error: unknown): ApiError {
  if (error instanceof ApiError) {
    return error;
  }
  if (error instanceof DOMException && error.name === 'AbortError') {
    return new ApiError('Backend request timed out.', {
      code: 'request_timeout',
      isNetworkError: true,
    });
  }
  if (error instanceof Error) {
    return new ApiError(error.message, {
      code: 'network_error',
      isNetworkError: true,
    });
  }
  return new ApiError('An unexpected network error occurred.', {
    code: 'unknown_error',
    isNetworkError: true,
  });
}
