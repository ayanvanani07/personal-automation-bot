import { useCallback, useEffect, useState } from 'react';

import { EmptyState } from '@/components/UI/EmptyState';
import { ErrorState } from '@/components/UI/ErrorState';
import { NAVIGATION_ITEMS } from '@/constants/app';
import { AIProviderSettings } from '@/features/ai/AIProviderSettings';
import type { BackendDiagnostics } from '@/hooks/useBackendStatus';
import { useNotifications } from '@/hooks/useNotifications';
import { useToast } from '@/hooks/useToast';
import { apiClient } from '@/services/api/api-client';
import { ApiError } from '@/services/api/api-errors';
import type {
  CredentialItem,
  DatabaseBackupItem,
  ExecutionLogItem,
  HealthResponse,
  MemorySettingsResponse,
  SettingItem,
  SettingValueType,
  SystemDiagnosticsResponse,
  SystemStatusResponse,
} from '@/types/api';

import './Settings.css';

interface SettingsProps {
  diagnostics: BackendDiagnostics;
}

type SettingsSection =
  | 'general'
  | 'ai'
  | 'automation'
  | 'memory'
  | 'security'
  | 'application';

const SECTION_TABS: Array<{ id: SettingsSection; label: string }> = [
  { id: 'general', label: 'General' },
  { id: 'ai', label: 'AI Configuration' },
  { id: 'automation', label: 'Automation' },
  { id: 'memory', label: 'Memory' },
  { id: 'security', label: 'Security' },
  { id: 'application', label: 'Application' },
];

export function Settings({ diagnostics }: SettingsProps) {
  const { showToast } = useToast();
  const { desktopAlertsEnabled, setDesktopAlertsEnabled } = useNotifications();
  const [section, setSection] = useState<SettingsSection>('general');

  const [settings, setSettings] = useState<SettingItem[]>([]);
  const [credentials, setCredentials] = useState<CredentialItem[]>([]);
  const [memorySettings, setMemorySettings] = useState<MemorySettingsResponse | null>(null);
  const [auditLogs, setAuditLogs] = useState<ExecutionLogItem[]>([]);
  const [toolsCount, setToolsCount] = useState<{ total: number; enabled: number }>({
    total: 0,
    enabled: 0,
  });
  const [pendingApprovals, setPendingApprovals] = useState<number>(0);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [systemStatus, setSystemStatus] = useState<SystemStatusResponse | null>(null);
  const [systemDiagnostics, setSystemDiagnostics] = useState<SystemDiagnosticsResponse | null>(null);
  const [backups, setBackups] = useState<DatabaseBackupItem[]>([]);
  const [confirmRestoreFile, setConfirmRestoreFile] = useState<string | null>(null);

  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState<boolean>(false);

  // General preferences mapped to AppSetting records
  const [defaultRoute, setDefaultRoute] = useState<string>('dashboard');

  // Automation preferences mapped to AppSetting records
  const [autoDryRun, setAutoDryRun] = useState<boolean>(false);
  const [stepTimeout, setStepTimeout] = useState<number>(120);
  const [notifyCompletion, setNotifyCompletion] = useState<boolean>(true);
  const [retentionDays, setRetentionDays] = useState<number>(30);

  // Custom AppSetting editor
  const [keyInput, setKeyInput] = useState('');
  const [valueInput, setValueInput] = useState('');
  const [typeInput, setTypeInput] = useState<SettingValueType>('string');
  const [descInput, setDescInput] = useState('');

  // Vault inputs
  const [credKey, setCredKey] = useState('');
  const [credVal, setCredVal] = useState('');
  const [confirmDeleteCredKey, setConfirmDeleteCredKey] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setIsLoading(true);
    setLoadError(null);
    const results = await Promise.allSettled([
      apiClient.listSettings(100, 0),
      apiClient.listCredentials(),
      apiClient.getMemorySettings(),
      apiClient.listTools(100, 0),
      apiClient.listApprovals('pending', 1, 0),
      apiClient.listLogs(10, 0),
      apiClient.getHealth(),
      apiClient.getSystemStatus(),
      apiClient.getSystemDiagnostics(),
      apiClient.listSystemBackups(),
    ]);

    const [sRes, cRes, mRes, tRes, aRes, lRes, hRes, sysRes, diagRes, bkpRes] = results;

    if (sRes.status === 'fulfilled') {
      setSettings(sRes.value.items);
      const map = new Map(sRes.value.items.map((item) => [item.key, item.value]));
      const routeVal = map.get('ui.default_route');
      if (routeVal) setDefaultRoute(routeVal);

      const desktopNotify = map.get('notifications.desktop');
      if (desktopNotify === 'true' || desktopNotify === 'false') {
        setDesktopAlertsEnabled(desktopNotify === 'true');
      }

      const dryRunVal = map.get('automation.default_dry_run');
      if (dryRunVal) setAutoDryRun(dryRunVal === 'true');

      const timeoutVal = Number(map.get('automation.step_timeout_seconds'));
      if (Number.isFinite(timeoutVal) && timeoutVal > 0) setStepTimeout(timeoutVal);

      const notifyDone = map.get('automation.notify_on_completion');
      if (notifyDone) setNotifyCompletion(notifyDone === 'true');

      const retain = Number(map.get('automation.history_retention_days'));
      if (Number.isFinite(retain) && retain > 0) setRetentionDays(retain);
    }

    if (cRes.status === 'fulfilled') setCredentials(cRes.value);
    if (mRes.status === 'fulfilled') setMemorySettings(mRes.value);
    if (tRes.status === 'fulfilled') {
      setToolsCount({
        total: tRes.value.items.length,
        enabled: tRes.value.items.filter((t) => t.enabled).length,
      });
    }
    if (aRes.status === 'fulfilled') setPendingApprovals(aRes.value.total);
    if (lRes.status === 'fulfilled') setAuditLogs(lRes.value.items);
    if (hRes.status === 'fulfilled') setHealth(hRes.value);
    if (sysRes.status === 'fulfilled') setSystemStatus(sysRes.value);
    if (diagRes.status === 'fulfilled') setSystemDiagnostics(diagRes.value);
    if (bkpRes.status === 'fulfilled') setBackups(bkpRes.value);

    const anyFulfilled = results.some((item) => item.status === 'fulfilled');
    if (!anyFulfilled) {
      setLoadError('Failed to connect to settings backend endpoints.');
    }
    setIsLoading(false);
  }, [setDesktopAlertsEnabled]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleSaveGeneral = async () => {
    setIsSaving(true);
    try {
      await Promise.all([
        apiClient.putSetting('ui.default_route', {
          value: defaultRoute,
          value_type: 'string',
          description: 'Initial workspace opened when desktop launches',
        }),
        apiClient.putSetting('notifications.desktop', {
          value: String(desktopAlertsEnabled),
          value_type: 'boolean',
          description: 'Trigger native desktop notifications for urgent automation alerts',
        }),
      ]);
      showToast({
        title: 'General Preferences Saved',
        message: `Startup route "${defaultRoute}" and desktop alerts saved.`,
        variant: 'default',
      });
      await loadAll();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Unable to save general settings.';
      showToast({ title: 'Save Failed', message, variant: 'critical' });
    } finally {
      setIsSaving(false);
    }
  };

  const handleSaveAutomationPrefs = async () => {
    setIsSaving(true);
    try {
      await Promise.all([
        apiClient.putSetting('automation.default_dry_run', {
          value: String(autoDryRun),
          value_type: 'boolean',
          description: 'Default dry-run mode hint in automation panels',
        }),
        apiClient.putSetting('automation.step_timeout_seconds', {
          value: String(Math.max(5, stepTimeout)),
          value_type: 'integer',
          description: 'Default step timeout budget (seconds)',
        }),
        apiClient.putSetting('automation.notify_on_completion', {
          value: String(notifyCompletion),
          value_type: 'boolean',
          description: 'Emit desktop alert when automations finish or fail',
        }),
        apiClient.putSetting('automation.history_retention_days', {
          value: String(Math.max(1, retentionDays)),
          value_type: 'integer',
          description: 'Audit and execution retention preference in days',
        }),
      ]);
      showToast({
        title: 'Automation Preferences Saved',
        message: 'Typed automation preferences persisted to database.',
        variant: 'default',
      });
      await loadAll();
    } catch (error) {
      const message =
        error instanceof ApiError ? error.message : 'Unable to save automation preferences.';
      showToast({ title: 'Save Failed', message, variant: 'critical' });
    } finally {
      setIsSaving(false);
    }
  };

  const handleSaveCustomSetting = async (event: React.FormEvent) => {
    event.preventDefault();
    const key = keyInput.trim();
    if (!key) return;
    setIsSaving(true);
    try {
      await apiClient.putSetting(key, {
        value: valueInput,
        value_type: typeInput,
        description: descInput.trim() || null,
      });
      showToast({ title: 'Setting Saved', message: `${key} updated.`, variant: 'default' });
      setKeyInput('');
      setValueInput('');
      setDescInput('');
      await loadAll();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Unable to persist setting.';
      showToast({ title: 'Save Failed', message, variant: 'critical' });
    } finally {
      setIsSaving(false);
    }
  };

  const handleSaveMemorySettings = async () => {
    if (!memorySettings) return;
    setIsSaving(true);
    try {
      const updated = await apiClient.updateMemorySettings({
        enabled: memorySettings.enabled,
        auto_extract_enabled: memorySettings.auto_extract_enabled,
        temporary_ttl_seconds: memorySettings.temporary_ttl_seconds,
        retention_days: memorySettings.retention_days,
        require_approval_for_persistent: memorySettings.require_approval_for_persistent,
      });
      setMemorySettings(updated);
      showToast({
        title: 'Memory Policy Saved',
        message: 'Updated Phase 11 memory extraction and retention policies.',
        variant: 'default',
      });
    } catch (error) {
      const message =
        error instanceof ApiError ? error.message : 'Failed to update memory settings.';
      showToast({ title: 'Memory Update Failed', message, variant: 'critical' });
    } finally {
      setIsSaving(false);
    }
  };

  const handleClearTempMemories = async () => {
    setIsSaving(true);
    try {
      const res = await apiClient.clearTemporaryMemories();
      showToast({
        title: 'Temporary Context Cleared',
        message: `Removed ${res.deleted_count} temporary context record(s).`,
        variant: 'default',
      });
    } catch (error) {
      const message =
        error instanceof ApiError ? error.message : 'Failed to clear temporary memory.';
      showToast({ title: 'Cleanup Failed', message, variant: 'critical' });
    } finally {
      setIsSaving(false);
    }
  };

  const handleSaveCredential = async (event: React.FormEvent) => {
    event.preventDefault();
    const key = credKey.trim();
    if (!key || !credVal) return;
    setIsSaving(true);
    try {
      await apiClient.putCredential(key, credVal);
      showToast({
        title: 'Credential Encrypted',
        message: `${key} sealed into DPAPI local vault.`,
        variant: 'default',
      });
      setCredKey('');
      setCredVal('');
      await loadAll();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed to save credential.';
      showToast({ title: 'Vault Error', message, variant: 'critical' });
    } finally {
      setIsSaving(false);
    }
  };

  const handleDeleteCredential = async (key: string) => {
    setIsSaving(true);
    try {
      await apiClient.deleteCredential(key);
      setConfirmDeleteCredKey(null);
      showToast({ title: 'Credential Removed', message: `${key} deleted from vault.`, variant: 'default' });
      await loadAll();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Deletion failed.';
      showToast({ title: 'Vault Error', message, variant: 'critical' });
    } finally {
      setIsSaving(false);
    }
  };

  const handleExportDiagnostics = async () => {
    setIsSaving(true);
    try {
      const report = await apiClient.exportSystemDiagnostics();
      const jsonText = JSON.stringify(report, null, 2);
      const blob = new Blob([jsonText], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      const stamp = new Date().toISOString().replace(/[:.]/g, '-');
      link.href = url;
      link.download = `pab-diagnostics-${stamp}.json`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      showToast({
        title: 'Diagnostics exported',
        message: 'Redacted diagnostics JSON report downloaded safely.',
        variant: 'default',
      });
    } catch (err) {
      showToast({
        title: 'Export failed',
        message: err instanceof ApiError ? err.message : 'Unable to export diagnostics.',
        variant: 'critical',
      });
    } finally {
      setIsSaving(false);
    }
  };

  const handleCreateBackup = async () => {
    setIsSaving(true);
    try {
      const created = await apiClient.createSystemBackup();
      showToast({
        title: 'Backup created',
        message: `${created.filename} (${Math.round(created.size_bytes / 1024)} KB, verified).`,
        variant: 'default',
      });
      await loadAll();
    } catch (err) {
      showToast({
        title: 'Backup failed',
        message: err instanceof ApiError ? err.message : 'Unable to create SQLite backup.',
        variant: 'critical',
      });
    } finally {
      setIsSaving(false);
    }
  };

  const handleRestoreBackup = async (filename: string) => {
    setIsSaving(true);
    try {
      const res = await apiClient.restoreSystemBackup(filename);
      setConfirmRestoreFile(null);
      showToast({
        title: 'Database restored',
        message: `Restored from ${res.restored_from}${res.pre_restore_backup ? ` (pre-restore saved: ${res.pre_restore_backup})` : ''}.`,
        variant: 'default',
      });
      await loadAll();
      await diagnostics.refresh();
    } catch (err) {
      showToast({
        title: 'Restore failed',
        message: err instanceof ApiError ? err.message : 'Unable to restore backup.',
        variant: 'critical',
      });
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <div className="settings-page">
      <div className="ui-tabs" role="tablist" aria-label="Settings sections">
        {SECTION_TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={section === tab.id}
            className={`ui-tab ${section === tab.id ? 'ui-tab--active' : ''}`}
            onClick={() => setSection(tab.id)}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {loadError && (
        <ErrorState
          title="Unable to Load Settings"
          message={loadError}
          retryLabel="Reload Settings"
          onRetry={() => void loadAll()}
        />
      )}

      {section === 'general' && (
        <>
          <section className="settings-page__panel">
            <div className="settings-page__header">
              <h2>General &amp; Appearance</h2>
              <span className="settings-page__hint mono">Monochrome Dark · Token-Based</span>
            </div>

            <div className="settings-page__grid">
              <div className="settings-page__field">
                <label className="settings-page__label" htmlFor="default-route-select">
                  Startup Workspace
                </label>
                <select
                  id="default-route-select"
                  className="settings-page__select"
                  value={defaultRoute}
                  onChange={(e) => setDefaultRoute(e.target.value)}
                >
                  {NAVIGATION_ITEMS.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.label} ({item.section})
                    </option>
                  ))}
                </select>
              </div>

              <div className="settings-page__field">
                <span className="settings-page__label">Visual Design System</span>
                <div className="settings-page__toggle-row">
                  <span>Dark Monochrome (#111111)</span>
                  <span className="settings-page__type mono">CSS Tokens</span>
                </div>
              </div>
            </div>

            <label className="settings-page__toggle-row">
              <span>
                Enable Native Desktop Notifications for urgent approvals, failures, and completed
                runs
              </span>
              <input
                type="checkbox"
                checked={desktopAlertsEnabled}
                onChange={(e) => setDesktopAlertsEnabled(e.target.checked)}
              />
            </label>

            <div className="settings-page__actions">
              <button
                type="button"
                className="settings-page__primary-btn"
                disabled={isSaving}
                onClick={() => void handleSaveGeneral()}
              >
                {isSaving ? 'Saving...' : 'Save General Preferences'}
              </button>
            </div>
          </section>

          <section className="settings-page__panel">
            <div className="settings-page__header">
              <h3>Typed Application Settings</h3>
              <span className="settings-page__hint mono">{settings.length} persisted keys</span>
            </div>

            <form className="settings-page__form" onSubmit={handleSaveCustomSetting}>
              <input
                className="settings-page__input mono"
                placeholder="setting.key"
                value={keyInput}
                onChange={(e) => setKeyInput(e.target.value)}
              />
              <select
                className="settings-page__select"
                value={typeInput}
                onChange={(e) => setTypeInput(e.target.value as SettingValueType)}
              >
                <option value="string">string</option>
                <option value="integer">integer</option>
                <option value="float">float</option>
                <option value="boolean">boolean</option>
                <option value="json">json</option>
              </select>
              <input
                className="settings-page__input"
                placeholder="Value"
                value={valueInput}
                onChange={(e) => setValueInput(e.target.value)}
              />
              <input
                className="settings-page__input"
                placeholder="Description (optional)"
                value={descInput}
                onChange={(e) => setDescInput(e.target.value)}
              />
              <button type="submit" className="settings-page__primary-btn" disabled={isSaving}>
                {isSaving ? 'Saving...' : 'Save Key'}
              </button>
            </form>

            {settings.length === 0 ? (
              <p className="settings-page__empty">
                {isLoading ? 'Loading settings...' : 'No application settings stored yet.'}
              </p>
            ) : (
              <div className="settings-page__list">
                {settings.map((item) => (
                  <div key={item.id} className="settings-page__row">
                    <div className="settings-page__row-meta">
                      <span className="mono">{item.key}</span>
                      <span className="settings-page__type mono">{item.value_type}</span>
                    </div>
                    <span className="settings-page__row-val mono">{item.value ?? 'null'}</span>
                    <button
                      type="button"
                      className="settings-page__secondary-btn"
                      onClick={() => {
                        setKeyInput(item.key);
                        setTypeInput(item.value_type);
                        setValueInput(item.value ?? '');
                        setDescInput(item.description ?? '');
                      }}
                    >
                      Edit
                    </button>
                  </div>
                ))}
              </div>
            )}
          </section>
        </>
      )}

      {section === 'ai' && <AIProviderSettings />}

      {section === 'automation' && (
        <section className="settings-page__panel">
          <div className="settings-page__header">
            <h2>Automation Engine Preferences</h2>
            <span className="settings-page__hint">
              Approval enforcement remains controlled server-side by PolicyEngine.
            </span>
          </div>

          <label className="settings-page__toggle-row">
            <span>Prefer Dry-Run preview toggle enabled when opening direct tool runners</span>
            <input
              type="checkbox"
              checked={autoDryRun}
              onChange={(e) => setAutoDryRun(e.target.checked)}
            />
          </label>

          <label className="settings-page__toggle-row">
            <span>Notify on automation completion or failure</span>
            <input
              type="checkbox"
              checked={notifyCompletion}
              onChange={(e) => setNotifyCompletion(e.target.checked)}
            />
          </label>

          <div className="settings-page__grid">
            <div className="settings-page__field">
              <label className="settings-page__label" htmlFor="step-timeout-input">
                Step Timeout Budget (seconds)
              </label>
              <input
                id="step-timeout-input"
                type="number"
                min={5}
                max={3600}
                className="settings-page__input mono"
                value={stepTimeout}
                onChange={(e) => setStepTimeout(Number(e.target.value) || 120)}
              />
            </div>

            <div className="settings-page__field">
              <label className="settings-page__label" htmlFor="retention-days-input">
                History Retention Preference (days)
              </label>
              <input
                id="retention-days-input"
                type="number"
                min={1}
                max={3650}
                className="settings-page__input mono"
                value={retentionDays}
                onChange={(e) => setRetentionDays(Number(e.target.value) || 30)}
              />
            </div>
          </div>

          <div className="settings-page__actions">
            <button
              type="button"
              className="settings-page__primary-btn"
              disabled={isSaving}
              onClick={() => void handleSaveAutomationPrefs()}
            >
              {isSaving ? 'Saving...' : 'Save Automation Preferences'}
            </button>
          </div>
        </section>
      )}

      {section === 'memory' && (
        <section className="settings-page__panel">
          <div className="settings-page__header">
            <h2>Memory Governance &amp; Retention</h2>
            <button
              type="button"
              className="settings-page__danger-btn"
              disabled={isSaving}
              onClick={() => void handleClearTempMemories()}
            >
              Clear Temporary Context
            </button>
          </div>

          {!memorySettings ? (
            <EmptyState
              title="Memory Settings Unavailable"
              description="Reload settings when the backend connection is active."
              actionLabel="Retry"
              onAction={() => void loadAll()}
            />
          ) : (
            <>
              <label className="settings-page__toggle-row">
                <span>Enable Personal &amp; Project Memory Subsystem</span>
                <input
                  type="checkbox"
                  checked={memorySettings.enabled}
                  onChange={(e) =>
                    setMemorySettings({ ...memorySettings, enabled: e.target.checked })
                  }
                />
              </label>

              <label className="settings-page__toggle-row">
                <span>Extract candidate workflow &amp; preference memories after sessions</span>
                <input
                  type="checkbox"
                  checked={memorySettings.auto_extract_enabled}
                  onChange={(e) =>
                    setMemorySettings({
                      ...memorySettings,
                      auto_extract_enabled: e.target.checked,
                    })
                  }
                />
              </label>

              <label className="settings-page__toggle-row">
                <span>Require explicit user approval before saving persistent memories</span>
                <input
                  type="checkbox"
                  checked={memorySettings.require_approval_for_persistent}
                  onChange={(e) =>
                    setMemorySettings({
                      ...memorySettings,
                      require_approval_for_persistent: e.target.checked,
                    })
                  }
                />
              </label>

              <div className="settings-page__grid">
                <div className="settings-page__field">
                  <label className="settings-page__label" htmlFor="mem-ttl">
                    Temporary Context TTL (seconds)
                  </label>
                  <input
                    id="mem-ttl"
                    type="number"
                    min={60}
                    className="settings-page__input mono"
                    value={memorySettings.temporary_ttl_seconds}
                    onChange={(e) =>
                      setMemorySettings({
                        ...memorySettings,
                        temporary_ttl_seconds: Number(e.target.value) || 3600,
                      })
                    }
                  />
                </div>

                <div className="settings-page__field">
                  <label className="settings-page__label" htmlFor="mem-retention">
                    Memory Retention (days)
                  </label>
                  <input
                    id="mem-retention"
                    type="number"
                    min={1}
                    className="settings-page__input mono"
                    value={memorySettings.retention_days}
                    onChange={(e) =>
                      setMemorySettings({
                        ...memorySettings,
                        retention_days: Number(e.target.value) || 90,
                      })
                    }
                  />
                </div>
              </div>

              <div className="settings-page__actions">
                <button
                  type="button"
                  className="settings-page__primary-btn"
                  disabled={isSaving}
                  onClick={() => void handleSaveMemorySettings()}
                >
                  {isSaving ? 'Saving...' : 'Save Memory Policies'}
                </button>
              </div>
            </>
          )}
        </section>
      )}

      {section === 'security' && (
        <>
          <section className="settings-page__panel">
            <div className="settings-page__header">
              <h2>Security Posture</h2>
              <span className="settings-page__hint mono">Zero-Trust Local Policy Engine</span>
            </div>
            <div className="settings-page__grid">
              <div className="settings-page__toggle-row">
                <span>Registered Tools Active</span>
                <span className="mono">
                  {toolsCount.enabled} / {toolsCount.total}
                </span>
              </div>
              <div className="settings-page__toggle-row">
                <span>Pending Human Approvals</span>
                <span className="mono">{pendingApprovals}</span>
              </div>
              <div className="settings-page__toggle-row">
                <span>Zero-Cost AI Policy</span>
                <span className="settings-page__type mono">ENFORCED</span>
              </div>
            </div>
          </section>

          <section className="settings-page__panel">
            <div className="settings-page__header">
              <h3>Encrypted Credential Vault (Windows DPAPI)</h3>
              <span className="settings-page__hint">
                Values are encrypted at rest and never exposed in plaintext.
              </span>
            </div>

            <form className="settings-page__vault-form" onSubmit={handleSaveCredential}>
              <input
                className="settings-page__input mono"
                placeholder="secret.key"
                value={credKey}
                onChange={(e) => setCredKey(e.target.value)}
              />
              <input
                type="password"
                className="settings-page__input mono"
                placeholder="Secret value"
                value={credVal}
                onChange={(e) => setCredVal(e.target.value)}
              />
              <button type="submit" className="settings-page__primary-btn" disabled={isSaving}>
                Store Secret
              </button>
            </form>

            {credentials.length === 0 ? (
              <p className="settings-page__empty">No secrets stored in DPAPI vault.</p>
            ) : (
              <div className="settings-page__list">
                {credentials.map((cred) => (
                  <div key={cred.key} className="settings-page__row">
                    <span className="mono">{cred.key}</span>
                    <span className="settings-page__masked mono">{cred.masked_preview}</span>
                    <div className="settings-page__actions">
                      {confirmDeleteCredKey === cred.key ? (
                        <>
                          <button
                            type="button"
                            className="settings-page__danger-btn"
                            disabled={isSaving}
                            onClick={() => void handleDeleteCredential(cred.key)}
                          >
                            Confirm Delete
                          </button>
                          <button
                            type="button"
                            className="settings-page__secondary-btn"
                            onClick={() => setConfirmDeleteCredKey(null)}
                          >
                            Cancel
                          </button>
                        </>
                      ) : (
                        <button
                          type="button"
                          className="settings-page__danger-btn"
                          onClick={() => setConfirmDeleteCredKey(cred.key)}
                        >
                          Delete
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section className="settings-page__panel">
            <div className="settings-page__header">
              <h3>Recent Security &amp; Audit Events</h3>
              <span className="settings-page__hint mono">Latest 10 entries</span>
            </div>
            {auditLogs.length === 0 ? (
              <p className="settings-page__empty">No security audit logs recorded yet.</p>
            ) : (
              <div className="settings-page__list">
                {auditLogs.map((entry) => (
                  <div key={entry.id} className="settings-page__row">
                    <span className="mono">{entry.event_type}</span>
                    <span className="settings-page__row-val">{entry.message}</span>
                    <span className="settings-page__hint mono">
                      {new Date(entry.created_at).toLocaleString()}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </section>
        </>
      )}

      {section === 'application' && (
        <>
          <section className="settings-page__panel">
            <div className="settings-page__header">
              <h2>Application &amp; Runtime Diagnostics</h2>
              <div className="settings-page__actions">
                <button
                  type="button"
                  className="settings-page__secondary-btn"
                  disabled={isSaving}
                  onClick={() => void handleExportDiagnostics()}
                >
                  Export Diagnostics
                </button>
                <button
                  type="button"
                  className="settings-page__secondary-btn"
                  disabled={diagnostics.isRefreshing}
                  onClick={() => {
                    void diagnostics.refresh();
                    void loadAll();
                  }}
                >
                  {diagnostics.isRefreshing ? 'Refreshing...' : 'Refresh Diagnostics'}
                </button>
              </div>
            </div>

            <div className="settings-page__list">
              <div className="settings-page__row">
                <span>Application Version</span>
                <span className="mono">{health?.version ?? systemStatus?.version ?? '0.14.0-rc.1'}</span>
                <span className="settings-page__type mono">Phase 14 RC</span>
              </div>
              <div className="settings-page__row">
                <span>Backend Connection</span>
                <span className="mono">{diagnostics.connectionState.toUpperCase()}</span>
                <span className="settings-page__type mono">
                  {health?.status?.toUpperCase() ?? 'UNKNOWN'}
                </span>
              </div>
              <div className="settings-page__row">
                <span>Host Runtime</span>
                <span className="mono">
                  {diagnostics.isElectronRuntime
                    ? systemDiagnostics?.packaged
                      ? 'Packaged Electron App'
                      : 'Electron Desktop Shell'
                    : 'Web Browser Runtime'}
                </span>
                <span className="settings-page__type mono">{systemStatus?.platform ?? 'Windows'}</span>
              </div>
              <div className="settings-page__row">
                <span>Python &amp; Database</span>
                <span className="mono">
                  {systemStatus
                    ? `Python ${systemStatus.python_version} · ${systemStatus.database_dialect}`
                    : 'Checking...'}
                </span>
                <span className="settings-page__type mono">
                  {systemDiagnostics?.database.integrity_ok
                    ? 'INTEGRITY OK'
                    : systemStatus?.database_connected
                      ? 'CONNECTED'
                      : 'OFFLINE'}
                </span>
              </div>
              <div className="settings-page__row">
                <span>Alembic Schema &amp; WAL</span>
                <span className="mono">
                  {systemDiagnostics?.database.alembic_current ?? '-'} /{' '}
                  {systemDiagnostics?.database.alembic_head ?? '-'}
                </span>
                <span className="settings-page__type mono">
                  {String(systemDiagnostics?.database.wal_mode ?? '-').toUpperCase()}
                </span>
              </div>
              <div className="settings-page__row">
                <span>Backend Uptime</span>
                <span className="mono">
                  {systemStatus ? `${systemStatus.uptime_seconds.toFixed(1)}s` : '-'}
                </span>
                <span className="settings-page__type mono">
                  {systemStatus?.environment ?? health?.environment ?? '-'}
                </span>
              </div>
            </div>
          </section>

          <section className="settings-page__panel">
            <div className="settings-page__header">
              <div>
                <h3>SQLite Backups &amp; Recovery</h3>
                <p className="settings-page__hint">
                  Automatic pre-migration backups run before schema upgrades. Stored separately from program binaries.
                </p>
              </div>
              <button
                type="button"
                className="settings-page__primary-btn"
                disabled={isSaving}
                onClick={() => void handleCreateBackup()}
              >
                Create Backup
              </button>
            </div>

            {backups.length === 0 ? (
              <p className="settings-page__empty">No verified SQLite backups created yet.</p>
            ) : (
              <div className="settings-page__list">
                {backups.map((bkp) => (
                  <div key={bkp.filename} className="settings-page__row">
                    <span className="mono">{bkp.filename}</span>
                    <span className="settings-page__row-val mono">
                      {bkp.reason} · {Math.max(1, Math.round(bkp.size_bytes / 1024))} KB ·{' '}
                      {bkp.integrity_ok ? 'verified' : 'corrupt'}
                    </span>
                    <div className="settings-page__actions">
                      {confirmRestoreFile === bkp.filename ? (
                        <>
                          <button
                            type="button"
                            className="settings-page__danger-btn"
                            disabled={isSaving}
                            onClick={() => void handleRestoreBackup(bkp.filename)}
                          >
                            Confirm Restore
                          </button>
                          <button
                            type="button"
                            className="settings-page__secondary-btn"
                            onClick={() => setConfirmRestoreFile(null)}
                          >
                            Cancel
                          </button>
                        </>
                      ) : (
                        <button
                          type="button"
                          className="settings-page__secondary-btn"
                          disabled={isSaving || !bkp.integrity_ok}
                          onClick={() => setConfirmRestoreFile(bkp.filename)}
                        >
                          Restore
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}
