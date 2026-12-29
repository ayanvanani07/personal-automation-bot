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

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export type SettingValueType = 'string' | 'integer' | 'float' | 'boolean' | 'json';

export interface SettingItem {
  id: string;
  key: string;
  value: string | null;
  value_type: SettingValueType;
  description: string | null;
  created_at: string;
  updated_at: string;
}

export interface SettingPutPayload {
  value: string | null;
  value_type: SettingValueType;
  description?: string | null;
}

export interface CredentialItem {
  key: string;
  masked_preview: string;
}

export type ApprovalStatus = 'pending' | 'approved' | 'rejected' | 'expired' | 'cancelled';

export interface ApprovalItem {
  id: string;
  task_id: string;
  task_step_id: string | null;
  action_type: string;
  target: string;
  parameters_snapshot: Record<string, unknown>;
  status: ApprovalStatus;
  requested_at: string;
  decided_at: string | null;
  consumed_at: string | null;
  rejection_reason: string | null;
}

export type RiskLevel = 'low' | 'medium' | 'high' | 'critical';
export type PolicyDecision = 'allow' | 'require_approval' | 'deny';
export type ToolCategory = 'filesystem' | 'desktop' | 'browser' | 'system' | 'integration';

export interface ToolItem {
  id: string;
  name: string;
  description: string | null;
  category: ToolCategory;
  enabled: boolean;
  configuration: Record<string, unknown> | null;
  default_risk: RiskLevel;
  requires_approval_by_default: boolean;
  parameters_schema: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface ToolExecuteResponse {
  status: 'executed' | 'awaiting_approval';
  tool_name: string;
  risk_level: RiskLevel;
  policy_decision: PolicyDecision;
  approval_id: string | null;
  message: string;
  result: Record<string, unknown> | null;
}

export interface ExecutionLogItem {
  id: string;
  task_id: string | null;
  task_step_id: string | null;
  level: 'DEBUG' | 'INFO' | 'WARNING' | 'ERROR' | 'CRITICAL';
  event_type: string;
  message: string;
  metadata: Record<string, unknown> | null;
  created_at: string;
}

export type RealtimeEventType =
  | 'connected'
  | 'ping'
  | 'pong'
  | 'approval.requested'
  | 'approval.decided'
  | 'tool.executed'
  | 'tool.updated'
  | 'setting.updated'
  | 'audit.created';

export interface RealtimeEventMessage {
  event_type: RealtimeEventType;
  payload: Record<string, unknown>;
  timestamp: string;
}
