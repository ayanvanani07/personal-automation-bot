const DEFAULT_API_BASE_URL = 'http://127.0.0.1:8000/api/v1';
const DEFAULT_WS_BASE_URL = 'ws://127.0.0.1:8000/ws';

let runtimeApiBaseUrl = (
  import.meta.env.VITE_API_BASE_URL || DEFAULT_API_BASE_URL
).replace(/\/+$/, '');
let runtimeWsBaseUrl = (
  import.meta.env.VITE_WS_BASE_URL || DEFAULT_WS_BASE_URL
).replace(/\/+$/, '');

export function configureRuntimeBackendBaseUrl(backendBaseUrl: string): void {
  if (!backendBaseUrl || import.meta.env.VITE_API_BASE_URL) {
    return;
  }
  const normalized = backendBaseUrl.replace(/\/+$/, '');
  runtimeApiBaseUrl = `${normalized}/api/v1`;
  runtimeWsBaseUrl = `${normalized.replace(/^http/i, 'ws')}/ws`;
}

export const API_CONFIG = {
  get baseUrl(): string {
    return runtimeApiBaseUrl;
  },
  get wsBaseUrl(): string {
    return runtimeWsBaseUrl;
  },
  timeoutMs: 8000,
  endpoints: {
    health: '/health',
    systemStatus: '/system/status',
    systemDiagnostics: '/system/diagnostics',
    systemDiagnosticsExport: '/system/diagnostics/export',
    systemBackups: '/system/backups',
    settings: '/settings',
    credentials: '/settings/credentials',
    conversations: '/conversations',
    approvals: '/approvals',
    tools: '/tools',
    logs: '/logs',
    ai: '/ai',
    executions: '/executions',
    windows: '/windows',
    browser: '/browser',
    schedules: '/schedules',
    integrations: '/integrations',
    memory: '/memory',
    workflowIntelligence: '/workflow-intelligence',
  },
} as const;
