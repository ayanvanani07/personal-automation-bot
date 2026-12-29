export interface HealthResponse {
  status: 'ok' | 'degraded';
  service: string;
  version: string;
  environment: string;
  database: 'connected' | 'disconnected';
  timestamp: string;
}

export interface SystemStatusResponse {
  service: string;
  version: string;
  environment: string;
  api_prefix: string;
  python_version: string;
  platform: string;
  database_dialect: string;
  database_connected: boolean;
  uptime_seconds: number;
  timestamp: string;
}

export interface ApiErrorPayload {
  error: string;
  message: string;
  details: Record<string, unknown> | null;
  timestamp: string;
}
