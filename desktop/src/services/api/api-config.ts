const DEFAULT_API_BASE_URL = 'http://127.0.0.1:8000/api/v1';
const DEFAULT_WS_BASE_URL = 'ws://127.0.0.1:8000/ws';

export const API_CONFIG = {
  baseUrl: (import.meta.env.VITE_API_BASE_URL || DEFAULT_API_BASE_URL).replace(/\/+$/, ''),
  wsBaseUrl: (import.meta.env.VITE_WS_BASE_URL || DEFAULT_WS_BASE_URL).replace(/\/+$/, ''),
  timeoutMs: 8000,
  endpoints: {
    health: '/health',
    systemStatus: '/system/status',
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
