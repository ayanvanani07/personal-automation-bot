import { useCallback, useEffect, useState, type FormEvent } from 'react';

import { ConfirmDialog } from '@/components/ConfirmDialog/ConfirmDialog';
import { LoadingScreen } from '@/components/LoadingScreen/LoadingScreen';
import { AIProviderSettings } from '@/features/ai/AIProviderSettings';
import { useToast } from '@/hooks/useToast';
import { apiClient } from '@/services/api/api-client';
import { ApiError } from '@/services/api/api-errors';
import type { CredentialItem, SettingItem, SettingValueType } from '@/types/api';

import './Settings.css';

const VALUE_TYPES: SettingValueType[] = ['string', 'integer', 'float', 'boolean', 'json'];

export function Settings() {
  const { showToast } = useToast();
  const [settings, setSettings] = useState<SettingItem[]>([]);
  const [credentials, setCredentials] = useState<CredentialItem[]>([]);
  const [isLoading, setIsLoading] = useState(true);

  const [settingKey, setSettingKey] = useState('');
  const [settingType, setSettingType] = useState<SettingValueType>('string');
  const [settingValue, setSettingValue] = useState('');
  const [settingDesc, setSettingDesc] = useState('');
  const [isSavingSetting, setIsSavingSetting] = useState(false);

  const [credKey, setCredKey] = useState('');
  const [credValue, setCredValue] = useState('');
  const [isSavingCred, setIsSavingCred] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    try {
      const [settingsRes, credsRes] = await Promise.all([
        apiClient.listSettings(50, 0),
        apiClient.listCredentials(),
      ]);
      setSettings(settingsRes.items);
      setCredentials(credsRes);
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed to load settings.';
      showToast({ title: 'Settings Load Failed', message, variant: 'critical' });
    } finally {
      setIsLoading(false);
    }
  }, [showToast]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleSaveSetting = async (event: FormEvent) => {
    event.preventDefault();
    if (!settingKey.trim()) {
      return;
    }
    setIsSavingSetting(true);
    try {
      await apiClient.putSetting(settingKey.trim(), {
        value: settingValue,
        value_type: settingType,
        description: settingDesc.trim() || null,
      });
      showToast({
        title: 'Setting Saved',
        message: `Persisted '${settingKey.trim()}'.`,
        variant: 'default',
      });
      setSettingKey('');
      setSettingValue('');
      setSettingDesc('');
      await loadData();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed to save setting.';
      showToast({ title: 'Setting Rejected', message, variant: 'critical' });
    } finally {
      setIsSavingSetting(false);
    }
  };

  const handleSaveCredential = async (event: FormEvent) => {
    event.preventDefault();
    if (!credKey.trim() || !credValue) {
      return;
    }
    setIsSavingCred(true);
    try {
      await apiClient.putCredential(credKey.trim(), credValue);
      showToast({
        title: 'Credential Encrypted',
        message: `Stored '${credKey.trim()}' in secure vault.`,
        variant: 'default',
      });
      setCredKey('');
      setCredValue('');
      await loadData();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed to save credential.';
      showToast({ title: 'Vault Error', message, variant: 'critical' });
    } finally {
      setIsSavingCred(false);
    }
  };

  const handleDeleteCredential = async (key: string) => {
    try {
      await apiClient.deleteCredential(key);
      showToast({
        title: 'Credential Removed',
        message: `Deleted '${key}' from vault.`,
        variant: 'default',
      });
      setDeleteTarget(null);
      await loadData();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Delete failed.';
      showToast({ title: 'Delete Failed', message, variant: 'critical' });
    }
  };

  if (isLoading) {
    return <LoadingScreen message="Loading settings and credential vault..." />;
  }

  return (
    <div className="settings-page">
      <AIProviderSettings />

      <section className="settings-page__panel">
        <div className="settings-page__header">
          <h2>Application Settings</h2>
          <span className="settings-page__hint">Non-secret typed configuration</span>
        </div>

        <form className="settings-page__form" onSubmit={(e) => void handleSaveSetting(e)}>
          <input
            type="text"
            className="settings-page__input mono"
            placeholder="Key (e.g. ui.density)"
            value={settingKey}
            onChange={(e) => setSettingKey(e.target.value)}
            required
          />
          <select
            className="settings-page__select mono"
            value={settingType}
            onChange={(e) => setSettingType(e.target.value as SettingValueType)}
          >
            {VALUE_TYPES.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
          <input
            type="text"
            className="settings-page__input mono"
            placeholder="Value"
            value={settingValue}
            onChange={(e) => setSettingValue(e.target.value)}
          />
          <input
            type="text"
            className="settings-page__input"
            placeholder="Optional description"
            value={settingDesc}
            onChange={(e) => setSettingDesc(e.target.value)}
          />
          <button type="submit" className="settings-page__primary-btn" disabled={isSavingSetting}>
            {isSavingSetting ? 'Saving...' : 'Save Setting'}
          </button>
        </form>

        {settings.length === 0 ? (
          <p className="settings-page__empty">No database settings persisted yet.</p>
        ) : (
          <div className="settings-page__list">
            {settings.map((item) => (
              <div key={item.id} className="settings-page__row">
                <div className="settings-page__row-meta">
                  <span className="mono">{item.key}</span>
                  <span className="settings-page__type mono">{item.value_type}</span>
                </div>
                <div className="settings-page__row-val mono">{item.value ?? 'null'}</div>
                <button
                  type="button"
                  className="settings-page__secondary-btn"
                  onClick={() => {
                    setSettingKey(item.key);
                    setSettingType(item.value_type);
                    setSettingValue(item.value ?? '');
                    setSettingDesc(item.description ?? '');
                  }}
                >
                  Edit
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="settings-page__panel">
        <div className="settings-page__header">
          <h2>Encrypted Credential Vault</h2>
          <span className="settings-page__hint">Write-only DPAPI protected secrets</span>
        </div>

        <form className="settings-page__vault-form" onSubmit={(e) => void handleSaveCredential(e)}>
          <input
            type="text"
            className="settings-page__input mono"
            placeholder="Credential key (e.g. github.pat)"
            value={credKey}
            onChange={(e) => setCredKey(e.target.value)}
            required
          />
          <input
            type="password"
            className="settings-page__input mono"
            placeholder="Secret value (never shown again)"
            value={credValue}
            onChange={(e) => setCredValue(e.target.value)}
            required
          />
          <button type="submit" className="settings-page__primary-btn" disabled={isSavingCred}>
            {isSavingCred ? 'Encrypting...' : 'Store Secret'}
          </button>
        </form>

        {credentials.length === 0 ? (
          <p className="settings-page__empty">No encrypted credentials stored yet.</p>
        ) : (
          <div className="settings-page__list">
            {credentials.map((cred) => (
              <div key={cred.key} className="settings-page__row">
                <span className="mono">{cred.key}</span>
                <span className="settings-page__masked mono">{cred.masked_preview}</span>
                <button
                  type="button"
                  className="settings-page__danger-btn"
                  onClick={() => setDeleteTarget(cred.key)}
                >
                  Remove
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      <ConfirmDialog
        open={deleteTarget !== null}
        title={`Remove credential '${deleteTarget ?? ''}'?`}
        description="This permanently deletes the encrypted secret from the local credential vault."
        confirmLabel="Remove Credential"
        variant="danger"
        onConfirm={() => {
          if (deleteTarget) {
            void handleDeleteCredential(deleteTarget);
          }
        }}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  );
}
