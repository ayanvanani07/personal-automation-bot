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
  expires_at?: string | null;
  rejection_reason: string | null;
}

export type RiskLevel = 'low' | 'medium' | 'high' | 'critical';
export type PolicyDecision = 'allow' | 'require_approval' | 'deny';
export type ToolCategory =
  | 'filesystem'
  | 'desktop'
  | 'browser'
  | 'system'
  | 'integration'
  | 'windows_application'
  | 'windows_window'
  | 'windows_input'
  | 'process';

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
  | 'ai.provider_quota_exhausted'
  | 'ai.intent_detected'
  | 'ai.plan_generated'
  | 'ai.plan_validation_completed'
  | 'ai.clarification_required'
  | 'ai.orchestration_failed'
  | 'ai.provider_request_started'
  | 'ai.provider_request_completed'
  | 'execution.created'
  | 'execution.validation_started'
  | 'execution.validation_completed'
  | 'execution.awaiting_approval'
  | 'execution.started'
  | 'execution.step_started'
  | 'execution.step_completed'
  | 'execution.step_failed'
  | 'execution.step_skipped'
  | 'execution.progress_updated'
  | 'execution.cancellation_requested'
  | 'execution.cancelled'
  | 'execution.completed'
  | 'execution.partially_completed'
  | 'execution.failed'
  | 'execution.blocked'
  | 'windows.application_discovered'
  | 'windows.application_launched'
  | 'windows.application_launch_failed'
  | 'windows.window_detected'
  | 'windows.window_state_changed'
  | 'windows.window_closed'
  | 'windows.desktop_session_unavailable'
  | 'filesystem.scan_completed'
  | 'filesystem.organization_proposed'
  | 'filesystem.organization_completed'
  | 'system.metrics_updated'
  | 'process.application_detected'
  | 'process.termination_requested'
  | 'process.termination_completed';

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

export type ConversationStatus = 'active' | 'archived';
export type MessageRole = 'user' | 'assistant' | 'system' | 'tool';

export interface ConversationItem {
  id: string;
  title: string;
  status: ConversationStatus;
  created_at: string;
  updated_at: string;
}

export interface MessageItem {
  id: string;
  conversation_id: string;
  role: MessageRole;
  content: string;
  metadata: Record<string, unknown> | null;
  created_at: string;
}

export type OrchestrationIntent =
  | 'GENERAL_QUESTION'
  | 'OPEN_APPLICATION'
  | 'FILE_OPERATION'
  | 'DIRECTORY_OPERATION'
  | 'SYSTEM_INFORMATION'
  | 'PROCESS_INFORMATION'
  | 'BROWSER_TASK'
  | 'EMAIL_TASK'
  | 'CALENDAR_TASK'
  | 'REMINDER_TASK'
  | 'WORKFLOW_REQUEST'
  | 'MULTI_STEP_TASK'
  | 'CLARIFICATION_REQUIRED'
  | 'UNSUPPORTED_REQUEST';

export type AIPlanStatus =
  | 'proposed'
  | 'clarification_required'
  | 'validated'
  | 'awaiting_approval'
  | 'blocked'
  | 'validation_failed'
  | 'cancelled';

export type PlanComplexity = 'LOW' | 'MEDIUM' | 'HIGH';

export interface IntentClassificationResult {
  intent: OrchestrationIntent;
  confidence: number;
  entities: Record<string, unknown>;
  required_parameters: string[];
  missing_parameters: string[];
  requires_clarification: boolean;
  clarification_question: string | null;
  reasoning: string;
}

export interface AIPlanStepItem {
  id: string;
  plan_id: string;
  step_id: string;
  sequence: number;
  tool_name: string;
  description: string;
  parameters: Record<string, unknown>;
  depends_on: string[];
  risk_level: RiskLevel;
  policy_decision: PolicyDecision;
  requires_approval: boolean;
  policy_reason: string | null;
  validation_status: 'valid' | 'blocked' | 'invalid';
  created_at: string;
}

export interface AIPlanItem {
  id: string;
  conversation_id: string;
  intent: OrchestrationIntent;
  confidence: number;
  user_request: string;
  summary: string;
  user_explanation: string;
  status: AIPlanStatus;
  estimated_complexity: PlanComplexity;
  requires_clarification: boolean;
  clarification_question: string | null;
  collected_parameters: Record<string, unknown> | null;
  missing_parameters: string[] | null;
  validation_errors: string[] | null;
  provider_id: string | null;
  model_id: string | null;
  is_validated: boolean;
  cancelled_at: string | null;
  created_at: string;
  updated_at: string;
  steps: AIPlanStepItem[];
}

export interface PlanValidationResponse {
  plan_id: string;
  is_valid: boolean;
  status: AIPlanStatus;
  has_approval_required_steps: boolean;
  has_blocked_steps: boolean;
  errors: string[];
  plan: AIPlanItem;
}

export interface ChatOrchestrationResponse {
  conversation_id: string;
  user_message_id: string;
  assistant_message_id: string;
  assistant_message: string;
  classification: IntentClassificationResult;
  plan: AIPlanItem | null;
  provider_id: string;
  model_id: string | null;
}

export type ExecutionStatus =
  | 'CREATED'
  | 'VALIDATING'
  | 'AWAITING_APPROVAL'
  | 'READY'
  | 'RUNNING'
  | 'PAUSED'
  | 'CANCELLING'
  | 'CANCELLED'
  | 'COMPLETED'
  | 'PARTIALLY_COMPLETED'
  | 'FAILED'
  | 'BLOCKED';

export type ExecutionStepStatus =
  | 'PENDING'
  | 'VALIDATING'
  | 'AWAITING_APPROVAL'
  | 'READY'
  | 'RUNNING'
  | 'SUCCEEDED'
  | 'FAILED'
  | 'SKIPPED'
  | 'BLOCKED'
  | 'CANCELLED';

export interface AutomationExecutionStepItem {
  id: string;
  execution_id: string;
  plan_step_id: string;
  task_step_id: string;
  approval_id: string | null;
  step_id: string;
  sequence: number;
  tool_name: string;
  description: string;
  raw_parameters: Record<string, unknown>;
  resolved_parameters: Record<string, unknown> | null;
  depends_on: string[];
  status: ExecutionStepStatus;
  risk_level: RiskLevel;
  policy_decision: PolicyDecision;
  requires_approval: boolean;
  is_destructive: boolean;
  approval_consumed: boolean;
  retry_count: number;
  result_summary: string | null;
  output_data: Record<string, unknown> | unknown[] | null;
  error_code: string | null;
  error_message: string | null;
  duration_ms: number | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface AutomationExecutionItem {
  id: string;
  plan_id: string;
  conversation_id: string | null;
  task_id: string;
  status: ExecutionStatus;
  current_step_id: string | null;
  total_steps: number;
  completed_steps: number;
  failed_steps: number;
  skipped_steps: number;
  dry_run: boolean;
  request_id: string | null;
  latest_event: string | null;
  error_message: string | null;
  recovery_note: string | null;
  started_at: string | null;
  completed_at: string | null;
  cancelled_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface AutomationExecutionDetailItem extends AutomationExecutionItem {
  steps: AutomationExecutionStepItem[];
}

export interface ExecutionCreatePayload {
  plan_id: string;
  dry_run?: boolean;
  auto_start?: boolean;
  approval_ids?: Record<string, string>;
}

export interface DesktopSessionStatusItem {
  platform: string;
  is_windows: boolean;
  desktop_available: boolean;
  session_locked_or_unavailable: boolean;
  virtual_screen: {
    left: number;
    top: number;
    width: number;
    height: number;
  } | null;
  message: string;
  checked_at: string;
}

export interface WindowsApplicationItem {
  app_id: string;
  display_name: string;
  source_type: 'builtin' | 'installed' | 'shortcut' | 'custom';
  category: string;
  executable_available: boolean;
  executable_name: string | null;
  is_running: boolean;
  running_pids: number[];
  aliases: string[];
  description: string | null;
  enabled: boolean;
}

export interface WindowsCatalogResponse {
  total: number;
  builtin_count: number;
  installed_count: number;
  shortcut_count: number;
  custom_count: number;
  refreshed_at: string;
  applications: WindowsApplicationItem[];
}

export interface CustomApplicationPayload {
  app_id: string;
  display_name: string;
  executable_path: string;
  category?: string;
  aliases?: string[];
  description?: string | null;
}

export interface WindowInfoItem {
  hwnd: number;
  title: string;
  class_name: string;
  pid: number;
  process_name: string;
  state: 'normal' | 'minimized' | 'maximized';
  is_foreground: boolean;
  is_elevated: boolean;
  is_protected: boolean;
  bounds: {
    left: number;
    top: number;
    right: number;
    bottom: number;
    width: number;
    height: number;
  } | null;
}

export interface FilesystemSummaryItem {
  directory: string;
  file_count: number;
  directory_count: number;
  empty_directory_count: number;
  total_bytes: number;
  categories: Record<string, number>;
  extensions: Record<string, number>;
  sample_entries: Array<{
    path: string;
    name: string;
    size_bytes: number;
  }>;
}

export type BrowserLocatorStrategy = 'role' | 'label' | 'placeholder' | 'text' | 'testid' | 'css';

export interface BrowserLocatorSpecPayload {
  strategy: BrowserLocatorStrategy;
  value: string;
  name?: string;
  exact?: boolean;
}

export interface BrowserPageInfoItem {
  page_id: string;
  url: string;
  title: string;
  is_active: boolean;
  is_loading: boolean;
  created_at: string;
}

export interface BrowserSessionItem {
  session_id: string;
  session_name: string;
  browser_type: 'chromium';
  headless: boolean;
  status: 'creating' | 'active' | 'disconnected' | 'closed' | 'failed';
  active_page_id: string | null;
  page_count: number;
  pages: BrowserPageInfoItem[];
  created_at: string;
  last_activity_at: string;
  closed_at: string | null;
}

export interface BrowserPageContentItem {
  session_id: string;
  page_id: string;
  url: string;
  title: string;
  is_loading: boolean;
  untrusted_source: true;
  prompt_injection_boundary: string;
  visible_text: string;
  headings: Array<{ level: string; text: string }>;
  links: Array<{ text: string; href: string }>;
  buttons: Array<{
    label: string;
    type: string;
    disabled: boolean;
    requires_approval_to_click: boolean;
  }>;
  forms: Array<{
    form_id: string;
    method: string;
    action: string;
    requires_approval_to_submit: boolean;
    fields: Array<{
      name: string | null;
      type: string;
      placeholder: string | null;
      label: string | null;
      sensitive_blocked: boolean;
    }>;
  }>;
  truncated: boolean;
}

export interface BrowserArtifactItem {
  kind: 'screenshots' | 'downloads';
  filename: string;
  extension: string;
  size_bytes: number;
  created_at: string;
  artifact_url: string;
}

export interface BrowserArtifactListResponse {
  screenshots: BrowserArtifactItem[];
  downloads: BrowserArtifactItem[];
}

export type ScheduleTriggerType = 'cron' | 'interval' | 'date';
export type ScheduleStatus = 'ACTIVE' | 'PAUSED' | 'DISABLED' | 'COMPLETED' | 'FAILED' | 'CANCELLED';
export type ScheduleExecutionStatus =
  | 'CLAIMED'
  | 'RUNNING'
  | 'AWAITING_APPROVAL'
  | 'COMPLETED'
  | 'PARTIALLY_COMPLETED'
  | 'FAILED'
  | 'SKIPPED'
  | 'BLOCKED'
  | 'CANCELLED'
  | 'RETRYING';
export type ScheduleMisfirePolicy =
  | 'SKIP'
  | 'RUN_ONCE_AFTER_RESTART'
  | 'RUN_IF_WITHIN_GRACE_PERIOD';
export type ScheduleApprovalPolicy = 'WAIT_FOR_APPROVAL' | 'SKIP_IF_APPROVAL_REQUIRED';
export type DSTResolutionPolicy = 'EARLIER' | 'LATER' | 'SKIP' | 'RAISE';

export interface ScheduleUpcomingRunItem {
  utc_time: string;
  local_time: string;
  timezone: string;
}

export interface ScheduleItem {
  id: string;
  workflow_id: string | null;
  plan_id: string | null;
  name: string;
  description: string | null;
  trigger_type: ScheduleTriggerType;
  trigger_configuration: Record<string, unknown>;
  timezone: string;
  dst_policy: DSTResolutionPolicy;
  status: ScheduleStatus;
  enabled: boolean;
  misfire_policy: ScheduleMisfirePolicy;
  grace_period_seconds: number;
  approval_policy: ScheduleApprovalPolicy;
  max_retries: number;
  retry_backoff_seconds: number;
  max_frequency_seconds: number;
  created_by: string;
  next_run_at: string | null;
  next_run_local: string | null;
  last_run_at: string | null;
  disabled_at: string | null;
  last_error: string | null;
  requires_approval: boolean;
  created_at: string;
  updated_at: string;
}

export interface ScheduleSummaryStats {
  total_schedules: number;
  active_schedules: number;
  paused_schedules: number;
  disabled_schedules: number;
  failed_schedules: number;
  completed_schedules: number;
  cancelled_schedules: number;
}

export interface ScheduleListResponse {
  items: ScheduleItem[];
  total: number;
  limit: number;
  offset: number;
  summary: ScheduleSummaryStats;
}

export interface ScheduleValidatePayload {
  trigger_type: ScheduleTriggerType;
  trigger_configuration: Record<string, unknown>;
  timezone: string;
  dst_policy: DSTResolutionPolicy;
  preview_count?: number;
  plan_id?: string | null;
}

export interface ScheduleValidateResponse {
  valid: boolean;
  trigger_type: ScheduleTriggerType;
  timezone: string;
  dst_policy: DSTResolutionPolicy;
  normalized_configuration: Record<string, unknown>;
  next_run_at: string | null;
  upcoming_runs: ScheduleUpcomingRunItem[];
  requires_approval: boolean;
  warnings: string[];
}

export interface ScheduleNextRunResponse {
  schedule_id: string;
  status: ScheduleStatus;
  timezone: string;
  next_run_at: string | null;
  next_run_local: string | null;
  upcoming_runs: ScheduleUpcomingRunItem[];
}

export interface ScheduleCreatePayload {
  name: string;
  description?: string | null;
  plan_id?: string | null;
  workflow_id?: string | null;
  trigger_type: ScheduleTriggerType;
  trigger_configuration: Record<string, unknown>;
  timezone: string;
  dst_policy: DSTResolutionPolicy;
  misfire_policy: ScheduleMisfirePolicy;
  grace_period_seconds: number;
  approval_policy: ScheduleApprovalPolicy;
  max_retries: number;
  retry_backoff_seconds: number;
}

export interface ScheduleUpdatePayload {
  description?: string | null;
  plan_id?: string | null;
  trigger_type?: ScheduleTriggerType | null;
  trigger_configuration?: Record<string, unknown> | null;
  timezone?: string | null;
  dst_policy?: DSTResolutionPolicy | null;
  misfire_policy?: ScheduleMisfirePolicy | null;
  grace_period_seconds?: number | null;
  approval_policy?: ScheduleApprovalPolicy | null;
  max_retries?: number | null;
  retry_backoff_seconds?: number | null;
}

export interface ScheduleExecutionItem {
  id: string;
  schedule_id: string | null;
  schedule_name: string;
  plan_id: string | null;
  execution_id: string | null;
  claim_key: string;
  scheduled_time: string;
  actual_start_time: string | null;
  completion_time: string | null;
  execution_status: ScheduleExecutionStatus;
  retry_count: number;
  error_information: string | null;
  result_summary: string | null;
  is_misfire: boolean;
  recovery_reason: string | null;
  created_at: string;
  duration_seconds: number | null;
}

export interface ScheduleDeleteResponse {
  deleted: boolean;
  schedule_id: string;
  name: string;
  preserved_executions: number;
}

export interface NaturalLanguageSchedulePayload {
  message: string;
  conversation_id?: string | null;
  timezone: string;
  provider_id?: string | null;
  model_id?: string | null;
}

export interface ScheduleProposalDraft {
  name: string;
  description: string;
  trigger_type: ScheduleTriggerType;
  trigger_configuration: Record<string, unknown>;
  timezone: string;
  dst_policy: DSTResolutionPolicy;
  misfire_policy: ScheduleMisfirePolicy;
  approval_policy: ScheduleApprovalPolicy;
  task_instruction: string;
}

export interface ScheduleAIProposalResponse {
  requires_clarification: boolean;
  clarification_question: string | null;
  requires_confirmation: boolean;
  draft: ScheduleProposalDraft | null;
  validated_plan: AIPlanItem | null;
  upcoming_runs: ScheduleUpcomingRunItem[];
  requires_approval: boolean;
  warnings: string[];
  provider_id: string;
  model_id: string | null;
}

export interface ScheduleConfirmProposalPayload {
  confirmed: boolean;
  name: string;
  description?: string | null;
  plan_id: string;
  trigger_type: ScheduleTriggerType;
  trigger_configuration: Record<string, unknown>;
  timezone: string;
  dst_policy: DSTResolutionPolicy;
  misfire_policy: ScheduleMisfirePolicy;
  grace_period_seconds: number;
  approval_policy: ScheduleApprovalPolicy;
  max_retries: number;
  retry_backoff_seconds: number;
}

export type IntegrationProvider = 'gmail' | 'google_calendar' | 'github';
export type IntegrationConnectionStatus =
  | 'disconnected'
  | 'connecting'
  | 'connected'
  | 'expired'
  | 'revoked'
  | 'error';
export type IntegrationSyncStatus = 'idle' | 'syncing' | 'completed' | 'failed';

export interface IntegrationSyncStateItem {
  id: string;
  connection_id: string;
  resource_type: string;
  sync_cursor: string | null;
  last_synced_at: string | null;
  sync_status: IntegrationSyncStatus;
  error_information: string | null;
  created_at: string;
  updated_at: string;
}

export interface IntegrationConnectionItem {
  id: string;
  provider: IntegrationProvider;
  account_identifier: string;
  display_name: string | null;
  connection_status: IntegrationConnectionStatus;
  credential_ref: string | null;
  granted_scopes: string[];
  connected_at: string | null;
  last_synced_at: string | null;
  last_health_check_at: string | null;
  last_error: string | null;
  metadata_json: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  sync_states: IntegrationSyncStateItem[];
}

export interface IntegrationProviderSummary {
  provider: IntegrationProvider;
  display_name: string;
  description: string;
  oauth_configured: boolean;
  default_scopes: string[];
  allowed_scopes: string[];
  available_tools: string[];
  connection_count: number;
  connected_count: number;
  connections: IntegrationConnectionItem[];
}

export interface IntegrationOverviewResponse {
  providers: IntegrationProviderSummary[];
  total_connections: number;
  connected_accounts: number;
}

export interface IntegrationHealthItem {
  provider: IntegrationProvider;
  connection_id: string | null;
  healthy: boolean;
  status: IntegrationConnectionStatus;
  checked_at: string;
  latency_ms: number | null;
  message: string;
  rate_limit_remaining: number | null;
}

export interface OAuthStartPayload {
  scopes?: string[] | null;
  redirect_uri?: string | null;
  origin?: string | null;
}

export interface OAuthStartResponse {
  provider: IntegrationProvider;
  authorization_url: string;
  state: string;
  scopes: string[];
  redirect_uri: string;
  expires_at: string;
}

export interface OAuthCallbackPayload {
  code: string;
  state: string;
  origin?: string | null;
}

export interface IntegrationDisconnectResponse {
  disconnected: boolean;
  revoked_upstream: boolean;
  connection_id: string;
  provider: IntegrationProvider;
  account_identifier: string;
}
