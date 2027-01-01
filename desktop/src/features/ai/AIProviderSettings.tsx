import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';

import { ConfirmDialog } from '@/components/ConfirmDialog/ConfirmDialog';
import { useToast } from '@/hooks/useToast';
import { apiClient } from '@/services/api/api-client';
import { ApiError } from '@/services/api/api-errors';
import { websocketClient } from '@/services/websocket/websocket-client';
import type {
  AIConfiguration,
  AIModelsListResponse,
  AIOllamaPullJobResponse,
  AIProviderConnectionStatus,
  AIProviderStatus,
} from '@/types/api';

import './AIProviderSettings.css';

interface CloudProviderUiMeta {
  title: string;
  subtitle: string;
  keyLabel: string;
  keyPlaceholder: string;
  keyHint: string;
  defaultModelHint: string;
  bullets: string[];
}

const CLOUD_PROVIDER_META: Record<string, CloudProviderUiMeta> = {
  gemini: {
    title: 'Google Gemini',
    subtitle: 'Optional Free-Tier Cloud Provider',
    keyLabel: 'Google AI Studio API key',
    keyPlaceholder: 'Paste Google AI Studio Free Tier key (AIza...)',
    keyHint:
      'Verified Free Tier models (Flash / Flash-Lite / Hydrogen) subject to Google AI Studio RPM, TPM, and RPD limits (no unlimited free usage guarantee). Keys are encrypted via Windows DPAPI and paid Pro/Ultra/Imagen/Veo endpoints remain blocked.',
    defaultModelHint: 'Discovered dynamically on connect / refresh',
    bullets: [
      'Cloud AI via Google AI Studio',
      'Free-tier RPM / TPM / RPD limits apply',
      'Encrypted API key stored in DPAPI vault',
    ],
  },
  groq: {
    title: 'Groq',
    subtitle: 'Optional Free-Tier High-Speed Cloud Inference',
    keyLabel: 'Groq Console API key',
    keyPlaceholder: 'Paste Groq API key (gsk_...)',
    keyHint:
      'Uses Groq OpenAI-compatible chat models without billing activation. Free developer tier enforces per-model RPM, RPD, TPM (~8,000+), and TPD limits; check console.groq.com/settings/limits.',
    defaultModelHint: 'Discovered dynamically on connect / refresh',
    bullets: [
      'Cloud AI via Groq LPU inference',
      'Free RPM / RPD / TPM / TPD caps apply',
      'Encrypted API key stored in DPAPI vault',
    ],
  },
  openrouter: {
    title: 'OpenRouter',
    subtitle: 'Optional Multi-Model Gateway (Free Models Only)',
    keyLabel: 'OpenRouter API key',
    keyPlaceholder: 'Paste OpenRouter API key (sk-or-v1-...)',
    keyHint:
      'Strictly filtered to verified zero-cost models (:free and openrouter/free). Paid per-token models remain blocked.',
    defaultModelHint: 'openrouter/free (default zero-cost router)',
    bullets: [
      'Cloud multi-model gateway',
      'Only $0 (:free / openrouter/free) permitted',
      'Encrypted API key stored in DPAPI vault',
    ],
  },
};

const CLOUD_PROVIDER_ORDER = ['gemini', 'groq', 'openrouter'] as const;

type ExtendedCloudProviderId = 'gemini' | 'groq' | 'openrouter';
type OpenRouterModelFilter = 'all' | 'free_verified' | 'paid' | 'pricing_unavailable' | 'unavailable';

function getExtendedCloudLabel(pid: ExtendedCloudProviderId): string {
  if (pid === 'gemini') {
    return 'Gemini';
  }
  if (pid === 'groq') {
    return 'Groq';
  }
  return 'OpenRouter';
}

interface CloudRuntimeFormState {
  connectTimeout: string;
  inferenceTimeout: string;
  temperature: string;
  maxTokens: string;
  streamDefault: boolean;
}

const DEFAULT_RUNTIME_FORM: CloudRuntimeFormState = {
  connectTimeout: '10',
  inferenceTimeout: '60',
  temperature: '0.2',
  maxTokens: '',
  streamDefault: true,
};

function computeCooldownRemainingSec(cooldownUntil: string | null, nowMs: number): number {
  if (!cooldownUntil) {
    return 0;
  }
  const parsedMs = Date.parse(cooldownUntil);
  if (Number.isNaN(parsedMs)) {
    return 0;
  }
  return Math.max(0, Math.ceil((parsedMs - nowMs) / 1000));
}

function formatRateLimitTelemetry(provider: AIProviderStatus, cooldownRemainingSec: number): string | null {
  const details = provider.rate_limit_details ?? {};
  const parts: string[] = [];
  if (cooldownRemainingSec > 0) {
    parts.push(`COOLDOWN ${cooldownRemainingSec}s`);
  } else if (provider.rate_limit_state === 'cooldown_elapsed') {
    parts.push('COOLDOWN ELAPSED (READY)');
  } else if (provider.rate_limit_state && provider.rate_limit_state !== 'ok') {
    parts.push(provider.rate_limit_state.toUpperCase());
  }
  if (provider.rate_limit_kind) {
    parts.push(provider.rate_limit_kind.toUpperCase());
  }
  if (details.remaining_requests !== undefined && details.limit_requests !== undefined) {
    parts.push(`${String(details.remaining_requests)}/${String(details.limit_requests)} req`);
  }
  if (details.remaining_tokens !== undefined && details.limit_tokens !== undefined) {
    parts.push(`${String(details.remaining_tokens)}/${String(details.limit_tokens)} tok`);
  }
  if (details.reset_tokens) {
    parts.push(`tok reset ${String(details.reset_tokens)}`);
  } else if (details.reset_requests) {
    parts.push(`req reset ${String(details.reset_requests)}`);
  }
  return parts.length > 0 ? parts.join(' · ') : null;
}

function formatStatusLabel(status: AIProviderConnectionStatus): string {
  return status.replace(/_/g, ' ').toUpperCase();
}

function getStatusPillModifier(status: AIProviderConnectionStatus): string {
  if (status === 'connected') {
    return 'ai-settings__status-pill--connected';
  }
  if (status === 'quota_exhausted' || status === 'error' || status === 'blocked') {
    return 'ai-settings__status-pill--critical';
  }
  return '';
}

function formatTimestamp(raw: string | null): string {
  if (!raw) {
    return 'Never';
  }
  const parsed = new Date(raw);
  return Number.isNaN(parsed.getTime()) ? raw : parsed.toLocaleString();
}

function authStatusLabel(provider: AIProviderStatus): string {
  if (!provider.requires_api_key) {
    return 'LOCAL (NO KEY)';
  }
  return provider.has_api_key ? 'API KEY STORED (DPAPI)' : 'MISSING API KEY';
}

function formatBytes(rawBytes: number | null | undefined): string {
  if (rawBytes === null || rawBytes === undefined || !Number.isFinite(rawBytes) || rawBytes <= 0) {
    return 'Size unavailable';
  }
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let value = rawBytes;
  let unitIndex = 0;
  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }
  return `${value.toFixed(unitIndex >= 2 ? 2 : 0)} ${units[unitIndex]}`;
}

export function AIProviderSettings() {
  const { showToast } = useToast();

  const [providers, setProviders] = useState<AIProviderStatus[]>([]);
  const [config, setConfig] = useState<AIConfiguration | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  const [ollamaUrl, setOllamaUrl] = useState('http://127.0.0.1:11434');
  const [ollamaConnectTimeout, setOllamaConnectTimeout] = useState('10');
  const [ollamaInferenceTimeout, setOllamaInferenceTimeout] = useState('60');
  const [ollamaTemperature, setOllamaTemperature] = useState('0.2');
  const [ollamaMaxTokens, setOllamaMaxTokens] = useState('');
  const [ollamaStreamDefault, setOllamaStreamDefault] = useState(true);
  const ollamaFormDirtyRef = useRef(false);

  const [cloudRuntimeForms, setCloudRuntimeForms] = useState<
    Record<ExtendedCloudProviderId, CloudRuntimeFormState>
  >({
    gemini: { ...DEFAULT_RUNTIME_FORM },
    groq: { ...DEFAULT_RUNTIME_FORM },
    openrouter: { ...DEFAULT_RUNTIME_FORM, connectTimeout: '15' },
  });
  const cloudFormDirtyRef = useRef<Record<ExtendedCloudProviderId, boolean>>({
    gemini: false,
    groq: false,
    openrouter: false,
  });
  const [openrouterSearchQuery, setOpenrouterSearchQuery] = useState('');
  const [openrouterFilter, setOpenrouterFilter] = useState<OpenRouterModelFilter>('all');
  const [pendingDisableFreeOnlyOpenRouter, setPendingDisableFreeOnlyOpenRouter] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());

  const [modelsByProvider, setModelsByProvider] = useState<Record<string, AIModelsListResponse>>({});
  const [apiKeyInputs, setApiKeyInputs] = useState<Record<string, string>>({});
  const [timeoutInputs, setTimeoutInputs] = useState<Record<string, string>>({});
  const [expandedConfigure, setExpandedConfigure] = useState<Record<string, boolean>>({});

  const [pullModelInput, setPullModelInput] = useState('');
  const [pendingPullModel, setPendingPullModel] = useState<string | null>(null);
  const [activePullJob, setActivePullJob] = useState<AIOllamaPullJobResponse | null>(null);
  const [pendingDeleteModel, setPendingDeleteModel] = useState<string | null>(null);

  const [pendingRemoveKeyProvider, setPendingRemoveKeyProvider] =
    useState<AIProviderStatus | null>(null);
  const [pendingDisconnectProvider, setPendingDisconnectProvider] =
    useState<AIProviderStatus | null>(null);
  const [fallbackProviderDraft, setFallbackProviderDraft] = useState<string>('groq');
  const [confirmEnableFallback, setConfirmEnableFallback] = useState(false);

  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [testPrompt, setTestPrompt] = useState('Reply with a brief greeting confirming readiness.');
  const [testJsonMode, setTestJsonMode] = useState(false);
  const [testStreamMode, setTestStreamMode] = useState(true);
  const testStreamTouchedRef = useRef(false);
  const testAbortRef = useRef<AbortController | null>(null);
  const [testOutput, setTestOutput] = useState('');
  const [testMeta, setTestMeta] = useState<string | null>(null);
  const [testError, setTestError] = useState<string | null>(null);
  const [lastQuotaAlert, setLastQuotaAlert] = useState<string | null>(null);

  const isPulling =
    activePullJob !== null &&
    (activePullJob.status === 'starting' ||
      activePullJob.status === 'pulling' ||
      activePullJob.status === 'verifying');

  const loadAIState = useCallback(async () => {
    try {
      const [providersRes, configRes] = await Promise.all([
        apiClient.listAIProviders(),
        apiClient.getAIConfiguration(),
      ]);
      setProviders(providersRes);
      setConfig(configRes);

      const nextTimeouts: Record<string, string> = {};
      for (const item of providersRes) {
        nextTimeouts[item.provider_id] = String(
          item.timeout_seconds ?? configRes.timeout_seconds ?? 60,
        );
      }
      setTimeoutInputs((prev) => ({ ...nextTimeouts, ...prev }));

      const ollama = providersRes.find((p) => p.provider_id === 'ollama');
      if (ollama && !ollamaFormDirtyRef.current) {
        const configuredUrl = ollama.configuration?.base_url;
        if (typeof configuredUrl === 'string' && configuredUrl.trim()) {
          setOllamaUrl(configuredUrl);
        }
        setOllamaConnectTimeout(String(ollama.connect_timeout_seconds ?? 10));
        setOllamaInferenceTimeout(String(ollama.timeout_seconds ?? configRes.timeout_seconds ?? 60));
        setOllamaTemperature(String(ollama.temperature ?? configRes.temperature ?? 0.2));
        setOllamaMaxTokens(ollama.max_tokens !== null && ollama.max_tokens !== undefined ? String(ollama.max_tokens) : '');
        setOllamaStreamDefault(ollama.stream_by_default ?? configRes.stream_by_default ?? true);
      }

      const nextRuntime: Partial<Record<ExtendedCloudProviderId, CloudRuntimeFormState>> = {};
      for (const pid of ['gemini', 'groq', 'openrouter'] as const) {
        const item = providersRes.find((p) => p.provider_id === pid);
        if (item && !cloudFormDirtyRef.current[pid]) {
          nextRuntime[pid] = {
            connectTimeout: String(
              item.connect_timeout_seconds ?? (pid === 'openrouter' ? 15 : 10),
            ),
            inferenceTimeout: String(item.timeout_seconds ?? configRes.timeout_seconds ?? 60),
            temperature: String(item.temperature ?? configRes.temperature ?? 0.2),
            maxTokens:
              item.max_tokens !== null && item.max_tokens !== undefined ? String(item.max_tokens) : '',
            streamDefault: item.stream_by_default ?? configRes.stream_by_default ?? true,
          };
        }
      }
      if (Object.keys(nextRuntime).length > 0) {
        setCloudRuntimeForms((prev) => ({ ...prev, ...nextRuntime }));
      }

      if (!testStreamTouchedRef.current) {
        const activeStream =
          configRes.active_provider?.stream_by_default ?? configRes.stream_by_default ?? true;
        setTestStreamMode(activeStream);
      }

      if (configRes.cloud_fallback_provider_id) {
        setFallbackProviderDraft(configRes.cloud_fallback_provider_id);
      }
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed to load AI settings.';
      showToast({ title: 'AI Settings Load Failed', message, variant: 'critical' });
    } finally {
      setIsLoading(false);
    }
  }, [showToast]);

  const handleRefreshModels = useCallback(
    async (providerId: string, silent = false) => {
      setBusyAction(`models-${providerId}`);
      try {
        const res = await apiClient.listAIModels(providerId, providerId === 'openrouter');
        setModelsByProvider((prev) => ({ ...prev, [providerId]: res }));
        if (!silent) {
          showToast({
            title: 'Models Refreshed',
            message: `Discovered ${res.models.length} model(s) on ${providerId}.`,
            variant: 'default',
          });
        }
        await loadAIState();
      } catch (error) {
        const message = error instanceof ApiError ? error.message : 'Failed to discover models.';
        if (!silent) {
          showToast({ title: 'Model Discovery Failed', message, variant: 'critical' });
        }
      } finally {
        setBusyAction(null);
      }
    },
    [loadAIState, showToast],
  );

  useEffect(() => {
    void loadAIState();
    const unsubscribe = websocketClient.subscribe((event) => {
      if (
        event.event_type === 'ai.provider_status_changed' ||
        event.event_type === 'ai.model_availability_changed' ||
        event.event_type === 'ai.provider_connection_failed' ||
        event.event_type === 'ai.provider_quota_exhausted'
      ) {
        void loadAIState();
      }
      if (event.event_type === 'ai.model_pull_progress') {
        const p = event.payload;
        setActivePullJob((prev) => {
          if (!prev || prev.pull_id !== p.pull_id) {
            return prev;
          }
          return {
            ...prev,
            status: (p.status as AIOllamaPullJobResponse['status']) ?? prev.status,
            progress_message: String(p.progress_message ?? prev.progress_message),
            percent: typeof p.percent === 'number' ? p.percent : prev.percent,
            completed_bytes:
              typeof p.completed_bytes === 'number' ? p.completed_bytes : prev.completed_bytes,
            total_bytes: typeof p.total_bytes === 'number' ? p.total_bytes : prev.total_bytes,
            completed: Boolean(p.completed),
            cancelled: Boolean(p.cancelled),
            error: typeof p.error === 'string' ? p.error : prev.error,
          };
        });
      }
    });
    return () => unsubscribe();
  }, [loadAIState]);

  useEffect(() => () => {
    testAbortRef.current?.abort();
  }, []);

  const hasActiveCooldown = providers.some(
    (item) => computeCooldownRemainingSec(item.cooldown_until, nowMs) > 0,
  );

  useEffect(() => {
    if (!hasActiveCooldown) {
      return;
    }
    const timer = window.setInterval(() => {
      setNowMs(Date.now());
    }, 1000);
    return () => window.clearInterval(timer);
  }, [hasActiveCooldown]);

  useEffect(() => {
    if (!activePullJob || !isPulling) {
      return;
    }
    const timer = window.setInterval(() => {
      void apiClient
        .getOllamaPullJob(activePullJob.pull_id)
        .then((latest) => {
          setActivePullJob(latest);
          if (latest.completed) {
            setPullModelInput('');
            showToast({
              title: 'Ollama Model Ready',
              message: latest.progress_message,
              variant: 'default',
            });
            void handleRefreshModels('ollama', true);
          } else if (latest.status === 'failed' && latest.error) {
            showToast({
              title: 'Model Download Failed',
              message: latest.error,
              variant: 'critical',
            });
          }
        })
        .catch(() => {
          // Ignore transient polling error; WebSocket or retry handles updates
        });
    }, 350);
    return () => window.clearInterval(timer);
  }, [activePullJob, handleRefreshModels, isPulling, showToast]);

  const ollamaProvider = providers.find((p) => p.provider_id === 'ollama') ?? null;
  const activeProvider =
    providers.find((p) => p.provider_id === config?.selected_provider_id) ??
    config?.active_provider ??
    null;

  const toggleConfigurePanel = (providerId: string) => {
    setExpandedConfigure((prev) => ({ ...prev, [providerId]: !prev[providerId] }));
  };

  const handleSelectProvider = async (providerId: string) => {
    setBusyAction(`select-${providerId}`);
    try {
      await apiClient.updateAIConfiguration({ selected_provider_id: providerId });
      setLastQuotaAlert(null);
      showToast({
        title: 'Default Provider Updated',
        message: `Switched active AI provider to '${providerId}'.`,
        variant: 'default',
      });
      await loadAIState();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed to switch provider.';
      showToast({ title: 'Provider Selection Failed', message, variant: 'critical' });
    } finally {
      setBusyAction(null);
    }
  };

  const handleToggleProvider = async (provider: AIProviderStatus) => {
    setBusyAction(`toggle-${provider.provider_id}`);
    try {
      await apiClient.patchAIProvider(provider.provider_id, {
        is_enabled: !provider.is_enabled,
      });
      showToast({
        title: provider.is_enabled ? 'Provider Disabled' : 'Provider Enabled',
        message: `${provider.provider_name} updated.`,
        variant: 'default',
      });
      await loadAIState();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed to update provider.';
      showToast({ title: 'Update Failed', message, variant: 'critical' });
    } finally {
      setBusyAction(null);
    }
  };

  const handleSaveTimeout = async (providerId: string) => {
    const raw = Number(timeoutInputs[providerId]);
    if (!Number.isFinite(raw) || raw < 1 || raw > 600) {
      showToast({
        title: 'Invalid Timeout',
        message: 'Timeout must be between 1 and 600 seconds.',
        variant: 'critical',
      });
      return;
    }
    setBusyAction(`timeout-${providerId}`);
    try {
      await apiClient.patchAIProvider(providerId, { timeout_seconds: raw });
      showToast({
        title: 'Timeout Updated',
        message: `Saved ${raw}s request timeout for '${providerId}'.`,
        variant: 'default',
      });
      await loadAIState();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed to update timeout.';
      showToast({ title: 'Timeout Update Failed', message, variant: 'critical' });
    } finally {
      setBusyAction(null);
    }
  };

  const handleSaveOllamaConfig = async (event: FormEvent) => {
    event.preventDefault();
    if (!ollamaUrl.trim()) {
      return;
    }
    const connectT = Number(ollamaConnectTimeout);
    if (!Number.isFinite(connectT) || connectT < 1 || connectT > 60) {
      showToast({
        title: 'Invalid Connection Timeout',
        message: 'Connection timeout must be between 1 and 60 seconds.',
        variant: 'critical',
      });
      return;
    }
    const inferT = Number(ollamaInferenceTimeout);
    if (!Number.isFinite(inferT) || inferT < 1 || inferT > 600) {
      showToast({
        title: 'Invalid Inference Timeout',
        message: 'Inference timeout must be between 1 and 600 seconds.',
        variant: 'critical',
      });
      return;
    }
    const tempVal = Number(ollamaTemperature);
    if (!Number.isFinite(tempVal) || tempVal < 0 || tempVal > 2) {
      showToast({
        title: 'Invalid Temperature',
        message: 'Temperature must be between 0.0 and 2.0.',
        variant: 'critical',
      });
      return;
    }
    let maxTokVal: number | null = null;
    if (ollamaMaxTokens.trim()) {
      const parsedMax = Number(ollamaMaxTokens);
      if (!Number.isInteger(parsedMax) || parsedMax < 1 || parsedMax > 32768) {
        showToast({
          title: 'Invalid Max Output Tokens',
          message: 'Max output tokens must be an integer between 1 and 32768.',
          variant: 'critical',
        });
        return;
      }
      maxTokVal = parsedMax;
    }

    setBusyAction('ollama-config');
    try {
      await apiClient.patchAIProvider('ollama', {
        base_url: ollamaUrl.trim(),
        connect_timeout_seconds: connectT,
        timeout_seconds: inferT,
        temperature: tempVal,
        max_tokens: maxTokVal,
        stream_by_default: ollamaStreamDefault,
      });
      ollamaFormDirtyRef.current = false;
      if (!testStreamTouchedRef.current) {
        setTestStreamMode(ollamaStreamDefault);
      }
      showToast({
        title: 'Ollama Configuration Saved',
        message: 'Run Connect or Test Connection to verify the local Ollama daemon.',
        variant: 'default',
      });
      await loadAIState();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Invalid Ollama configuration.';
      showToast({ title: 'Save Configuration Failed', message, variant: 'critical' });
    } finally {
      setBusyAction(null);
    }
  };

  const handleConnectProvider = async (providerId: string) => {
    setBusyAction(`connect-${providerId}`);
    try {
      const result = await apiClient.connectAIProvider(providerId);
      if (result.success) {
        setLastQuotaAlert(null);
        showToast({
          title: 'Provider Connected',
          message: result.message,
          variant: 'default',
        });
        await handleRefreshModels(providerId, true);
      } else {
        showToast({
          title: 'Connection Failed',
          message: result.message,
          variant: 'critical',
        });
      }
      await loadAIState();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Connect operation failed.';
      showToast({ title: 'Connect Failed', message, variant: 'critical' });
    } finally {
      setBusyAction(null);
    }
  };

  const handleTestConnection = async (providerId: string) => {
    setBusyAction(`test-${providerId}`);
    try {
      const result = await apiClient.testAIProviderConnection(providerId);
      if (result.success) {
        setLastQuotaAlert(null);
        showToast({
          title: 'Connection Verified',
          message: result.message,
          variant: 'default',
        });
        await handleRefreshModels(providerId, true);
      } else {
        if (result.status === 'quota_exhausted') {
          setLastQuotaAlert(result.message);
        }
        showToast({
          title: 'Connection Failed',
          message: result.message,
          variant: 'critical',
        });
      }
      await loadAIState();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Connection test error.';
      showToast({ title: 'Test Connection Error', message, variant: 'critical' });
    } finally {
      setBusyAction(null);
    }
  };

  const handleSelectModel = async (providerId: string, modelId: string) => {
    setBusyAction(`model-select-${providerId}`);
    try {
      await apiClient.patchAIProvider(providerId, {
        selected_model: modelId || null,
      });
      showToast({
        title: 'Model Selected',
        message: modelId ? `Selected '${modelId}' for ${providerId}.` : 'Cleared model selection.',
        variant: 'default',
      });
      await loadAIState();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed to select model.';
      showToast({ title: 'Model Selection Rejected', message, variant: 'critical' });
    } finally {
      setBusyAction(null);
    }
  };

  const handleConfirmPullModel = async () => {
    if (!pendingPullModel) {
      return;
    }
    const targetModel = pendingPullModel;
    setBusyAction('pull-start');
    try {
      const job = await apiClient.startOllamaModelPull(targetModel, true);
      setActivePullJob(job);
      setPendingPullModel(null);
      showToast({
        title: 'Model Download Started',
        message: `Tracking download progress for '${targetModel}'.`,
        variant: 'default',
      });
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed to start model download.';
      showToast({ title: 'Model Download Failed', message, variant: 'critical' });
    } finally {
      setBusyAction(null);
    }
  };

  const handleCancelPullJob = async () => {
    if (!activePullJob) {
      return;
    }
    setBusyAction('pull-cancel');
    try {
      const cancelled = await apiClient.cancelOllamaPullJob(activePullJob.pull_id);
      setActivePullJob(cancelled);
      showToast({
        title: 'Download Cancelled',
        message: cancelled.progress_message,
        variant: 'default',
      });
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed to cancel download.';
      showToast({ title: 'Cancel Failed', message, variant: 'critical' });
    } finally {
      setBusyAction(null);
    }
  };

  const handleConfirmDeleteModel = async () => {
    if (!pendingDeleteModel) {
      return;
    }
    const target = pendingDeleteModel;
    setBusyAction(`delete-model-${target}`);
    try {
      const res = await apiClient.deleteOllamaModel(target, true);
      setPendingDeleteModel(null);
      showToast({
        title: 'Model Deleted',
        message: res.message,
        variant: 'default',
      });
      await handleRefreshModels('ollama', true);
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed to delete model.';
      showToast({ title: 'Model Deletion Failed', message, variant: 'critical' });
    } finally {
      setBusyAction(null);
    }
  };

  const handleSaveCloudKey = async (providerId: string, event: FormEvent) => {
    event.preventDefault();
    const trimmed = (apiKeyInputs[providerId] ?? '').trim();
    if (!trimmed) {
      return;
    }
    setBusyAction(`save-key-${providerId}`);
    try {
      await apiClient.patchAIProvider(providerId, { api_key: trimmed });
      setApiKeyInputs((prev) => ({ ...prev, [providerId]: '' }));
      setModelsByProvider((prev) => {
        const next = { ...prev };
        delete next[providerId];
        return next;
      });
      showToast({
        title: 'API Key Encrypted',
        message: `Stored '${providerId}' key via Windows DPAPI. Run Connect or Test Connection to verify access.`,
        variant: 'default',
      });
      await loadAIState();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed to save API key.';
      showToast({ title: 'Credential Save Failed', message, variant: 'critical' });
    } finally {
      setBusyAction(null);
    }
  };

  const handleConfirmRemoveCloudKey = async () => {
    if (!pendingRemoveKeyProvider) {
      return;
    }
    const target = pendingRemoveKeyProvider;
    setBusyAction(`remove-key-${target.provider_id}`);
    try {
      await apiClient.patchAIProvider(target.provider_id, { clear_api_key: true });
      setModelsByProvider((prev) => {
        const next = { ...prev };
        delete next[target.provider_id];
        return next;
      });
      setPendingRemoveKeyProvider(null);
      showToast({
        title: 'API Key Removed',
        message: `Deleted encrypted credential for '${target.provider_name}' from Windows DPAPI vault.`,
        variant: 'default',
      });
      await loadAIState();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed to remove API key.';
      showToast({ title: 'Credential Removal Failed', message, variant: 'critical' });
    } finally {
      setBusyAction(null);
    }
  };

  const handleSaveCloudRuntimeConfig = async (
    providerId: ExtendedCloudProviderId,
    event: FormEvent,
  ) => {
    event.preventDefault();
    const draft = cloudRuntimeForms[providerId];
    const label = getExtendedCloudLabel(providerId);
    const connectT = Number(draft.connectTimeout);
    if (!Number.isFinite(connectT) || connectT < 1 || connectT > 60) {
      showToast({
        title: 'Invalid Connection Timeout',
        message: 'Connection timeout must be between 1 and 60 seconds.',
        variant: 'critical',
      });
      return;
    }
    const inferT = Number(draft.inferenceTimeout);
    if (!Number.isFinite(inferT) || inferT < 1 || inferT > 600) {
      showToast({
        title: 'Invalid Inference Timeout',
        message: 'Inference timeout must be between 1 and 600 seconds.',
        variant: 'critical',
      });
      return;
    }
    const tempVal = Number(draft.temperature);
    if (!Number.isFinite(tempVal) || tempVal < 0 || tempVal > 2) {
      showToast({
        title: 'Invalid Temperature',
        message: 'Temperature must be between 0.0 and 2.0.',
        variant: 'critical',
      });
      return;
    }
    let maxTokVal: number | null = null;
    if (draft.maxTokens.trim()) {
      const parsedMax = Number(draft.maxTokens);
      if (!Number.isInteger(parsedMax) || parsedMax < 1 || parsedMax > 32768) {
        showToast({
          title: 'Invalid Max Output Tokens',
          message: 'Max output tokens must be an integer between 1 and 32768.',
          variant: 'critical',
        });
        return;
      }
      maxTokVal = parsedMax;
    }

    setBusyAction(`${providerId}-config`);
    try {
      await apiClient.patchAIProvider(providerId, {
        connect_timeout_seconds: connectT,
        timeout_seconds: inferT,
        temperature: tempVal,
        max_tokens: maxTokVal,
        stream_by_default: draft.streamDefault,
      });
      cloudFormDirtyRef.current[providerId] = false;
      if (!testStreamTouchedRef.current && config?.selected_provider_id === providerId) {
        setTestStreamMode(draft.streamDefault);
      }
      showToast({
        title: `${label} Configuration Saved`,
        message: `Saved independent ${label} connection and generation defaults.`,
        variant: 'default',
      });
      await loadAIState();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : `Invalid ${label} configuration.`;
      showToast({ title: 'Save Configuration Failed', message, variant: 'critical' });
    } finally {
      setBusyAction(null);
    }
  };

  const handleSetOpenRouterFreeOnly = async (
    freeOnly: boolean,
    confirmAllowPaidModels = false,
  ) => {
    setBusyAction('openrouter-free-mode');
    try {
      await apiClient.patchAIProvider('openrouter', {
        free_models_only: freeOnly,
        confirm_allow_paid_models: confirmAllowPaidModels,
      });
      setPendingDisableFreeOnlyOpenRouter(false);
      await handleRefreshModels('openrouter', true);
      showToast({
        title: freeOnly ? 'Free Models Only Restored' : 'Paid OpenRouter Models Allowed',
        message: freeOnly
          ? 'OpenRouter selection is restricted strictly to verified $0 free models.'
          : 'You explicitly confirmed allowing non-zero paid OpenRouter models. Selected model was preserved.',
        variant: 'default',
      });
    } catch (error) {
      const message =
        error instanceof ApiError ? error.message : 'Failed to update OpenRouter pricing mode.';
      showToast({ title: 'Pricing Mode Update Failed', message, variant: 'critical' });
    } finally {
      setBusyAction(null);
    }
  };

  const handleConfirmDisconnect = async () => {
    if (!pendingDisconnectProvider) {
      return;
    }
    const target = pendingDisconnectProvider;
    setBusyAction(`disconnect-${target.provider_id}`);
    try {
      await apiClient.disconnectAIProvider(target.provider_id);
      setModelsByProvider((prev) => {
        const next = { ...prev };
        delete next[target.provider_id];
        return next;
      });
      setPendingDisconnectProvider(null);
      showToast({
        title: 'Provider Disconnected',
        message: target.requires_api_key
          ? `Disconnected '${target.provider_name}' and purged encrypted key from DPAPI vault.`
          : `Disconnected '${target.provider_name}'.`,
        variant: 'default',
      });
      await loadAIState();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed to disconnect provider.';
      showToast({ title: 'Disconnect Failed', message, variant: 'critical' });
    } finally {
      setBusyAction(null);
    }
  };

  const handleToggleAllowCloud = async (allow: boolean) => {
    setBusyAction('toggle-allow-cloud');
    try {
      await apiClient.updateAIConfiguration({ allow_cloud_providers: allow });
      showToast({
        title: allow ? 'Cloud Providers Permitted' : 'Strict Local-Only Enforced',
        message: allow
          ? 'Configured free-tier cloud providers can now be selected manually.'
          : 'All cloud AI providers and fallbacks disabled cleanly.',
        variant: 'default',
      });
      await loadAIState();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed to update cloud preference.';
      showToast({ title: 'Policy Update Failed', message, variant: 'critical' });
    } finally {
      setBusyAction(null);
    }
  };

  const handleEnableApprovedFallback = async () => {
    setBusyAction('enable-fallback');
    try {
      await apiClient.updateAIConfiguration({
        cloud_fallback_provider_id: fallbackProviderDraft,
        cloud_fallback_enabled: true,
      });
      setConfirmEnableFallback(false);
      showToast({
        title: 'Approved Cloud Fallback Enabled',
        message: `Local Ollama errors may fall back only to '${fallbackProviderDraft}'.`,
        variant: 'default',
      });
      await loadAIState();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Could not enable cloud fallback.';
      setConfirmEnableFallback(false);
      showToast({ title: 'Fallback Configuration Rejected', message, variant: 'critical' });
    } finally {
      setBusyAction(null);
    }
  };

  const handleDisableFallback = async () => {
    setBusyAction('disable-fallback');
    try {
      await apiClient.updateAIConfiguration({ cloud_fallback_enabled: false });
      showToast({
        title: 'Cloud Fallback Disabled',
        message: 'Requests fail closed without switching away from local Ollama.',
        variant: 'default',
      });
      await loadAIState();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed to disable fallback.';
      showToast({ title: 'Update Failed', message, variant: 'critical' });
    } finally {
      setBusyAction(null);
    }
  };

  const handleRunTestPrompt = async (event: FormEvent) => {
    event.preventDefault();
    if (!testPrompt.trim()) {
      return;
    }
    testAbortRef.current?.abort();
    const controller = new AbortController();
    testAbortRef.current = controller;

    setBusyAction('generate-test');
    setTestOutput('');
    setTestMeta(null);
    setTestError(null);
    setLastQuotaAlert(null);
    const startedMs = performance.now();

    try {
      if (testStreamMode && !testJsonMode) {
        let collected = '';
        let modelName = '';
        let providerName = '';
        let usageText = '';
        await apiClient.streamAITest(
          {
            prompt: testPrompt.trim(),
            response_format: 'text',
          },
          (frame) => {
            if (frame.type === 'error') {
              throw new ApiError(frame.message ?? 'Streaming error.', {
                status: 429,
                code: frame.error ?? 'AI_STREAM_ERROR',
              });
            }
            if (frame.type === 'chunk') {
              collected += frame.delta ?? '';
              modelName = frame.model ?? modelName;
              providerName = frame.provider_id ?? providerName;
              if (frame.usage?.total_tokens) {
                usageText = `, ${frame.usage.total_tokens} tokens`;
              }
              setTestOutput(collected);
            }
          },
          controller.signal,
        );
        const durationMs = Math.round(performance.now() - startedMs);
        setTestMeta(
          `Completed in ${durationMs}ms (${providerName || activeProvider?.provider_id} / ${modelName || activeProvider?.selected_model || 'default'}${usageText})`,
        );
      } else {
        const res = await apiClient.generateAITest(
          {
            prompt: testPrompt.trim(),
            response_format: testJsonMode ? 'json' : 'text',
          },
          controller.signal,
        );
        setTestOutput(
          res.structured_output ? JSON.stringify(res.structured_output, null, 2) : res.content,
        );
        setTestMeta(
          `Completed in ${res.latency_ms}ms (${res.provider_id} / ${res.model}` +
            `${res.usage.total_tokens ? `, ${res.usage.total_tokens} tokens` : ''})`,
        );
      }
    } catch (error) {
      const isCancelled =
        controller.signal.aborted ||
        (error instanceof DOMException && error.name === 'AbortError');
      if (isCancelled) {
        setTestError('Inference request cancelled by user.');
        setTestMeta('Cancelled');
        showToast({
          title: 'Inference Cancelled',
          message: 'Stopped pending AI inference request.',
          variant: 'default',
        });
      } else {
        const apiErr = error instanceof ApiError ? error : null;
        const message = apiErr ? apiErr.message : 'AI generation failed.';
        setTestError(message);
        setTestMeta('Failed');
        if (apiErr?.code === 'FREE_QUOTA_EXHAUSTED') {
          setLastQuotaAlert(message);
        }
        showToast({ title: 'AI Generation Failed', message, variant: 'critical' });
        await loadAIState();
      }
    } finally {
      testAbortRef.current = null;
      setBusyAction(null);
    }
  };

  const handleCancelTestPrompt = () => {
    testAbortRef.current?.abort();
  };

  if (isLoading) {
    return (
      <section className="settings-page__panel">
        <div className="settings-page__header">
          <h2>AI Providers &amp; Free-Tier Configuration</h2>
          <span className="settings-page__hint">Loading provider registry...</span>
        </div>
      </section>
    );
  }

  return (
    <div className="ai-settings">
      {/* AI Provider Overview */}
      <section className="settings-page__panel ai-settings__overview">
        <div className="settings-page__header">
          <h2>AI Provider Overview</h2>
          <span className="ai-settings__policy-badge">ZERO-COST POLICY ENFORCED</span>
        </div>

        <div className="ai-settings__policy-banner">
          <p className="ai-settings__policy-text">
            Four independent providers integrated (Ollama local + Gemini, Groq, and OpenRouter
            free tiers). Paid models and silent cloud switches are blocked by the backend.
          </p>
        </div>

        {lastQuotaAlert && (
          <div className="ai-settings__alert" role="alert">
            <span>{lastQuotaAlert}</span>
            {config?.selected_provider_id !== 'ollama' && (
              <button
                type="button"
                className="settings-page__secondary-btn"
                onClick={() => void handleSelectProvider('ollama')}
                disabled={busyAction !== null}
              >
                Switch to Local Ollama
              </button>
            )}
          </div>
        )}

        <div className="ai-settings__meta-grid">
          <div className="ai-settings__meta-item">
            <span className="ai-settings__meta-label">Default Provider</span>
            <span className="ai-settings__meta-value mono">
              {activeProvider ? `${activeProvider.provider_name} (${activeProvider.provider_id})` : 'ollama'}
            </span>
          </div>
          <div className="ai-settings__meta-item">
            <span className="ai-settings__meta-label">Active Model</span>
            <span className="ai-settings__meta-value mono">
              {config?.selected_model_id ?? 'Provider default / unselected'}
            </span>
          </div>
          <div className="ai-settings__meta-item">
            <span className="ai-settings__meta-label">Connection Status</span>
            <span
              className={`ai-settings__status-pill ${getStatusPillModifier(
                activeProvider?.connection_status ?? 'unknown',
              )}`}
            >
              {formatStatusLabel(activeProvider?.connection_status ?? 'unknown')}
            </span>
          </div>
          <div className="ai-settings__meta-item">
            <span className="ai-settings__meta-label">Authentication</span>
            <span className="ai-settings__meta-value mono">
              {activeProvider ? authStatusLabel(activeProvider) : 'LOCAL'}
            </span>
          </div>
          <div className="ai-settings__meta-item">
            <span className="ai-settings__meta-label">Last Connected</span>
            <span className="ai-settings__meta-value mono">
              {formatTimestamp(activeProvider?.last_connected_at ?? null)}
            </span>
          </div>
          <div className="ai-settings__meta-item">
            <span className="ai-settings__meta-label">Cloud Fallback Policy</span>
            <span className="ai-settings__meta-value mono">
              {config?.cloud_fallback_enabled && config.cloud_fallback_provider_id
                ? `APPROVED -> ${config.cloud_fallback_provider_id.toUpperCase()}`
                : 'DISABLED (EXPLICIT SWITCH ONLY)'}
            </span>
          </div>
        </div>

        {/* Cloud permission and explicit fallback policy controls */}
        <div className="ai-settings__hardware">
          <div className="ai-settings__form-row">
            <label className="ai-settings__checkbox-label">
              <input
                type="checkbox"
                checked={config?.allow_cloud_providers ?? true}
                onChange={(e) => void handleToggleAllowCloud(e.target.checked)}
                disabled={busyAction !== null}
              />
              Allow manual selection of configured free-tier cloud providers (Gemini, Groq, OpenRouter)
            </label>
          </div>
          <div className="ai-settings__form-row">
            <span className="ai-settings__note">
              Optional Local -&gt; Cloud Fallback (disabled by default; requires explicit approval):
            </span>
            <select
              className="ai-settings__select mono"
              aria-label="Approved fallback cloud provider"
              value={fallbackProviderDraft}
              onChange={(e) => setFallbackProviderDraft(e.target.value)}
              disabled={busyAction !== null || !(config?.allow_cloud_providers ?? true)}
            >
              {CLOUD_PROVIDER_ORDER.map((id) => (
                <option key={id} value={id}>
                  {CLOUD_PROVIDER_META[id].title} ({id})
                </option>
              ))}
            </select>
            {config?.cloud_fallback_enabled ? (
              <button
                type="button"
                className="settings-page__secondary-btn"
                disabled={busyAction !== null}
                onClick={() => void handleDisableFallback()}
              >
                Disable Cloud Fallback
              </button>
            ) : (
              <button
                type="button"
                className="settings-page__secondary-btn"
                disabled={busyAction !== null || !(config?.allow_cloud_providers ?? true)}
                onClick={() => setConfirmEnableFallback(true)}
              >
                Approve Cloud Fallback...
              </button>
            )}
          </div>
        </div>
      </section>

      {/* Multi-Provider Registry Grid (All 4 Providers) */}
      <section className="settings-page__panel">
        <div className="settings-page__header">
          <h2>AI Providers (4 Integrated Backends)</h2>
          <span className="settings-page__hint">
            Select active default provider, inspect status, configure, test, or disconnect
          </span>
        </div>

        <div className="ai-settings__provider-cards">
          {providers.length === 0 ? (
            <p className="ai-settings__note">No AI providers are currently registered.</p>
          ) : (
            providers.map((provider) => {
            const isSelected = config?.selected_provider_id === provider.provider_id;
            const meta = CLOUD_PROVIDER_META[provider.provider_id];
            const modelState = modelsByProvider[provider.provider_id];
            const discoveredModels = modelState?.models ?? [];
            const isConfigureOpen = expandedConfigure[provider.provider_id] ?? true;
            const extendedPid: ExtendedCloudProviderId | null =
              provider.provider_id === 'gemini' ||
              provider.provider_id === 'groq' ||
              provider.provider_id === 'openrouter'
                ? provider.provider_id
                : null;
            const isExtendedCloud = extendedPid !== null;
            const extendedLabel = extendedPid ? getExtendedCloudLabel(extendedPid) : 'Provider';
            const openrouterFreeOnly =
              provider.provider_id === 'openrouter' ? provider.free_models_only !== false : true;
            const cooldownRemainingSec = computeCooldownRemainingSec(provider.cooldown_until, nowMs);
            const rateLimitSummary = formatRateLimitTelemetry(provider, cooldownRemainingSec);

            return (
              <article
                key={provider.provider_id}
                className={`ai-settings__card ${isSelected ? 'ai-settings__card--selected' : ''}`}
              >
                <div className="ai-settings__card-header">
                  <div>
                    <h3 className="ai-settings__card-title">
                      {meta ? meta.title : 'Ollama'}
                    </h3>
                    <span className="ai-settings__card-sub">
                      {meta ? meta.subtitle : 'Primary Recommended Local Provider'}
                    </span>
                  </div>
                  <span
                    className={`ai-settings__status-pill ${getStatusPillModifier(
                      provider.connection_status,
                    )}`}
                  >
                    {formatStatusLabel(provider.connection_status)}
                  </span>
                </div>

                <div className="ai-settings__badges">
                  <span className="ai-settings__tag mono">
                    {provider.provider_type === 'local' ? 'LOCAL AI' : 'CLOUD AI'}
                  </span>
                  <span className="ai-settings__tag mono">
                    {provider.pricing_category.toUpperCase()}
                  </span>
                  <span className="ai-settings__tag mono">{authStatusLabel(provider)}</span>
                  {provider.provider_id === 'openrouter' && (
                    <span
                      className={`ai-settings__tag mono ${
                        !openrouterFreeOnly ? 'ai-settings__status-pill--critical' : ''
                      }`}
                    >
                      {openrouterFreeOnly ? 'FREE MODELS ONLY' : 'PAID MODELS ALLOWED'}
                    </span>
                  )}
                  {provider.provider_id === 'ollama' && provider.ollama_installed !== null && (
                    <span className="ai-settings__tag mono">
                      {provider.ollama_installed ? 'BINARY DETECTED' : 'NOT INSTALLED'}
                    </span>
                  )}
                </div>

                <div className="ai-settings__provider-stats mono">
                  {provider.provider_id === 'ollama' && (
                    <div>
                      Endpoint:{' '}
                      <strong>
                        {String(provider.configuration?.base_url ?? 'http://127.0.0.1:11434')}
                      </strong>
                    </div>
                  )}
                  <div>
                    Active Model:{' '}
                    <strong>
                      {provider.selected_model ??
                        (meta ? meta.defaultModelHint : 'None selected')}
                    </strong>
                    {provider.provider_id === 'ollama' &&
                      provider.selected_model &&
                      provider.selected_model_available === false && (
                        <span> (MISSING LOCALLY)</span>
                      )}
                    {isExtendedCloud &&
                      provider.selected_model &&
                      provider.selected_model_available === false && (
                        <span> (UNAVAILABLE / DEPRECATED)</span>
                      )}
                  </div>
                  <div>Last Connected: {formatTimestamp(provider.last_connected_at)}</div>
                  <div>
                    Timeouts:{' '}
                    {provider.provider_id === 'ollama' || isExtendedCloud
                      ? `connect ${provider.connect_timeout_seconds ?? 10}s / inference ${provider.timeout_seconds ?? config?.timeout_seconds ?? 60}s`
                      : `${provider.timeout_seconds ?? config?.timeout_seconds ?? 60}s`}
                  </div>
                  {rateLimitSummary && <div>Rate Limit: {rateLimitSummary}</div>}
                </div>

                {provider.provider_id === 'ollama' &&
                  provider.selected_model &&
                  provider.selected_model_available === false && (
                    <p className="ai-settings__warning-line mono" role="status">
                      Selected model &apos;{provider.selected_model}&apos; is not currently
                      installed locally. Select another model or pull it below.
                    </p>
                  )}

                {isExtendedCloud &&
                  provider.selected_model &&
                  provider.selected_model_available === false && (
                    <p className="ai-settings__warning-line mono" role="status">
                      {extendedPid === 'openrouter'
                        ? `Selected OpenRouter model '${provider.selected_model}' is unavailable, lacks verified pricing, or is blocked under Free Models Only mode. Choose an eligible model or update OpenRouter settings.`
                        : `Selected ${extendedLabel} model '${provider.selected_model}' is deprecated or unavailable. Click Refresh Models and choose an active Free Tier model.`}
                    </p>
                  )}

                {provider.provider_id === 'ollama' && provider.ollama_installed === false && (
                  <p className="ai-settings__note mono">
                    Windows install: https://ollama.com/download/windows (never auto-installed)
                  </p>
                )}

                {provider.provider_id === 'gemini' && !provider.has_api_key && (
                  <p className="ai-settings__note mono">
                    Free Tier AI Studio key: https://aistudio.google.com/ (RPM/TPM/RPD limits apply)
                  </p>
                )}

                {provider.provider_id === 'groq' && !provider.has_api_key && (
                  <p className="ai-settings__note mono">
                    Free Groq Console key: https://console.groq.com/ (RPM/RPD/TPM/TPD limits apply)
                  </p>
                )}

                {provider.provider_id === 'openrouter' && !provider.has_api_key && (
                  <p className="ai-settings__note mono">
                    Free OpenRouter key: https://openrouter.ai/keys (free-models-only verified by
                    default)
                  </p>
                )}

                {provider.last_error && (
                  <div className="ai-settings__form-row">
                    <p className="ai-settings__error-line mono" role="status">
                      Last Error: {provider.last_error}
                    </p>
                    {provider.is_enabled &&
                      (!provider.requires_api_key || provider.has_api_key) &&
                      provider.connection_status !== 'quota_exhausted' && (
                        <button
                          type="button"
                          className="settings-page__secondary-btn"
                          aria-label={`Retry ${meta ? meta.title : provider.provider_name}`}
                          disabled={busyAction !== null || cooldownRemainingSec > 0}
                          onClick={() => void handleTestConnection(provider.provider_id)}
                        >
                          {cooldownRemainingSec > 0
                            ? `Retry (${cooldownRemainingSec}s)`
                            : 'Retry'}
                        </button>
                      )}
                  </div>
                )}

                {provider.connection_message && (
                  <p className="ai-settings__note mono">{provider.connection_message}</p>
                )}

                <div className="ai-settings__card-actions">
                  <button
                    type="button"
                    className="settings-page__primary-btn"
                    disabled={isSelected || !provider.is_enabled || busyAction !== null}
                    onClick={() => void handleSelectProvider(provider.provider_id)}
                  >
                    {isSelected ? 'Default Provider' : `Set ${meta ? meta.title : 'Ollama'} Default`}
                  </button>
                  {provider.provider_id === 'ollama' && (
                    <button
                      type="button"
                      className="settings-page__secondary-btn"
                      disabled={busyAction !== null}
                      onClick={() => void handleConnectProvider('ollama')}
                    >
                      {busyAction === 'connect-ollama' ? 'Connecting...' : 'Connect'}
                    </button>
                  )}
                  {isExtendedCloud && (
                    <button
                      type="button"
                      className="settings-page__secondary-btn"
                      disabled={busyAction !== null}
                      onClick={() => void handleConnectProvider(provider.provider_id)}
                    >
                      {busyAction === `connect-${provider.provider_id}`
                        ? 'Connecting...'
                        : `Connect ${extendedLabel}`}
                    </button>
                  )}
                  <button
                    type="button"
                    className="settings-page__secondary-btn"
                    disabled={
                      busyAction !== null ||
                      !provider.is_enabled ||
                      (provider.requires_api_key && !provider.has_api_key)
                    }
                    onClick={() => void handleTestConnection(provider.provider_id)}
                  >
                    {busyAction === `test-${provider.provider_id}` ? 'Testing...' : 'Test Connection'}
                  </button>
                  <button
                    type="button"
                    className="settings-page__secondary-btn"
                    disabled={busyAction !== null}
                    onClick={() => toggleConfigurePanel(provider.provider_id)}
                  >
                    {isConfigureOpen ? 'Hide Config' : 'Configure'}
                  </button>
                  <button
                    type="button"
                    className="settings-page__secondary-btn"
                    disabled={busyAction !== null}
                    onClick={() => void handleToggleProvider(provider)}
                  >
                    {provider.is_enabled ? 'Disable' : 'Enable'}
                  </button>
                  <button
                    type="button"
                    className="settings-page__danger-btn"
                    disabled={
                      busyAction !== null ||
                      (provider.requires_api_key
                        ? !provider.has_api_key && provider.connection_status === 'unconfigured'
                        : provider.connection_status === 'disconnected')
                    }
                    onClick={() => setPendingDisconnectProvider(provider)}
                  >
                    Disconnect
                  </button>
                </div>

                {isConfigureOpen && (
                  <div className="ai-settings__config-drawer">
                    {provider.provider_id === 'ollama' ? (
                      <form
                        className="ai-settings__config-drawer"
                        onSubmit={(e) => void handleSaveOllamaConfig(e)}
                      >
                        <div className="ai-settings__field">
                          <label htmlFor="ollama-base-url">Service Endpoint (Loopback Only)</label>
                          <input
                            id="ollama-base-url"
                            type="url"
                            className="ai-settings__input mono"
                            aria-label="Ollama server URL"
                            placeholder="http://127.0.0.1:11434"
                            value={ollamaUrl}
                            onChange={(e) => {
                              ollamaFormDirtyRef.current = true;
                              setOllamaUrl(e.target.value);
                            }}
                            required
                          />
                        </div>

                        <div className="ai-settings__field-grid">
                          <div className="ai-settings__field">
                            <label htmlFor="ollama-connect-timeout">Connection Timeout (s)</label>
                            <input
                              id="ollama-connect-timeout"
                              type="number"
                              min={1}
                              max={60}
                              step="any"
                              className="ai-settings__input mono"
                              aria-label="Ollama connection timeout seconds"
                              value={ollamaConnectTimeout}
                              onChange={(e) => {
                                ollamaFormDirtyRef.current = true;
                                setOllamaConnectTimeout(e.target.value);
                              }}
                            />
                          </div>
                          <div className="ai-settings__field">
                            <label htmlFor="ollama-inference-timeout">Inference Timeout (s)</label>
                            <input
                              id="ollama-inference-timeout"
                              type="number"
                              min={1}
                              max={600}
                              step="any"
                              className="ai-settings__input mono"
                              aria-label="Ollama timeout seconds"
                              value={ollamaInferenceTimeout}
                              onChange={(e) => {
                                ollamaFormDirtyRef.current = true;
                                setOllamaInferenceTimeout(e.target.value);
                              }}
                            />
                          </div>
                          <div className="ai-settings__field">
                            <label htmlFor="ollama-temperature">Default Temperature (0–2)</label>
                            <input
                              id="ollama-temperature"
                              type="number"
                              min={0}
                              max={2}
                              step="any"
                              className="ai-settings__input mono"
                              aria-label="Ollama default temperature"
                              value={ollamaTemperature}
                              onChange={(e) => {
                                ollamaFormDirtyRef.current = true;
                                setOllamaTemperature(e.target.value);
                              }}
                            />
                          </div>
                          <div className="ai-settings__field">
                            <label htmlFor="ollama-max-tokens">Max Output Tokens</label>
                            <input
                              id="ollama-max-tokens"
                              type="number"
                              min={1}
                              max={32768}
                              step={1}
                              placeholder="Model default"
                              className="ai-settings__input mono"
                              aria-label="Ollama max output tokens"
                              value={ollamaMaxTokens}
                              onChange={(e) => {
                                ollamaFormDirtyRef.current = true;
                                setOllamaMaxTokens(e.target.value);
                              }}
                            />
                          </div>
                        </div>

                        <div className="ai-settings__form-row">
                          <label className="ai-settings__checkbox-label">
                            <input
                              type="checkbox"
                              checked={ollamaStreamDefault}
                              onChange={(e) => {
                                ollamaFormDirtyRef.current = true;
                                setOllamaStreamDefault(e.target.checked);
                              }}
                            />
                            Stream Ollama responses by default
                          </label>
                          <button
                            type="submit"
                            className="settings-page__secondary-btn"
                            disabled={busyAction !== null}
                          >
                            {busyAction === 'ollama-config' ? 'Saving...' : 'Save Configuration'}
                          </button>
                        </div>
                      </form>
                    ) : (
                      meta && (
                        <>
                          <p className="ai-settings__note">{meta.keyHint}</p>
                          <form
                            className="ai-settings__form-row"
                            onSubmit={(e) => void handleSaveCloudKey(provider.provider_id, e)}
                          >
                            <input
                              type="password"
                              className="ai-settings__input mono"
                              aria-label={meta.keyLabel}
                              placeholder={
                                provider.has_api_key
                                  ? `Enter new key to replace stored ${meta.title} key`
                                  : meta.keyPlaceholder
                              }
                              value={apiKeyInputs[provider.provider_id] ?? ''}
                              onChange={(e) =>
                                setApiKeyInputs((prev) => ({
                                  ...prev,
                                  [provider.provider_id]: e.target.value,
                                }))
                              }
                              required
                            />
                            <button
                              type="submit"
                              className="settings-page__primary-btn"
                              disabled={busyAction !== null}
                            >
                              {busyAction === `save-key-${provider.provider_id}`
                                ? 'Encrypting...'
                                : provider.has_api_key
                                  ? 'Replace Key'
                                  : 'Save Key'}
                            </button>
                            {isExtendedCloud && provider.has_api_key && (
                              <button
                                type="button"
                                className="settings-page__danger-btn"
                                disabled={busyAction !== null}
                                onClick={() => setPendingRemoveKeyProvider(provider)}
                              >
                                Remove Key
                              </button>
                            )}
                          </form>
                        </>
                      )
                    )}

                    {/* Independent Gemini / Groq / OpenRouter runtime configuration */}
                    {extendedPid && (
                      <form
                        className="ai-settings__config-drawer"
                        onSubmit={(e) => void handleSaveCloudRuntimeConfig(extendedPid, e)}
                      >
                        {extendedPid === 'openrouter' && (
                          <div className="ai-settings__toggle-box">
                            <div>
                              <label className="ai-settings__checkbox-label">
                                <input
                                  type="checkbox"
                                  aria-label="OpenRouter free models only"
                                  checked={openrouterFreeOnly}
                                  disabled={busyAction !== null}
                                  onChange={(e) => {
                                    if (e.target.checked) {
                                      void handleSetOpenRouterFreeOnly(true, false);
                                    } else {
                                      setPendingDisableFreeOnlyOpenRouter(true);
                                    }
                                  }}
                                />
                                Free models only ($0 verified pricing required)
                              </label>
                              <p className="ai-settings__note">
                                {openrouterFreeOnly
                                  ? 'Blocks paid and missing-pricing models automatically.'
                                  : 'Paid OpenRouter models are unlocked by explicit user confirmation; auto-fallback remains disabled.'}
                              </p>
                            </div>
                          </div>
                        )}
                        <div className="ai-settings__field-grid">
                          <div className="ai-settings__field">
                            <label htmlFor={`${extendedPid}-connect-timeout`}>
                              Connection Timeout (s)
                            </label>
                            <input
                              id={`${extendedPid}-connect-timeout`}
                              type="number"
                              min={1}
                              max={60}
                              step="any"
                              className="ai-settings__input mono"
                              aria-label={`${extendedLabel} connection timeout seconds`}
                              value={cloudRuntimeForms[extendedPid].connectTimeout}
                              onChange={(e) => {
                                cloudFormDirtyRef.current[extendedPid] = true;
                                const nextVal = e.target.value;
                                setCloudRuntimeForms((prev) => ({
                                  ...prev,
                                  [extendedPid]: { ...prev[extendedPid], connectTimeout: nextVal },
                                }));
                              }}
                            />
                          </div>
                          <div className="ai-settings__field">
                            <label htmlFor={`${extendedPid}-inference-timeout`}>
                              Inference Timeout (s)
                            </label>
                            <input
                              id={`${extendedPid}-inference-timeout`}
                              type="number"
                              min={1}
                              max={600}
                              step="any"
                              className="ai-settings__input mono"
                              aria-label={`${extendedLabel} timeout seconds`}
                              value={cloudRuntimeForms[extendedPid].inferenceTimeout}
                              onChange={(e) => {
                                cloudFormDirtyRef.current[extendedPid] = true;
                                const nextVal = e.target.value;
                                setCloudRuntimeForms((prev) => ({
                                  ...prev,
                                  [extendedPid]: { ...prev[extendedPid], inferenceTimeout: nextVal },
                                }));
                              }}
                            />
                          </div>
                          <div className="ai-settings__field">
                            <label htmlFor={`${extendedPid}-temperature`}>
                              Default Temperature (0–2)
                            </label>
                            <input
                              id={`${extendedPid}-temperature`}
                              type="number"
                              min={0}
                              max={2}
                              step="any"
                              className="ai-settings__input mono"
                              aria-label={`${extendedLabel} default temperature`}
                              value={cloudRuntimeForms[extendedPid].temperature}
                              onChange={(e) => {
                                cloudFormDirtyRef.current[extendedPid] = true;
                                const nextVal = e.target.value;
                                setCloudRuntimeForms((prev) => ({
                                  ...prev,
                                  [extendedPid]: { ...prev[extendedPid], temperature: nextVal },
                                }));
                              }}
                            />
                          </div>
                          <div className="ai-settings__field">
                            <label htmlFor={`${extendedPid}-max-tokens`}>Max Output Tokens</label>
                            <input
                              id={`${extendedPid}-max-tokens`}
                              type="number"
                              min={1}
                              max={32768}
                              step={1}
                              placeholder="Model default"
                              className="ai-settings__input mono"
                              aria-label={`${extendedLabel} max output tokens`}
                              value={cloudRuntimeForms[extendedPid].maxTokens}
                              onChange={(e) => {
                                cloudFormDirtyRef.current[extendedPid] = true;
                                const nextVal = e.target.value;
                                setCloudRuntimeForms((prev) => ({
                                  ...prev,
                                  [extendedPid]: { ...prev[extendedPid], maxTokens: nextVal },
                                }));
                              }}
                            />
                          </div>
                        </div>
                        <div className="ai-settings__form-row">
                          <label className="ai-settings__checkbox-label">
                            <input
                              type="checkbox"
                              checked={cloudRuntimeForms[extendedPid].streamDefault}
                              onChange={(e) => {
                                cloudFormDirtyRef.current[extendedPid] = true;
                                const checked = e.target.checked;
                                setCloudRuntimeForms((prev) => ({
                                  ...prev,
                                  [extendedPid]: { ...prev[extendedPid], streamDefault: checked },
                                }));
                              }}
                            />
                            Stream {extendedLabel} responses by default
                          </label>
                          <button
                            type="submit"
                            className="settings-page__secondary-btn"
                            disabled={busyAction !== null}
                          >
                            {busyAction === `${extendedPid}-config`
                              ? 'Saving...'
                              : `Save ${extendedLabel} Configuration`}
                          </button>
                        </div>
                      </form>
                    )}

                    {/* Model refresh + selection */}
                    <div className="ai-settings__form-row">
                      <select
                        className="ai-settings__select mono"
                        aria-label={`${provider.provider_name} model`}
                        value={provider.selected_model ?? ''}
                        onChange={(e) => void handleSelectModel(provider.provider_id, e.target.value)}
                        disabled={busyAction !== null}
                      >
                        <option value="">
                          {discoveredModels.length > 0
                            ? `Select ${provider.provider_id} model...`
                            : meta
                              ? meta.defaultModelHint
                              : 'Refresh models or test connection to discover installed models'}
                        </option>
                        {provider.selected_model &&
                          !discoveredModels.some(
                            (m) => m.id === provider.selected_model && m.is_selectable !== false,
                          ) && (
                            <option value={provider.selected_model}>
                              {provider.selected_model} (configured)
                            </option>
                          )}
                        {discoveredModels
                          .filter((model) => model.is_selectable !== false)
                          .map((model) => (
                            <option key={model.id} value={model.id}>
                              {model.id}
                              {model.parameter_size ? ` (${model.parameter_size})` : ''}
                            </option>
                          ))}
                      </select>
                      <button
                        type="button"
                        className="settings-page__secondary-btn"
                        disabled={
                          busyAction !== null ||
                          !provider.is_enabled ||
                          (provider.requires_api_key && !provider.has_api_key)
                        }
                        onClick={() => void handleRefreshModels(provider.provider_id)}
                      >
                        {busyAction === `models-${provider.provider_id}`
                          ? 'Refreshing...'
                          : 'Refresh Models'}
                      </button>
                    </div>

                    {/* Per-provider timeout control (other cloud providers) */}
                    {provider.provider_id !== 'ollama' && !isExtendedCloud && (
                      <div className="ai-settings__form-row">
                        <label className="ai-settings__note mono" htmlFor={`timeout-${provider.provider_id}`}>
                          Timeout (s):
                        </label>
                        <input
                          id={`timeout-${provider.provider_id}`}
                          type="number"
                          min={1}
                          max={600}
                          step={1}
                          className="ai-settings__input ai-settings__input--compact mono"
                          aria-label={`${provider.provider_name} timeout seconds`}
                          value={timeoutInputs[provider.provider_id] ?? '60'}
                          onChange={(e) =>
                            setTimeoutInputs((prev) => ({
                              ...prev,
                              [provider.provider_id]: e.target.value,
                            }))
                          }
                        />
                        <button
                          type="button"
                          className="settings-page__secondary-btn"
                          disabled={busyAction !== null}
                          onClick={() => void handleSaveTimeout(provider.provider_id)}
                        >
                          {busyAction === `timeout-${provider.provider_id}`
                            ? 'Saving...'
                            : 'Save Timeout'}
                        </button>
                      </div>
                    )}
                    {/* Discovered model capabilities, pricing & selection (Gemini / Groq / OpenRouter) */}
                    {extendedPid && modelState && (
                      <div
                        className="ai-settings__installed-list"
                        aria-label={`Discovered ${extendedLabel} models`}
                      >
                        {extendedPid === 'openrouter' && discoveredModels.length > 0 && (
                          <div className="ai-settings__catalog-controls">
                            <input
                              type="search"
                              className="ai-settings__input mono"
                              aria-label="Search OpenRouter models"
                              placeholder="Search OpenRouter models by ID, name, or provider..."
                              value={openrouterSearchQuery}
                              onChange={(e) => setOpenrouterSearchQuery(e.target.value)}
                            />
                            <select
                              className="ai-settings__select mono"
                              aria-label="Filter OpenRouter models"
                              value={openrouterFilter}
                              onChange={(e) =>
                                setOpenrouterFilter(e.target.value as OpenRouterModelFilter)
                              }
                            >
                              <option value="all">
                                All discovered ({discoveredModels.length})
                              </option>
                              <option value="free_verified">Free ($0 verified only)</option>
                              <option value="paid">Paid models</option>
                              <option value="pricing_unavailable">Pricing unavailable</option>
                              <option value="unavailable">Unavailable upstream</option>
                            </select>
                          </div>
                        )}
                        {discoveredModels.length === 0 ? (
                          <p className="ai-settings__note">
                            No verified Free Tier {extendedLabel} chat models returned for this API
                            key.
                          </p>
                        ) : extendedPid === 'openrouter' ? (
                          (() => {
                            const needle = openrouterSearchQuery.trim().toLowerCase();
                            const visibleModels = discoveredModels.filter((model) => {
                              const pStatus = String(
                                model.pricing_status ??
                                  model.details?.pricing_status ??
                                  'pricing_unavailable',
                              );
                              const isAvail =
                                model.is_available !== false &&
                                model.details?.is_available !== false;
                              if (openrouterFilter === 'unavailable' && isAvail) {
                                return false;
                              }
                              if (openrouterFilter === 'free_verified' && (!isAvail || pStatus !== 'free_verified')) {
                                return false;
                              }
                              if (openrouterFilter === 'paid' && (!isAvail || pStatus !== 'paid')) {
                                return false;
                              }
                              if (
                                openrouterFilter === 'pricing_unavailable' &&
                                (!isAvail || pStatus !== 'pricing_unavailable')
                              ) {
                                return false;
                              }
                              if (!needle) {
                                return true;
                              }
                              const owner = String(model.details?.owned_by ?? '').toLowerCase();
                              return (
                                model.id.toLowerCase().includes(needle) ||
                                model.name.toLowerCase().includes(needle) ||
                                owner.includes(needle)
                              );
                            });
                            if (visibleModels.length === 0) {
                              return (
                                <p className="ai-settings__note">
                                  No OpenRouter models match the active search or pricing filter.
                                </p>
                              );
                            }
                            return visibleModels.map((model) => {
                              const isModelActive = provider.selected_model === model.id;
                              const isSelectable =
                                model.is_selectable !== false &&
                                model.details?.is_selectable !== false;
                              const isAvail =
                                model.is_available !== false &&
                                model.details?.is_available !== false;
                              const pStatus = String(
                                model.pricing_status ??
                                  model.details?.pricing_status ??
                                  'pricing_unavailable',
                              );
                              const pricingSummary = String(
                                model.details?.pricing_summary ?? 'Pricing unavailable',
                              );
                              const blockedReason =
                                typeof model.details?.blocked_reason === 'string'
                                  ? model.details.blocked_reason
                                  : null;
                              const inputLimit =
                                model.context_window ?? model.details?.input_token_limit;
                              const outputLimit = model.details?.output_token_limit;
                              const owner = model.details?.owned_by;
                              const inMods = Array.isArray(model.details?.input_modalities)
                                ? (model.details.input_modalities as string[]).join(', ')
                                : 'text';
                              const outMods = Array.isArray(model.details?.output_modalities)
                                ? (model.details.output_modalities as string[]).join(', ')
                                : 'text';
                              const toolCalling = model.details?.supports_tool_calling;

                              const tierBadge = !isAvail
                                ? 'UNAVAILABLE'
                                : pStatus === 'free_verified'
                                  ? 'FREE ($0 VERIFIED)'
                                  : pStatus === 'paid'
                                    ? 'PAID'
                                    : 'PRICING UNAVAILABLE';

                              return (
                                <div
                                  key={model.id}
                                  className={`ai-settings__installed-row ${
                                    isModelActive ? 'ai-settings__installed-row--active' : ''
                                  } ${!isSelectable ? 'ai-settings__installed-row--blocked' : ''}`}
                                >
                                  <div className="ai-settings__installed-info">
                                    <span className="mono">
                                      <strong>{model.name}</strong> ({model.id})
                                    </span>
                                    <span className="ai-settings__note mono">
                                      <strong>{tierBadge}</strong> · {pricingSummary}
                                      {typeof owner === 'string' && owner ? ` · ${owner}` : ''}
                                      {typeof inputLimit === 'number'
                                        ? ` · ${inputLimit.toLocaleString()} ctx`
                                        : ''}
                                      {typeof outputLimit === 'number'
                                        ? ` / ${outputLimit.toLocaleString()} out`
                                        : ''}
                                      {` · ${inMods} -> ${outMods}`}
                                      {typeof toolCalling === 'boolean'
                                        ? toolCalling
                                          ? ' · Tool Calling'
                                          : ' · No Tool Calling'
                                        : ''}
                                      {model.supports_streaming ? ' · Streaming' : ''}
                                      {model.supports_structured_output ? ' · JSON Schema' : ''}
                                    </span>
                                    {blockedReason && (
                                      <span className="ai-settings__note mono">{blockedReason}</span>
                                    )}
                                  </div>
                                  <div className="ai-settings__installed-actions">
                                    <button
                                      type="button"
                                      className="settings-page__secondary-btn"
                                      aria-label={`Use OpenRouter model ${model.id}`}
                                      disabled={isModelActive || !isSelectable || busyAction !== null}
                                      onClick={() => void handleSelectModel('openrouter', model.id)}
                                    >
                                      {isModelActive
                                        ? 'Active Model'
                                        : !isAvail
                                          ? 'Unavailable'
                                          : pStatus === 'pricing_unavailable'
                                            ? 'Unverified Pricing'
                                            : pStatus === 'paid' && openrouterFreeOnly
                                              ? 'Paid (Blocked)'
                                              : 'Use Model'}
                                    </button>
                                  </div>
                                </div>
                              );
                            });
                          })()
                        ) : (
                          discoveredModels.map((model) => {
                            const isModelActive = provider.selected_model === model.id;
                            const inputLimit = model.context_window ?? model.details?.input_token_limit;
                            const outputLimit = model.details?.output_token_limit;
                            const owner = model.details?.owned_by;
                            return (
                              <div
                                key={model.id}
                                className={`ai-settings__installed-row ${
                                  isModelActive ? 'ai-settings__installed-row--active' : ''
                                }`}
                              >
                                <div className="ai-settings__installed-info">
                                  <span className="mono">
                                    <strong>{model.name}</strong> ({model.id})
                                  </span>
                                  <span className="ai-settings__note mono">
                                    Free Tier ·
                                    {typeof owner === 'string' && owner ? ` ${owner} ·` : ''}
                                    {typeof inputLimit === 'number'
                                      ? ` ${inputLimit.toLocaleString()} in`
                                      : ''}
                                    {typeof outputLimit === 'number'
                                      ? ` / ${outputLimit.toLocaleString()} out`
                                      : ''}
                                    {model.supports_streaming ? ' · Streaming' : ''}
                                    {model.supports_structured_output ? ' · JSON Schema' : ''}
                                  </span>
                                </div>
                                <div className="ai-settings__installed-actions">
                                  <button
                                    type="button"
                                    className="settings-page__secondary-btn"
                                    disabled={isModelActive || busyAction !== null}
                                    onClick={() => void handleSelectModel(extendedPid, model.id)}
                                  >
                                    {isModelActive ? 'Active Model' : 'Use Model'}
                                  </button>
                                </div>
                              </div>
                            );
                          })
                        )}
                      </div>
                    )}
                  </div>
                )}
              </article>
            );
          })
          )}
        </div>
      </section>

      {/* Local Ollama Hardware & Model Download Panel */}
      {ollamaProvider && (
        <section className="settings-page__panel">
          <div className="settings-page__header">
            <h2>Ollama Local Model Manager</h2>
            <button
              type="button"
              className="settings-page__secondary-btn"
              disabled={busyAction !== null || !ollamaProvider.is_enabled}
              onClick={() => void handleRefreshModels('ollama')}
            >
              {busyAction === 'models-ollama' ? 'Refreshing...' : 'Refresh Installed Models'}
            </button>
          </div>

          <div className="ai-settings__hardware">
            {/* Installed models list */}
            {modelsByProvider.ollama ? (
              modelsByProvider.ollama.models.length === 0 ? (
                <p className="ai-settings__note">
                  No local Ollama models are installed yet. Pull a model below or run{' '}
                  <code className="mono">ollama pull llama3.2:1b</code>.
                </p>
              ) : (
                <div className="ai-settings__installed-list" aria-label="Installed Ollama models">
                  {modelsByProvider.ollama.models.map((model) => {
                    const isModelActive = ollamaProvider.selected_model === model.id;
                    return (
                      <div
                        key={model.id}
                        className={`ai-settings__installed-row ${
                          isModelActive ? 'ai-settings__installed-row--active' : ''
                        }`}
                      >
                        <div className="ai-settings__installed-info">
                          <span className="mono">
                            <strong>{model.name}</strong> ({model.id})
                          </span>
                          <span className="ai-settings__note mono">
                            {formatBytes(model.size_bytes)}
                            {model.parameter_size ? ` · ${model.parameter_size}` : ''}
                            {model.quantization ? ` · ${model.quantization}` : ''}
                          </span>
                        </div>
                        <div className="ai-settings__installed-actions">
                          <button
                            type="button"
                            className="settings-page__secondary-btn"
                            disabled={isModelActive || busyAction !== null}
                            onClick={() => void handleSelectModel('ollama', model.id)}
                          >
                            {isModelActive ? 'Active Model' : 'Use Model'}
                          </button>
                          <button
                            type="button"
                            className="settings-page__danger-btn"
                            disabled={busyAction !== null || isPulling}
                            onClick={() => setPendingDeleteModel(model.id)}
                          >
                            Delete
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )
            ) : (
              <p className="ai-settings__note">
                Click <strong>Connect</strong>, <strong>Test Connection</strong>, or{' '}
                <strong>Refresh Installed Models</strong> to inspect local Ollama models.
              </p>
            )}

            <div className="ai-settings__form-row">
              <input
                type="text"
                className="ai-settings__input mono"
                aria-label="Ollama model tag to download"
                placeholder="Model tag (e.g. llama3.2:1b or qwen2.5:3b)"
                value={pullModelInput}
                onChange={(e) => setPullModelInput(e.target.value)}
              />
              <button
                type="button"
                className="settings-page__secondary-btn"
                disabled={!pullModelInput.trim() || busyAction !== null || isPulling}
                onClick={() => setPendingPullModel(pullModelInput.trim())}
              >
                Download Model...
              </button>
            </div>

            {activePullJob && (
              <div className="ai-settings__progress-card" role="status" aria-label="Model download progress">
                <div className="ai-settings__progress-header">
                  <span className="mono">
                    <strong>{activePullJob.model}</strong> · {activePullJob.status.toUpperCase()} (
                    {activePullJob.percent.toFixed(1)}%)
                  </span>
                  {isPulling && (
                    <button
                      type="button"
                      className="settings-page__danger-btn"
                      disabled={busyAction === 'pull-cancel'}
                      onClick={() => void handleCancelPullJob()}
                    >
                      Cancel Download
                    </button>
                  )}
                </div>
                <div className="ai-settings__progress-track">
                  <div
                    className="ai-settings__progress-fill"
                    style={{ width: `${Math.min(100, Math.max(0, activePullJob.percent))}%` }}
                  />
                </div>
                <span className="ai-settings__note mono">
                  {activePullJob.progress_message}
                  {activePullJob.total_bytes
                    ? ` · ${formatBytes(activePullJob.completed_bytes)} / ${formatBytes(
                        activePullJob.total_bytes,
                      )}`
                    : ''}
                </span>
                {activePullJob.error && (
                  <p className="ai-settings__error-line mono">{activePullJob.error}</p>
                )}
              </div>
            )}

            {modelsByProvider.ollama?.hardware && (
              <>
                <p className="ai-settings__note mono">
                  Host Hardware: {modelsByProvider.ollama.hardware.total_ram_gb} GB RAM (
                  {modelsByProvider.ollama.hardware.available_ram_gb} GB free) ·{' '}
                  {modelsByProvider.ollama.hardware.cpu_cores_logical} logical CPUs ·{' '}
                  {modelsByProvider.ollama.hardware.disk_free_gb} GB disk free
                </p>
                <div className="ai-settings__rec-grid">
                  {modelsByProvider.ollama.recommendations.map((rec) => (
                    <div key={rec.model} className="ai-settings__rec-card">
                      <div className="ai-settings__rec-header">
                        <span className="mono">{rec.model}</span>
                        <span className="ai-settings__tag mono">
                          {rec.recommended_for_host ? 'RECOMMENDED' : `${rec.min_ram_gb}GB+ RAM`}
                        </span>
                      </div>
                      <p className="ai-settings__note">{rec.rationale}</p>
                      <p className="ai-settings__note mono">
                        ~{rec.approximate_download_gb} GB · {rec.install_command}
                      </p>
                      <button
                        type="button"
                        className="settings-page__secondary-btn"
                        disabled={busyAction !== null || isPulling}
                        onClick={() => setPendingPullModel(rec.model)}
                      >
                        Download {rec.model}
                      </button>
                    </div>
                  ))}
                </div>
              </>
            )}
          </div>
        </section>
      )}

      {/* Provider Inference Verification Box */}
      <section className="settings-page__panel">
        <div className="settings-page__header">
          <h2>Provider Connection Inference Test</h2>
          <span className="settings-page__hint mono">
            Uses unified AIProviderManager ({config?.selected_provider_id ?? 'ollama'} /{' '}
            {config?.selected_model_id ?? 'provider default'})
            {activeProvider &&
            (activeProvider.connection_status === 'disconnected' ||
              activeProvider.connection_status === 'unconfigured')
              ? ` · ${formatStatusLabel(activeProvider.connection_status)}`
              : ''}
          </span>
        </div>

        <form onSubmit={(e) => void handleRunTestPrompt(e)} className="ai-settings__overview">
          <textarea
            className="ai-settings__textarea"
            aria-label="Test prompt"
            value={testPrompt}
            onChange={(e) => setTestPrompt(e.target.value)}
          />
          <div className="ai-settings__form-row">
            <label className="ai-settings__checkbox-label">
              <input
                type="checkbox"
                checked={testStreamMode}
                onChange={(e) => {
                  testStreamTouchedRef.current = true;
                  setTestStreamMode(e.target.checked);
                }}
                disabled={testJsonMode || busyAction === 'generate-test'}
              />
              Stream chunks
            </label>
            <label className="ai-settings__checkbox-label">
              <input
                type="checkbox"
                checked={testJsonMode}
                disabled={busyAction === 'generate-test'}
                onChange={(e) => setTestJsonMode(e.target.checked)}
              />
              Structured JSON output
            </label>
            <button
              type="submit"
              className="settings-page__primary-btn"
              disabled={busyAction !== null || !testPrompt.trim()}
            >
              {busyAction === 'generate-test' ? 'Generating...' : 'Run Provider Test'}
            </button>
            {busyAction === 'generate-test' && (
              <button
                type="button"
                className="settings-page__danger-btn"
                onClick={handleCancelTestPrompt}
              >
                Cancel Request
              </button>
            )}
          </div>
        </form>

        {(testOutput || testMeta || testError) && (
          <div className="ai-settings__overview">
            {testError && (
              <p className="ai-settings__error-line mono" role="alert">
                {testError}
              </p>
            )}
            {testMeta && <span className="ai-settings__note mono">{testMeta}</span>}
            {testOutput && <pre className="ai-settings__output mono">{testOutput}</pre>}
          </div>
        )}
      </section>

      <ConfirmDialog
        open={pendingPullModel !== null}
        title={`Download Ollama model '${pendingPullModel ?? ''}'?`}
        description="Large model downloads consume local disk space and bandwidth. Local inference remains free of API charges."
        confirmLabel="Confirm Download"
        isSubmitting={busyAction === 'pull-start'}
        onConfirm={() => void handleConfirmPullModel()}
        onCancel={() => {
          if (busyAction !== 'pull-start') {
            setPendingPullModel(null);
          }
        }}
      />

      <ConfirmDialog
        open={pendingDeleteModel !== null}
        title={`Delete local Ollama model '${pendingDeleteModel ?? ''}'?`}
        description="This permanently removes the downloaded model files from local disk. Existing settings will clear if this model is currently selected."
        confirmLabel="Delete Model"
        variant="danger"
        isSubmitting={busyAction !== null && busyAction.startsWith('delete-model-')}
        onConfirm={() => void handleConfirmDeleteModel()}
        onCancel={() => setPendingDeleteModel(null)}
      />

      <ConfirmDialog
        open={pendingRemoveKeyProvider !== null}
        title={`Remove stored ${pendingRemoveKeyProvider?.provider_name ?? ''} API key?`}
        description="This permanently deletes the encrypted API key from the Windows DPAPI vault and resets the provider to UNCONFIGURED."
        confirmLabel="Remove API Key"
        variant="danger"
        isSubmitting={busyAction !== null && busyAction.startsWith('remove-key-')}
        onConfirm={() => void handleConfirmRemoveCloudKey()}
        onCancel={() => setPendingRemoveKeyProvider(null)}
      />

      <ConfirmDialog
        open={pendingDisconnectProvider !== null}
        title={`Disconnect ${pendingDisconnectProvider?.provider_name ?? 'provider'}?`}
        description={
          pendingDisconnectProvider?.requires_api_key
            ? 'This disconnects the provider and permanently deletes its encrypted API key from the Windows DPAPI vault.'
            : 'This marks the local Ollama provider as disconnected until you run Test Connection again.'
        }
        confirmLabel="Disconnect"
        variant={pendingDisconnectProvider?.requires_api_key ? 'danger' : 'default'}
        onConfirm={() => void handleConfirmDisconnect()}
        onCancel={() => setPendingDisconnectProvider(null)}
      />

      <ConfirmDialog
        open={confirmEnableFallback}
        title={`Approve free-tier cloud fallback to '${fallbackProviderDraft}'?`}
        description="Only when local Ollama fails with connectivity or timeout errors will requests route to your approved free cloud provider. Paid models and automatic upgrades remain blocked."
        confirmLabel="Approve Fallback"
        onConfirm={() => void handleEnableApprovedFallback()}
        onCancel={() => setConfirmEnableFallback(false)}
      />

      <ConfirmDialog
        open={pendingDisableFreeOnlyOpenRouter}
        title="Disable OpenRouter Free Models Only restriction?"
        description="Paid OpenRouter models charge per token from your OpenRouter balance and will become selectable manually. Automatic fallback to paid models and missing-pricing models remain disabled."
        confirmLabel="Allow Paid Models"
        variant="danger"
        isSubmitting={busyAction === 'openrouter-free-mode'}
        onConfirm={() => void handleSetOpenRouterFreeOnly(false, true)}
        onCancel={() => setPendingDisableFreeOnlyOpenRouter(false)}
      />
    </div>
  );
}
