import { useCallback, useEffect, useState, type FormEvent } from 'react';

import { ConfirmDialog } from '@/components/ConfirmDialog/ConfirmDialog';
import { useToast } from '@/hooks/useToast';
import { apiClient } from '@/services/api/api-client';
import { ApiError } from '@/services/api/api-errors';
import { websocketClient } from '@/services/websocket/websocket-client';
import type {
  AIConfiguration,
  AIModelInfo,
  AIModelsListResponse,
  AIProviderConnectionStatus,
  AIProviderStatus,
} from '@/types/api';

import './AIProviderSettings.css';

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

export function AIProviderSettings() {
  const { showToast } = useToast();

  const [providers, setProviders] = useState<AIProviderStatus[]>([]);
  const [config, setConfig] = useState<AIConfiguration | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  const [ollamaUrl, setOllamaUrl] = useState('http://localhost:11434');
  const [ollamaModels, setOllamaModels] = useState<AIModelsListResponse | null>(null);
  const [pullModelInput, setPullModelInput] = useState('');
  const [pendingPullModel, setPendingPullModel] = useState<string | null>(null);
  const [isPulling, setIsPulling] = useState(false);

  const [geminiApiKeyInput, setGeminiApiKeyInput] = useState('');
  const [geminiModels, setGeminiModels] = useState<AIModelInfo[]>([]);
  const [confirmClearGeminiKey, setConfirmClearGeminiKey] = useState(false);

  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [testPrompt, setTestPrompt] = useState('Reply with a brief greeting confirming readiness.');
  const [testJsonMode, setTestJsonMode] = useState(false);
  const [testStreamMode, setTestStreamMode] = useState(true);
  const [testOutput, setTestOutput] = useState('');
  const [testMeta, setTestMeta] = useState<string | null>(null);
  const [lastQuotaAlert, setLastQuotaAlert] = useState<string | null>(null);

  const loadAIState = useCallback(async () => {
    try {
      const [providersRes, configRes] = await Promise.all([
        apiClient.listAIProviders(),
        apiClient.getAIConfiguration(),
      ]);
      setProviders(providersRes);
      setConfig(configRes);

      const ollama = providersRes.find((p) => p.provider_id === 'ollama');
      const configuredUrl = ollama?.configuration?.base_url;
      if (typeof configuredUrl === 'string' && configuredUrl.trim()) {
        setOllamaUrl(configuredUrl);
      }
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed to load AI settings.';
      showToast({ title: 'AI Settings Load Failed', message, variant: 'critical' });
    } finally {
      setIsLoading(false);
    }
  }, [showToast]);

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
    });
    return () => unsubscribe();
  }, [loadAIState]);

  const ollamaProvider = providers.find((p) => p.provider_id === 'ollama') ?? null;
  const geminiProvider = providers.find((p) => p.provider_id === 'gemini') ?? null;
  const activeProvider =
    providers.find((p) => p.provider_id === config?.selected_provider_id) ??
    config?.active_provider ??
    null;

  const handleSelectProvider = async (providerId: string) => {
    setBusyAction(`select-${providerId}`);
    try {
      await apiClient.updateAIConfiguration({ selected_provider_id: providerId });
      setLastQuotaAlert(null);
      showToast({
        title: 'Active Provider Updated',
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

  const handleSaveOllamaUrl = async (event: FormEvent) => {
    event.preventDefault();
    if (!ollamaUrl.trim()) {
      return;
    }
    setBusyAction('ollama-url');
    try {
      await apiClient.patchAIProvider('ollama', { base_url: ollamaUrl.trim() });
      showToast({
        title: 'Ollama URL Saved',
        message: 'Run Test Connection to verify the local Ollama server.',
        variant: 'default',
      });
      await loadAIState();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Invalid Ollama URL.';
      showToast({ title: 'Save Failed', message, variant: 'critical' });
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

  const handleRefreshModels = async (providerId: string, silent = false) => {
    setBusyAction(`models-${providerId}`);
    try {
      const res = await apiClient.listAIModels(providerId);
      if (providerId === 'ollama') {
        setOllamaModels(res);
      } else if (providerId === 'gemini') {
        setGeminiModels(res.models);
      }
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
  };

  const handleSelectModel = async (providerId: string, modelId: string) => {
    setBusyAction(`model-select-${providerId}`);
    try {
      await apiClient.patchAIProvider(providerId, {
        selected_model: modelId || null,
      });
      showToast({
        title: 'Model Selected',
        message: modelId ? `Selected '${modelId}' for ${providerId}.` : `Cleared model selection.`,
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
    setIsPulling(true);
    try {
      const res = await apiClient.pullOllamaModel(pendingPullModel, true);
      showToast({
        title: 'Ollama Model Ready',
        message: res.message,
        variant: 'default',
      });
      setPullModelInput('');
      setPendingPullModel(null);
      await handleRefreshModels('ollama', true);
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Model download failed.';
      showToast({ title: 'Model Download Failed', message, variant: 'critical' });
    } finally {
      setIsPulling(false);
    }
  };

  const handleSaveGeminiKey = async (event: FormEvent) => {
    event.preventDefault();
    const trimmed = geminiApiKeyInput.trim();
    if (!trimmed) {
      return;
    }
    setBusyAction('gemini-save-key');
    try {
      await apiClient.patchAIProvider('gemini', { api_key: trimmed });
      setGeminiApiKeyInput('');
      showToast({
        title: 'Gemini Key Encrypted',
        message: 'Stored encrypted via Windows DPAPI. Run Test Connection to verify free-tier access.',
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

  const handleClearGeminiKey = async () => {
    setBusyAction('gemini-clear-key');
    try {
      await apiClient.patchAIProvider('gemini', { clear_api_key: true });
      setGeminiModels([]);
      setConfirmClearGeminiKey(false);
      showToast({
        title: 'Gemini Key Removed',
        message: 'Deleted encrypted Gemini API key from the local vault.',
        variant: 'default',
      });
      await loadAIState();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed to remove key.';
      showToast({ title: 'Remove Key Failed', message, variant: 'critical' });
    } finally {
      setBusyAction(null);
    }
  };

  const handleRunTestPrompt = async (event: FormEvent) => {
    event.preventDefault();
    if (!testPrompt.trim()) {
      return;
    }
    setBusyAction('generate-test');
    setTestOutput('');
    setTestMeta(null);
    setLastQuotaAlert(null);

    try {
      if (testStreamMode && !testJsonMode) {
        let collected = '';
        let modelName = '';
        let providerName = '';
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
              setTestOutput(collected);
            }
          },
        );
        setTestMeta(`Stream completed (${providerName || activeProvider?.provider_id} / ${modelName})`);
      } else {
        const res = await apiClient.generateAITest({
          prompt: testPrompt.trim(),
          response_format: testJsonMode ? 'json' : 'text',
        });
        setTestOutput(
          res.structured_output ? JSON.stringify(res.structured_output, null, 2) : res.content,
        );
        setTestMeta(
          `Completed in ${res.latency_ms}ms (${res.provider_id} / ${res.model}` +
            `${res.usage.total_tokens ? `, ${res.usage.total_tokens} tokens` : ''})`,
        );
      }
    } catch (error) {
      const apiErr = error instanceof ApiError ? error : null;
      const message = apiErr ? apiErr.message : 'AI generation failed.';
      if (apiErr?.code === 'FREE_QUOTA_EXHAUSTED') {
        setLastQuotaAlert(message);
      }
      showToast({ title: 'AI Generation Failed', message, variant: 'critical' });
      await loadAIState();
    } finally {
      setBusyAction(null);
    }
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
            Only zero-cost local inference and verified free-tier cloud access are permitted. Paid
            models and automatic paid fallbacks are blocked in the backend.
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
            <span className="ai-settings__meta-label">Selected Provider</span>
            <span className="ai-settings__meta-value mono">
              {activeProvider ? `${activeProvider.provider_name} (${activeProvider.provider_id})` : 'ollama'}
            </span>
          </div>
          <div className="ai-settings__meta-item">
            <span className="ai-settings__meta-label">Selected Model</span>
            <span className="ai-settings__meta-value mono">
              {config?.selected_model_id ?? 'None selected'}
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
            <span className="ai-settings__meta-label">Pricing Category</span>
            <span className="ai-settings__meta-value mono">
              {(activeProvider?.pricing_category ?? 'free_local').toUpperCase()}
            </span>
          </div>
          <div className="ai-settings__meta-item">
            <span className="ai-settings__meta-label">Deployment Type</span>
            <span className="ai-settings__meta-value mono">
              {(activeProvider?.provider_type ?? 'local').toUpperCase()}
            </span>
          </div>
          <div className="ai-settings__meta-item">
            <span className="ai-settings__meta-label">Last Connection Test</span>
            <span className="ai-settings__meta-value mono">
              {activeProvider?.last_tested_at
                ? new Date(activeProvider.last_tested_at).toLocaleString()
                : 'Not tested yet'}
            </span>
          </div>
        </div>

        {activeProvider?.free_tier_notes && (
          <p className="ai-settings__note">
            <strong>Free-tier note:</strong> {activeProvider.free_tier_notes}
          </p>
        )}
      </section>

      {/* Provider Selection */}
      <section className="settings-page__panel">
        <div className="settings-page__header">
          <h2>Provider Selection</h2>
          <span className="settings-page__hint">Ollama (primary local) · Gemini (optional free tier)</span>
        </div>

        <div className="ai-settings__provider-cards">
          {ollamaProvider && (
            <article
              className={`ai-settings__card ${
                config?.selected_provider_id === 'ollama' ? 'ai-settings__card--selected' : ''
              }`}
            >
              <div className="ai-settings__card-header">
                <div>
                  <h3 className="ai-settings__card-title">Ollama</h3>
                  <span className="ai-settings__card-sub">Primary Recommended Provider</span>
                </div>
                <span
                  className={`ai-settings__status-pill ${getStatusPillModifier(
                    ollamaProvider.connection_status,
                  )}`}
                >
                  {formatStatusLabel(ollamaProvider.connection_status)}
                </span>
              </div>
              <div className="ai-settings__badges">
                <span className="ai-settings__tag mono">LOCAL AI</span>
                <span className="ai-settings__tag mono">FREE_LOCAL</span>
              </div>
              <ul className="ai-settings__bullet-list">
                <li>Local AI</li>
                <li>No API credits required</li>
                <li>No subscription required</li>
                <li>Local hardware required</li>
              </ul>
              <div className="ai-settings__card-actions">
                <button
                  type="button"
                  className="settings-page__primary-btn"
                  disabled={
                    config?.selected_provider_id === 'ollama' ||
                    !ollamaProvider.is_enabled ||
                    busyAction !== null
                  }
                  onClick={() => void handleSelectProvider('ollama')}
                >
                  {config?.selected_provider_id === 'ollama' ? 'Active Provider' : 'Select Ollama'}
                </button>
                <button
                  type="button"
                  className="settings-page__secondary-btn"
                  disabled={busyAction !== null}
                  onClick={() => void handleToggleProvider(ollamaProvider)}
                >
                  {ollamaProvider.is_enabled ? 'Disable' : 'Enable'}
                </button>
              </div>
            </article>
          )}

          {geminiProvider && (
            <article
              className={`ai-settings__card ${
                config?.selected_provider_id === 'gemini' ? 'ai-settings__card--selected' : ''
              }`}
            >
              <div className="ai-settings__card-header">
                <div>
                  <h3 className="ai-settings__card-title">Google Gemini</h3>
                  <span className="ai-settings__card-sub">Optional Free-Tier Cloud Provider</span>
                </div>
                <span
                  className={`ai-settings__status-pill ${getStatusPillModifier(
                    geminiProvider.connection_status,
                  )}`}
                >
                  {formatStatusLabel(geminiProvider.connection_status)}
                </span>
              </div>
              <div className="ai-settings__badges">
                <span className="ai-settings__tag mono">CLOUD AI</span>
                <span className="ai-settings__tag mono">FREE_CLOUD_LIMITED</span>
              </div>
              <ul className="ai-settings__bullet-list">
                <li>Cloud AI</li>
                <li>Free-tier access subject to current eligibility and quotas</li>
                <li>API key required</li>
                <li>Internet connection required</li>
              </ul>
              <div className="ai-settings__card-actions">
                <button
                  type="button"
                  className="settings-page__primary-btn"
                  disabled={
                    config?.selected_provider_id === 'gemini' ||
                    !geminiProvider.is_enabled ||
                    busyAction !== null
                  }
                  onClick={() => void handleSelectProvider('gemini')}
                >
                  {config?.selected_provider_id === 'gemini' ? 'Active Provider' : 'Select Gemini'}
                </button>
                <button
                  type="button"
                  className="settings-page__secondary-btn"
                  disabled={busyAction !== null}
                  onClick={() => void handleToggleProvider(geminiProvider)}
                >
                  {geminiProvider.is_enabled ? 'Disable' : 'Enable'}
                </button>
              </div>
            </article>
          )}
        </div>
      </section>

      {/* Ollama Configuration */}
      <section className="settings-page__panel">
        <div className="settings-page__header">
          <h2>Ollama Configuration (Local AI)</h2>
          <span className="settings-page__hint">Default URL: http://localhost:11434</span>
        </div>

        <form className="ai-settings__form-row" onSubmit={(e) => void handleSaveOllamaUrl(e)}>
          <input
            type="url"
            className="ai-settings__input mono"
            aria-label="Ollama server URL"
            placeholder="http://localhost:11434"
            value={ollamaUrl}
            onChange={(e) => setOllamaUrl(e.target.value)}
            required
          />
          <button
            type="submit"
            className="settings-page__secondary-btn"
            disabled={busyAction !== null}
          >
            {busyAction === 'ollama-url' ? 'Saving...' : 'Save URL'}
          </button>
          <button
            type="button"
            className="settings-page__primary-btn"
            disabled={busyAction !== null || !ollamaProvider?.is_enabled}
            onClick={() => void handleTestConnection('ollama')}
          >
            {busyAction === 'test-ollama' ? 'Testing...' : 'Test Connection'}
          </button>
          <button
            type="button"
            className="settings-page__secondary-btn"
            disabled={busyAction !== null || !ollamaProvider?.is_enabled}
            onClick={() => void handleRefreshModels('ollama')}
          >
            {busyAction === 'models-ollama' ? 'Refreshing...' : 'Refresh Models'}
          </button>
        </form>

        {ollamaProvider?.connection_message && (
          <p className="ai-settings__note mono">{ollamaProvider.connection_message}</p>
        )}

        <div className="ai-settings__form-row">
          <select
            className="ai-settings__select mono"
            aria-label="Installed Ollama models"
            value={ollamaProvider?.selected_model ?? ''}
            onChange={(e) => void handleSelectModel('ollama', e.target.value)}
            disabled={busyAction !== null}
          >
            <option value="">
              {ollamaModels
                ? ollamaModels.models.length > 0
                  ? 'Select an installed local model...'
                  : 'No local models discovered yet'
                : 'Refresh models or test connection to discover installed models'}
            </option>
            {ollamaProvider?.selected_model &&
              !ollamaModels?.models.some((m) => m.id === ollamaProvider.selected_model) && (
                <option value={ollamaProvider.selected_model}>
                  {ollamaProvider.selected_model} (configured)
                </option>
              )}
            {ollamaModels?.models.map((model) => (
              <option key={model.id} value={model.id}>
                {model.id}
                {model.parameter_size ? ` (${model.parameter_size})` : ''}
              </option>
            ))}
          </select>
        </div>

        <div className="ai-settings__hardware">
          <div className="ai-settings__form-row">
            <strong>Install Local Model (Explicit Consent Required)</strong>
            <span className="settings-page__hint">
              Or run manually in terminal: <code className="mono">ollama pull llama3.2:3b</code>
            </span>
          </div>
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

          {ollamaModels?.hardware && (
            <>
              <p className="ai-settings__note mono">
                Host Hardware: {ollamaModels.hardware.total_ram_gb} GB RAM (
                {ollamaModels.hardware.available_ram_gb} GB free) ·{' '}
                {ollamaModels.hardware.cpu_cores_logical} logical CPUs ·{' '}
                {ollamaModels.hardware.disk_free_gb} GB disk free
              </p>
              <div className="ai-settings__rec-grid">
                {ollamaModels.recommendations.map((rec) => (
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

      {/* Google Gemini Configuration */}
      <section className="settings-page__panel">
        <div className="settings-page__header">
          <h2>Google Gemini Configuration (Optional Free Tier)</h2>
          <span
            className={`ai-settings__status-pill ${
              geminiProvider?.has_api_key ? 'ai-settings__status-pill--connected' : ''
            }`}
          >
            {geminiProvider?.has_api_key ? 'API KEY STORED (DPAPI)' : 'NOT CONFIGURED'}
          </span>
        </div>

        <p className="ai-settings__note">
          Gemini API keys are encrypted via Windows DPAPI and never stored in SQLite, browser
          storage, or API responses. Only verified Free Tier Flash/Flash-Lite models are permitted.
          Free-tier quotas (RPM/TPM/RPD) apply and upstream data terms differ from local Ollama.
        </p>

        <form className="ai-settings__form-row" onSubmit={(e) => void handleSaveGeminiKey(e)}>
          <input
            type="password"
            className="ai-settings__input mono"
            aria-label="Gemini API Key"
            placeholder={
              geminiProvider?.has_api_key
                ? 'Enter new Gemini API key to replace existing encrypted key'
                : 'Paste Google AI Studio Free Tier API key'
            }
            value={geminiApiKeyInput}
            onChange={(e) => setGeminiApiKeyInput(e.target.value)}
            required
          />
          <button
            type="submit"
            className="settings-page__primary-btn"
            disabled={busyAction !== null}
          >
            {busyAction === 'gemini-save-key'
              ? 'Encrypting...'
              : geminiProvider?.has_api_key
                ? 'Replace Key'
                : 'Save Key'}
          </button>
          {geminiProvider?.has_api_key && (
            <button
              type="button"
              className="settings-page__danger-btn"
              disabled={busyAction !== null}
              onClick={() => setConfirmClearGeminiKey(true)}
            >
              Remove Key
            </button>
          )}
        </form>

        <div className="ai-settings__form-row">
          <button
            type="button"
            className="settings-page__primary-btn"
            disabled={
              busyAction !== null || !geminiProvider?.is_enabled || !geminiProvider?.has_api_key
            }
            onClick={() => void handleTestConnection('gemini')}
          >
            {busyAction === 'test-gemini' ? 'Testing...' : 'Test Connection'}
          </button>
          <button
            type="button"
            className="settings-page__secondary-btn"
            disabled={
              busyAction !== null || !geminiProvider?.is_enabled || !geminiProvider?.has_api_key
            }
            onClick={() => void handleRefreshModels('gemini')}
          >
            {busyAction === 'models-gemini' ? 'Refreshing...' : 'Refresh Free Models'}
          </button>
          <select
            className="ai-settings__select mono"
            aria-label="Verified Gemini Free Tier models"
            value={geminiProvider?.selected_model ?? ''}
            onChange={(e) => void handleSelectModel('gemini', e.target.value)}
            disabled={busyAction !== null}
          >
            <option value="">
              {geminiModels.length > 0
                ? 'Select verified Free Tier Gemini model...'
                : 'Test connection to load available Free Tier models'}
            </option>
            {geminiProvider?.selected_model &&
              !geminiModels.some((m) => m.id === geminiProvider.selected_model) && (
                <option value={geminiProvider.selected_model}>
                  {geminiProvider.selected_model} (configured)
                </option>
              )}
            {geminiModels.map((model) => (
              <option key={model.id} value={model.id}>
                {model.id}
              </option>
            ))}
          </select>
        </div>

        {geminiProvider?.connection_message && (
          <p className="ai-settings__note mono">{geminiProvider.connection_message}</p>
        )}
      </section>

      {/* Provider Inference Verification Box */}
      <section className="settings-page__panel">
        <div className="settings-page__header">
          <h2>Provider Connection Inference Test</h2>
          <span className="settings-page__hint">
            Uses unified AIProviderManager ({config?.selected_provider_id ?? 'ollama'})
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
                onChange={(e) => setTestStreamMode(e.target.checked)}
                disabled={testJsonMode}
              />
              Stream chunks
            </label>
            <label className="ai-settings__checkbox-label">
              <input
                type="checkbox"
                checked={testJsonMode}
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
          </div>
        </form>

        {(testOutput || testMeta) && (
          <div className="ai-settings__overview">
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
        isSubmitting={isPulling}
        onConfirm={() => void handleConfirmPullModel()}
        onCancel={() => {
          if (!isPulling) {
            setPendingPullModel(null);
          }
        }}
      />

      <ConfirmDialog
        open={confirmClearGeminiKey}
        title="Remove encrypted Gemini API key?"
        description="This deletes the encrypted API key from the Windows DPAPI vault. Local Ollama remains available."
        confirmLabel="Remove Key"
        variant="danger"
        onConfirm={() => void handleClearGeminiKey()}
        onCancel={() => setConfirmClearGeminiKey(false)}
      />
    </div>
  );
}
