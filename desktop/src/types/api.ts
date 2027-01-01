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
  | 'ai.model_pull_progress'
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
  | 'process.termination_completed'
  | 'browser.session_created'
  | 'browser.session_closed'
  | 'browser.session_failed'
  | 'browser.page_created'
  | 'browser.page_closed'
  | 'browser.navigation_started'
  | 'browser.navigation_completed'
  | 'browser.navigation_failed'
  | 'browser.interaction_started'
  | 'browser.interaction_completed'
  | 'browser.interaction_failed'
  | 'browser.download_started'
  | 'browser.download_completed'
  | 'browser.download_failed'
  | 'browser.screenshot_created'
  | 'browser.session_disconnected'
  | 'schedule.created'
  | 'schedule.updated'
  | 'schedule.paused'
  | 'schedule.resumed'
  | 'schedule.disabled'
  | 'schedule.enabled'
  | 'schedule.cancelled'
  | 'schedule.execution_started'
  | 'schedule.execution_completed'
  | 'schedule.execution_failed'
  | 'schedule.execution_skipped'
  | 'schedule.approval_required'
  | 'schedule.misfire_detected'
  | 'integration.connected'
  | 'integration.disconnected'
  | 'integration.connection_failed'
  | 'integration.token_refreshed'
  | 'integration.token_expired'
  | 'integration.sync_started'
  | 'integration.sync_completed'
  | 'integration.sync_failed'
  | 'integration.health_updated'
  | 'memory.created'
  | 'memory.updated'
  | 'memory.deleted'
  | 'memory.archived'
  | 'memory.extracted'
  | 'memory.retrieved'
  | 'workflow.pattern_detected'
  | 'workflow.recommendation_created'
  | 'workflow.recommendation_accepted'
  | 'workflow.recommendation_dismissed'
  | 'workflow.feedback_received'
  | 'workflow.analytics_updated';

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
  last_connected_at: string | null;
  last_error: string | null;
  connect_timeout_seconds: number | null;
  timeout_seconds: number | null;
  temperature: number | null;
  max_tokens: number | null;
  stream_by_default: boolean | null;
  selected_model_available: boolean | null;
  ollama_installed: boolean | null;
  rate_limit_state: string | null;
  rate_limit_kind: string | null;
  retry_after_seconds: number | null;
  cooldown_until: string | null;
  rate_limit_details: Record<string, unknown> | null;
  free_models_only: boolean | null;
  is_free_eligible: boolean;
  created_at: string;
  updated_at: string;
}

export interface AIProviderPatchPayload {
  is_enabled?: boolean;
  selected_model?: string | null;
  base_url?: string;
  connect_timeout_seconds?: number;
  timeout_seconds?: number;
  temperature?: number;
  max_tokens?: number | null;
  stream_by_default?: boolean;
  free_models_only?: boolean;
  confirm_allow_paid_models?: boolean;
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
  pricing_status?: string | null;
  is_available?: boolean;
  is_selectable?: boolean;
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
  selected_model_available: boolean | null;
  free_models_only?: boolean | null;
  total_discovered_count?: number | null;
  excluded_models_count?: number | null;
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

export interface AIOllamaPullJobResponse {
  pull_id: string;
  provider_id: string;
  model: string;
  status: 'starting' | 'pulling' | 'verifying' | 'completed' | 'cancelled' | 'failed';
  progress_message: string;
  digest: string | null;
  total_bytes: number | null;
  completed_bytes: number | null;
  percent: number;
  completed: boolean;
  cancelled: boolean;
  error: string | null;
  started_at: string;
  updated_at: string;
}

export interface AIOllamaModelDeleteResponse {
  provider_id: string;
  model: string;
  deleted: boolean;
  message: string;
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
  cloud_fallback_enabled: boolean;
  cloud_fallback_provider_id: string | null;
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
  cloud_fallback_enabled?: boolean;
  cloud_fallback_provider_id?: string | null;
}

export interface AIGeneratePayload {
  prompt: string;
  provider_id?: string;
  model_id?: string;
  temperature?: number;
  max_tokens?: number;
  timeout_seconds?: number;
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
  usage?: {
    prompt_tokens: number | null;
    completion_tokens: number | null;
    total_tokens: number | null;
  };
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

export type MemoryCategory =
  | 'user_preferences'
  | 'personal_context'
  | 'project_memory'
  | 'workflow_memory'
  | 'temporary_context'
  | 'system_knowledge';

export type MemoryType =
  | 'explicit'
  | 'extracted'
  | 'preference'
  | 'project'
  | 'workflow'
  | 'temporary'
  | 'system';

export type MemorySourceType =
  | 'user_input'
  | 'conversation'
  | 'execution'
  | 'workflow'
  | 'system'
  | 'integration';

export interface MemoryItem {
  id: string;
  memory_type: MemoryType;
  category: MemoryCategory;
  title: string;
  content: string;
  normalized_content: string;
  source_type: MemorySourceType;
  source_reference: string | null;
  confidence_score: number;
  importance_score: number;
  relevance_score: number;
  is_user_approved: boolean;
  is_important: boolean;
  is_archived: boolean;
  metadata: Record<string, unknown>;
  expires_at: string | null;
  last_accessed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface MemoryAccessLogItem {
  id: string;
  memory_id: string;
  access_type: string;
  access_source: string;
  accessed_at: string;
}

export interface MemoryDetailItem extends MemoryItem {
  recent_access_logs: MemoryAccessLogItem[];
}

export interface MemoryCategoryInfoItem {
  category: MemoryCategory;
  label: string;
  description: string;
  requires_approval_by_default: boolean;
  active_count: number;
  pending_approval_count: number;
  archived_count: number;
}

export interface MemoryCategoriesResponse {
  categories: MemoryCategoryInfoItem[];
  system_knowledge: {
    total_registered_tools: number;
    enabled_tools: number;
    connected_integrations: Array<{ provider: string; account: string }>;
    enabled_workflows_count: number;
    isolated_from_personal_memory: boolean;
  };
}

export interface MemorySearchResponse {
  query: string;
  category: MemoryCategory | null;
  total: number;
  items: Array<{
    memory: MemoryItem;
    score: number;
    matched_terms: string[];
  }>;
}

export interface MemoryStatisticsResponse {
  total_memories: number;
  active_memories: number;
  approved_memories: number;
  pending_approval_memories: number;
  archived_memories: number;
  important_memories: number;
  temporary_memories: number;
  expiring_soon_memories: number;
  user_preferences_count: number;
  personal_context_count: number;
  project_memories_count: number;
  workflow_memories_count: number;
  recent_access_events_count: number;
}

export interface MemorySettingsResponse {
  enabled: boolean;
  auto_extract_enabled: boolean;
  temporary_ttl_seconds: number;
  retention_days: number;
  require_approval_for_persistent: boolean;
  max_context_items: number;
  max_context_chars: number;
}

export interface MemorySettingsUpdatePayload {
  enabled?: boolean;
  auto_extract_enabled?: boolean;
  temporary_ttl_seconds?: number;
  retention_days?: number;
  require_approval_for_persistent?: boolean;
}

export interface MemoryCreatePayload {
  category: MemoryCategory;
  title: string;
  content: string;
  importance_score?: number;
  is_important?: boolean;
  is_user_approved?: boolean;
  ttl_seconds?: number | null;
}

export interface MemoryUpdatePayload {
  title?: string;
  content?: string;
  category?: MemoryCategory;
  importance_score?: number;
  is_important?: boolean;
  is_user_approved?: boolean;
  clear_expiration?: boolean;
}

export type WorkflowPatternType =
  | 'repeated_sequence'
  | 'scheduled_candidate'
  | 'integration_routine'
  | 'workspace_routine'
  | 'custom_template';

export type WorkflowRecommendationType =
  | 'reusable_workflow'
  | 'scheduled_workflow'
  | 'optimization';

export type WorkflowRecommendationStatus = 'pending' | 'accepted' | 'dismissed';

export type WorkflowFeedbackRating =
  | 'successful'
  | 'partially_successful'
  | 'failed'
  | 'not_useful'
  | 'needs_improvement';

export interface WorkflowPatternItem {
  id: string;
  workflow_id: string | null;
  name: string;
  description: string | null;
  pattern_type: WorkflowPatternType;
  pattern_signature: string;
  workflow_definition: {
    steps?: Array<{
      step_id: string;
      tool_name: string;
      description: string;
      parameters: Record<string, unknown>;
      depends_on: string[];
    }>;
    tools?: string[];
    intent?: string;
  };
  execution_count: number;
  success_count: number;
  failure_count: number;
  success_rate: number;
  avg_duration_ms: number | null;
  last_execution_id: string | null;
  last_executed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkflowRecommendationItem {
  id: string;
  workflow_pattern_id: string | null;
  workflow_id: string | null;
  recommendation_type: WorkflowRecommendationType;
  recommendation_key: string;
  title: string;
  reason: string;
  estimated_benefit: string | null;
  suggested_definition: Record<string, unknown>;
  status: WorkflowRecommendationStatus;
  decided_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkflowFeedbackItem {
  id: string;
  workflow_pattern_id: string | null;
  workflow_id: string | null;
  execution_id: string;
  user_rating: WorkflowFeedbackRating;
  feedback_text: string | null;
  created_at: string;
}

export interface ToolUsageMetricItem {
  tool_name: string;
  total_runs: number;
  succeeded_runs: number;
  failed_runs: number;
  success_rate: number;
  avg_duration_ms: number | null;
  latest_error: string | null;
}

export interface WorkflowAnalyticsResponse {
  total_executions: number;
  completed_executions: number;
  failed_executions: number;
  partially_completed_executions: number;
  overall_success_rate: number;
  avg_execution_duration_ms: number | null;
  total_patterns_detected: number;
  total_reusable_workflows: number;
  enabled_reusable_workflows: number;
  pending_recommendations_count: number;
  feedback_count: number;
  feedback_breakdown: Record<string, number>;
  top_tools: ToolUsageMetricItem[];
  recurring_failures: ToolUsageMetricItem[];
}

export interface ReusableWorkflowItem {
  id: string;
  name: string;
  description: string | null;
  definition: {
    steps?: Array<{
      step_id: string;
      tool_name: string;
      description: string;
      parameters: Record<string, unknown>;
      depends_on: string[];
      risk_level?: string;
      requires_approval?: boolean;
    }>;
    tools?: string[];
  };
  enabled: boolean;
  created_at: string;
  updated_at: string;
}

export interface WorkflowIntelligenceOverviewResponse {
  analytics: WorkflowAnalyticsResponse;
  patterns: WorkflowPatternItem[];
  recommendations: WorkflowRecommendationItem[];
  workflows: ReusableWorkflowItem[];
  recent_feedback: WorkflowFeedbackItem[];
}

export interface WorkflowRunResponse {
  workflow_id: string;
  plan_id: string;
  execution_id: string;
  status: ExecutionStatus;
  total_steps: number;
  completed_steps: number;
  requires_approval: boolean;
}

export interface TaskItem {
  id: string;
  conversation_id: string | null;
  title: string;
  description: string | null;
  status: string;
  priority: number;
  error_message: string | null;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface ConversationClearResponse {
  cleared: boolean;
  conversation_id: string;
  deleted_messages: number;
}

export interface ConversationDeleteResponse {
  deleted: boolean;
  archived: boolean;
  conversation_id: string;
  message: string | null;
}

export interface GmailMessageSummaryItem {
  id: string;
  thread_id: string;
  label_ids: string[];
  subject: string;
  sender: string;
  snippet: string;
  date_header: string | null;
  unread: boolean;
}

export interface GmailMessageDetailItem extends GmailMessageSummaryItem {
  recipients: string[];
  body_text: string;
  body_html_sanitized: string | null;
  attachments: Array<{
    attachment_id: string | null;
    filename: string;
    mime_type: string;
    size_bytes: number;
  }>;
}

export interface CalendarListEntry {
  id: string;
  summary: string;
  time_zone: string;
  primary: boolean;
  access_role: string | null;
}

export interface CalendarEventEntry {
  id: string;
  calendar_id: string;
  summary: string;
  description: string | null;
  location: string | null;
  status: string;
  start: string | null;
  end: string | null;
  time_zone: string | null;
  html_link: string | null;
  attendees: string[];
}

export interface GitHubRepositoryEntry {
  id: number;
  name: string;
  full_name: string;
  private: boolean;
  description: string;
  default_branch: string;
  html_url: string;
  open_issues_count: number;
  stargazers_count: number;
  updated_at: string | null;
}

export interface GitHubIssueEntry {
  number: number;
  title: string;
  state: string;
  body: string;
  author: string;
  labels: string[];
  assignees: string[];
  html_url: string;
  created_at: string | null;
  updated_at: string | null;
}

export interface GitHubPullRequestEntry {
  number: number;
  title: string;
  state: string;
  body: string;
  author: string;
  draft: boolean;
  head_ref: string;
  base_ref: string;
  changed_files_count: number | null;
  html_url: string;
}

export type AppNotificationCategory =
  | 'automation'
  | 'approval'
  | 'schedule'
  | 'integration'
  | 'memory'
  | 'workflow'
  | 'system';

export interface AppNotificationItem {
  id: string;
  eventType: string;
  category: AppNotificationCategory;
  title: string;
  message: string;
  timestamp: string;
  read: boolean;
  severity: 'default' | 'critical';
  route?:
    | 'dashboard'
    | 'assistant'
    | 'automations'
    | 'browser'
    | 'scheduler'
    | 'integrations'
    | 'memory'
    | 'workflow-intelligence'
    | 'approvals'
    | 'tools'
    | 'history'
    | 'settings';
}

export interface DatabaseBackupItem {
  filename: string;
  reason: string;
  size_bytes: number;
  sha256: string;
  integrity_ok: boolean;
  created_at: string;
}

export interface DatabaseRestoreResponse {
  restored_from: string;
  pre_restore_backup: string | null;
  integrity_ok: boolean;
  restored_at: string;
}

export interface SystemDiagnosticsResponse {
  service: string;
  version: string;
  environment: string;
  debug_mode: boolean;
  packaged: boolean;
  python_version: string;
  platform: string;
  uptime_seconds: number;
  database: {
    connected: boolean;
    dialect: string;
    integrity_ok: boolean;
    alembic_current: string | null;
    alembic_head: string | null;
    wal_mode: string | null;
    foreign_keys: number | null;
    size_bytes: number | null;
    last_recovery_event: Record<string, unknown> | null;
  };
  storage: {
    storage_dir: string;
    backups_count: number;
    latest_backup_at: string | null;
    log_file_size_bytes: number;
  };
  subsystems: {
    ai_default_provider: string;
    ai_providers: string[];
    scheduler_running: boolean;
    active_schedules_count: number;
    registered_tools_count: number;
    enabled_tools_count: number;
    connected_integrations_count: number;
    active_memories_count: number;
  };
  recent_logs: string[];
  recent_audit_events: Array<Record<string, unknown>>;
  generated_at: string;
}
