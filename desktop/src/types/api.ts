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
  | 'audit.created'
  | 'ai.provider_status_changed'
  | 'ai.model_availability_changed'
  | 'ai.provider_connection_failed'
  | 'ai.provider_quota_exhausted';

export interface RealtimeEventMessage {
  event_type: RealtimeEventType;
  payload: Record<string, unknown>;
  timestamp: string;
}

export type AIProviderType = 'local' | 'cloud';
export type AIProviderPricingCategory =
  | 'free_local'
  | 'free_cloud_limited'
  | 'paid'
  | 'trial_only'
  | 'unknown';
export type AIProviderConnectionStatus =
  | 'unknown'
  | 'connected'
  | 'disconnected'
  | 'unconfigured'
  | 'quota_exhausted'
  | 'error'
  | 'blocked';

export interface AIProviderStatus {
  provider_id: string;
  provider_name: string;
  provider_type: AIProviderType;
  pricing_category: AIProviderPricingCategory;
  requires_api_key: boolean;
  requires_payment_method: boolean;
  requires_billing_account: boolean;
  supports_streaming: boolean;
  supports_structured_output: boolean;
  is_available: boolean;
  is_enabled: boolean;
  has_api_key: boolean;
  connection_status: AIProviderConnectionStatus;
  connection_message: string | null;
  selected_model: string | null;
  configuration: Record<string, unknown> | null;
  free_tier_verified_at: string | null;
  free_tier_notes: string | null;
  documentation_url: string | null;
  last_tested_at: string | null;
  is_free_eligible: boolean;
  created_at: string;
  updated_at: string;
}

export interface AIProviderPatchPayload {
  is_enabled?: boolean;
  selected_model?: string | null;
  base_url?: string;
  timeout_seconds?: number;
  api_key?: string;
  clear_api_key?: boolean;
}

export interface AIModelInfo {
  id: string;
  name: string;
  provider_id: string;
  description: string | null;
  context_window: number | null;
  parameter_size: string | null;
  quantization: string | null;
  size_bytes: number | null;
  is_free_tier_verified: boolean;
  supports_streaming: boolean;
  supports_structured_output: boolean;
  details: Record<string, unknown>;
}

export interface HardwareProfile {
  total_ram_gb: number;
  available_ram_gb: number;
  disk_free_gb: number;
  cpu_cores_logical: number;
  tier: 'low_memory' | 'standard_memory' | 'high_memory';
}

export interface ModelRecommendation {
  model: string;
  title: string;
  min_ram_gb: number;
  approximate_download_gb: number;
  rationale: string;
  install_command: string;
  recommended_for_host: boolean;
}

export interface AIModelsListResponse {
  provider_id: string;
  models: AIModelInfo[];
  selected_model: string | null;
  hardware: HardwareProfile | null;
  recommendations: ModelRecommendation[];
}

export interface AIOllamaModelPullResponse {
  provider_id: string;
  model: string;
  status: string;
  message: string;
  completed: boolean;
}

export interface AIConnectionTestResponse {
  provider_id: string;
  success: boolean;
  status: AIProviderConnectionStatus;
  message: string;
  latency_ms: number | null;
  available_models_count: number;
  tested_at: string;
  details: Record<string, unknown>;
}

export interface AIConfiguration {
  selected_provider_id: string;
  selected_model_id: string | null;
  timeout_seconds: number;
  temperature: number;
  stream_by_default: boolean;
  allow_cloud_providers: boolean;
  zero_cost_policy_enforced: boolean;
  allow_paid_fallback: boolean;
  active_provider: AIProviderStatus | null;
}

export interface AIConfigurationUpdatePayload {
  selected_provider_id?: string;
  selected_model_id?: string | null;
  timeout_seconds?: number;
  temperature?: number;
  stream_by_default?: boolean;
  allow_cloud_providers?: boolean;
}

export interface AIGeneratePayload {
  prompt: string;
  provider_id?: string;
  model_id?: string;
  temperature?: number;
  response_format?: 'text' | 'json';
}

export interface AIGenerateResponse {
  provider_id: string;
  model: string;
  content: string;
  structured_output: Record<string, unknown> | unknown[] | null;
  finish_reason: string | null;
  usage: {
    prompt_tokens: number | null;
    completion_tokens: number | null;
    total_tokens: number | null;
  };
  latency_ms: number;
}

export interface AIStreamEventFrame {
  type: 'chunk' | 'done' | 'error';
  provider_id?: string;
  model?: string;
  delta?: string;
  done?: boolean;
  finish_reason?: string | null;
  error?: string;
  message?: string;
}
