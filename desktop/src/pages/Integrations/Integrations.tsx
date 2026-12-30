import { useCallback, useEffect, useState, type FormEvent } from 'react';

import { ConfirmDialog } from '@/components/ConfirmDialog/ConfirmDialog';
import { CalendarConsole } from '@/features/integrations/CalendarConsole';
import { GitHubConsole } from '@/features/integrations/GitHubConsole';
import { GmailConsole } from '@/features/integrations/GmailConsole';
import { LoadingScreen } from '@/components/LoadingScreen/LoadingScreen';
import { useToast } from '@/hooks/useToast';
import { apiClient } from '@/services/api/api-client';
import { ApiError } from '@/services/api/api-errors';
import { websocketClient } from '@/services/websocket/websocket-client';
import type {
  IntegrationConnectionItem,
  IntegrationHealthItem,
  IntegrationOverviewResponse,
  IntegrationProvider,
  IntegrationProviderSummary,
  OAuthStartResponse,
} from '@/types/api';

import './Integrations.css';

interface DisconnectTarget {
  provider: IntegrationProvider;
  connection: IntegrationConnectionItem;
}

export function Integrations() {
  const { showToast } = useToast();
  const notify = useCallback(
    (title: string, variant: 'default' | 'critical' = 'default') => {
      showToast({ title, variant });
    },
    [showToast],
  );

  const [isLoading, setIsLoading] = useState(true);
  const [isBusy, setIsBusy] = useState(false);
  const [overview, setOverview] = useState<IntegrationOverviewResponse | null>(null);
  const [healthByProvider, setHealthByProvider] = useState<Record<string, IntegrationHealthItem[]>>({});
  const [selectedProvider, setSelectedProvider] = useState<IntegrationProvider>('gmail');

  const [pendingOAuth, setPendingOAuth] = useState<OAuthStartResponse | null>(null);
  const [oauthCode, setOauthCode] = useState('');
  const [oauthError, setOauthError] = useState<string | null>(null);
  const [disconnectTarget, setDisconnectTarget] = useState<DisconnectTarget | null>(null);

  const loadOverview = useCallback(async () => {
    try {
      const data = await apiClient.listIntegrations();
      setOverview(data);
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to load integrations.';
      notify(msg, 'critical');
    } finally {
      setIsLoading(false);
    }
  }, [notify]);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  useEffect(() => {
    const unsubscribe = websocketClient.subscribe((event) => {
      if (event.event_type.startsWith('integration.')) {
        void loadOverview();
      }
    });
    return unsubscribe;
  }, [loadOverview]);

  const handleStartOAuth = async (provider: IntegrationProvider, connectionId?: string) => {
    setIsBusy(true);
    setOauthError(null);
    setOauthCode('');
    try {
      const start = connectionId
        ? await apiClient.reconnectIntegration(provider, connectionId, {
            origin: window.location.origin,
          })
        : await apiClient.startIntegrationOAuth(provider, {
            origin: window.location.origin,
          });
      setPendingOAuth(start);
      setSelectedProvider(provider);
      notify(`Generated OAuth authorization request for ${provider}.`);
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Unable to initialize OAuth flow.';
      setOauthError(msg);
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  const handleCompleteOAuth = async (event: FormEvent) => {
    event.preventDefault();
    if (!pendingOAuth) {
      return;
    }
    setIsBusy(true);
    setOauthError(null);
    try {
      const conn = await apiClient.completeIntegrationOAuthCallback(pendingOAuth.provider, {
        code: oauthCode.trim(),
        state: pendingOAuth.state,
        origin: window.location.origin,
      });
      notify(`Connected ${conn.provider} account "${conn.account_identifier}".`);
      setPendingOAuth(null);
      setOauthCode('');
      await loadOverview();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'OAuth callback verification failed.';
      setOauthError(msg);
    } finally {
      setIsBusy(false);
    }
  };

  const handleCheckHealth = async (provider: IntegrationProvider, connectionId?: string) => {
    setIsBusy(true);
    try {
      const results = await apiClient.checkIntegrationHealth(provider, connectionId);
      setHealthByProvider((prev) => ({ ...prev, [provider]: results }));
      const healthyCount = results.filter((item) => item.healthy).length;
      notify(`${provider} health probe: ${healthyCount}/${results.length} healthy.`);
      await loadOverview();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Health probe failed.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  const handleConfirmDisconnect = async () => {
    if (!disconnectTarget) {
      return;
    }
    setIsBusy(true);
    try {
      const res = await apiClient.disconnectIntegration(
        disconnectTarget.provider,
        disconnectTarget.connection.id,
      );
      notify(
        `Disconnected "${res.account_identifier}" (${res.revoked_upstream ? 'revoked upstream & ' : ''}cleared vault).`,
      );
      setDisconnectTarget(null);
      await loadOverview();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to disconnect account.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  if (isLoading) {
    return <LoadingScreen message="Loading integration services..." />;
  }

  const providers = overview?.providers ?? [];
  const activeSummary: IntegrationProviderSummary | undefined =
    providers.find((item) => item.provider === selectedProvider) ?? providers[0];
  const healthyResultsCount = Object.values(healthByProvider)
    .flat()
    .filter((entry) => entry.healthy).length;

  return (
    <div className="integrations-page">
      <section className="integrations-page__kpis" aria-label="Integrations summary">
        <div className="integrations-page__kpi-card">
          <span className="integrations-page__kpi-label">Supported Providers</span>
          <span className="integrations-page__kpi-value">{providers.length}</span>
        </div>
        <div className="integrations-page__kpi-card">
          <span className="integrations-page__kpi-label">Total Accounts</span>
          <span className="integrations-page__kpi-value">{overview?.total_connections ?? 0}</span>
        </div>
        <div className="integrations-page__kpi-card">
          <span className="integrations-page__kpi-label">Connected</span>
          <span className="integrations-page__kpi-value">{overview?.connected_accounts ?? 0}</span>
        </div>
        <div className="integrations-page__kpi-card">
          <span className="integrations-page__kpi-label">Healthy Probes</span>
          <span className="integrations-page__kpi-value">{healthyResultsCount}</span>
        </div>
      </section>

      <div className="integrations-page__toolbar">
        <p className="integrations-page__hint">
          OAuth tokens remain encrypted inside the Windows DPAPI vault and are never exposed to the
          frontend. Write actions enforce centralized policy and approval checks.
        </p>
        <button
          type="button"
          className="integrations-page__btn"
          disabled={isBusy}
          onClick={() => void loadOverview()}
        >
          Refresh Connections
        </button>
      </div>

      {oauthError && !pendingOAuth && (
        <div className="integrations-page__banner integrations-page__banner--danger">{oauthError}</div>
      )}

      <section className="integrations-page__cards" aria-label="Integration providers">
        {providers.map((summary) => {
          const isSelected = activeSummary?.provider === summary.provider;
          const providerHealth = healthByProvider[summary.provider] ?? [];
          return (
            <article
              key={summary.provider}
              className={`integrations-page__card ${
                isSelected ? 'integrations-page__card--selected' : ''
              }`}
            >
              <div className="integrations-page__card-header">
                <div>
                  <h2>{summary.display_name}</h2>
                  <p className="integrations-page__hint">{summary.description}</p>
                </div>
                <div className="integrations-page__badges">
                  <span
                    className={`integrations-page__badge ${
                      summary.oauth_configured ? 'integrations-page__badge--accent' : ''
                    }`}
                  >
                    {summary.oauth_configured ? 'OAuth Env Ready' : 'OAuth Env Unconfigured'}
                  </span>
                  <span className="integrations-page__badge">
                    {summary.connected_count}/{summary.connection_count} Connected
                  </span>
                </div>
              </div>

              <div>
                <p className="integrations-page__section-label">Least-Privilege Default Scopes</p>
                <div className="integrations-page__scope-list">
                  {summary.default_scopes.map((scope) => (
                    <span key={scope} className="integrations-page__badge">
                      {scope.replace('https://www.googleapis.com/auth/', '')}
                    </span>
                  ))}
                </div>
              </div>

              <div className="integrations-page__actions">
                <button
                  type="button"
                  className="integrations-page__btn integrations-page__btn--primary"
                  disabled={isBusy}
                  onClick={() => void handleStartOAuth(summary.provider)}
                >
                  Connect {summary.display_name}
                </button>
                <button
                  type="button"
                  className="integrations-page__btn"
                  disabled={isBusy}
                  onClick={() => void handleCheckHealth(summary.provider)}
                >
                  Check Health
                </button>
                <button
                  type="button"
                  className="integrations-page__btn"
                  onClick={() => setSelectedProvider(summary.provider)}
                >
                  Inspect Details
                </button>
              </div>

              {providerHealth.length > 0 && (
                <div className="integrations-page__banner">
                  {providerHealth.map((h) => (
                    <div key={h.connection_id ?? h.provider} className="mono">
                      Health [{h.status.toUpperCase()}]: {h.message}
                      {h.latency_ms !== null ? ` (${h.latency_ms}ms)` : ''}
                    </div>
                  ))}
                </div>
              )}

              <div>
                <p className="integrations-page__section-label">Connected Accounts</p>
                {summary.connections.length === 0 ? (
                  <div className="integrations-page__empty">
                    No {summary.display_name} accounts connected yet.
                  </div>
                ) : (
                  <div className="integrations-page__account-list">
                    {summary.connections.map((conn) => (
                      <div key={conn.id} className="integrations-page__account-row">
                        <div className="integrations-page__account-top">
                          <span className="integrations-page__account-name">
                            {conn.display_name
                              ? `${conn.display_name} (${conn.account_identifier})`
                              : conn.account_identifier}
                          </span>
                          <span
                            className={`integrations-page__badge ${
                              conn.connection_status === 'connected'
                                ? 'integrations-page__badge--accent'
                                : conn.connection_status === 'error' ||
                                    conn.connection_status === 'revoked' ||
                                    conn.connection_status === 'expired'
                                  ? 'integrations-page__badge--danger'
                                  : ''
                            }`}
                          >
                            {conn.connection_status.toUpperCase()}
                          </span>
                        </div>

                        <div className="integrations-page__meta-grid mono">
                          <span>
                            Connected:{' '}
                            {conn.connected_at
                              ? new Date(conn.connected_at).toLocaleString()
                              : 'Never'}
                          </span>
                          <span>
                            Last Sync:{' '}
                            {conn.last_synced_at
                              ? new Date(conn.last_synced_at).toLocaleString()
                              : 'Never'}
                          </span>
                          <span>Vault Ref: {conn.credential_ref ?? 'Cleared'}</span>
                        </div>

                        {conn.last_error && (
                          <div className="integrations-page__banner integrations-page__banner--danger">
                            {conn.last_error}
                          </div>
                        )}

                        <div className="integrations-page__actions">
                          <button
                            type="button"
                            className="integrations-page__btn"
                            disabled={isBusy}
                            onClick={() => void handleCheckHealth(summary.provider, conn.id)}
                          >
                            Probe Health
                          </button>
                          <button
                            type="button"
                            className="integrations-page__btn"
                            disabled={isBusy}
                            onClick={() => void handleStartOAuth(summary.provider, conn.id)}
                          >
                            Reconnect
                          </button>
                          <button
                            type="button"
                            className="integrations-page__btn integrations-page__btn--danger"
                            disabled={isBusy}
                            onClick={() =>
                              setDisconnectTarget({ provider: summary.provider, connection: conn })
                            }
                          >
                            Disconnect
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </article>
          );
        })}
      </section>

      {pendingOAuth && (
        <section className="integrations-page__panel" aria-label="OAuth Authorization Completion">
          <div className="integrations-page__card-header">
            <div>
              <h3>Complete OAuth Authorization ({pendingOAuth.provider})</h3>
              <p className="integrations-page__hint">
                Open the authorization URL below, approve the requested least-privilege scopes, and
                paste the returned authorization code to store encrypted credentials in the backend
                vault.
              </p>
            </div>
            <button
              type="button"
              className="integrations-page__btn"
              onClick={() => {
                setPendingOAuth(null);
                setOauthError(null);
              }}
            >
              Close
            </button>
          </div>

          <div className="integrations-page__banner mono">
            Authorization URL: {pendingOAuth.authorization_url}
          </div>
          <div className="integrations-page__actions">
            <button
              type="button"
              className="integrations-page__btn"
              onClick={() => window.open(pendingOAuth.authorization_url, '_blank', 'noopener,noreferrer')}
            >
              Open Consent Page in Browser
            </button>
            <span className="integrations-page__badge">State expires: {pendingOAuth.expires_at}</span>
          </div>

          <form onSubmit={(e) => void handleCompleteOAuth(e)} className="integrations-page__form">
            <div className="integrations-page__field">
              <label htmlFor="oauth-code-input">Authorization Code</label>
              <input
                id="oauth-code-input"
                required
                className="integrations-page__input mono"
                value={oauthCode}
                onChange={(e) => setOauthCode(e.target.value)}
                placeholder="Paste OAuth callback authorization code"
              />
            </div>

            {oauthError && (
              <div className="integrations-page__banner integrations-page__banner--danger">
                {oauthError}
              </div>
            )}

            <div className="integrations-page__actions">
              <button
                type="submit"
                className="integrations-page__btn integrations-page__btn--primary"
                disabled={isBusy || !oauthCode.trim()}
              >
                Exchange Code &amp; Connect
              </button>
            </div>
          </form>
        </section>
      )}

      {activeSummary && (
        <section className="integrations-page__panel" aria-label="Integration inspection details">
          <div className="integrations-page__card-header">
            <div>
              <h3>{activeSummary.display_name} Registered Tools &amp; Sync Streams</h3>
              <p className="integrations-page__hint">
                Every external operation executes through ToolRegistry &amp; AutomationEngine. High
                and confirmation-gated mutations require single-use user approval.
              </p>
            </div>
          </div>

          <div>
            <p className="integrations-page__section-label">
              Available Registered Tools ({activeSummary.available_tools.length})
            </p>
            <div className="integrations-page__tools-list">
              {activeSummary.available_tools.map((toolName) => (
                <span key={toolName} className="integrations-page__badge">
                  {toolName}
                </span>
              ))}
            </div>
          </div>

          {activeSummary.connections.some((c) => c.sync_states.length > 0) && (
            <div className="integrations-page__table-wrap">
              <table className="integrations-page__table">
                <thead>
                  <tr>
                    <th>Account</th>
                    <th>Resource Stream</th>
                    <th>Sync Status</th>
                    <th>Last Synchronized</th>
                    <th>Cursor / Error</th>
                  </tr>
                </thead>
                <tbody>
                  {activeSummary.connections.flatMap((conn) =>
                    conn.sync_states.map((sync) => (
                      <tr key={sync.id}>
                        <td className="mono">{conn.account_identifier}</td>
                        <td className="mono">{sync.resource_type}</td>
                        <td className="mono">{sync.sync_status.toUpperCase()}</td>
                        <td className="mono">
                          {sync.last_synced_at
                            ? new Date(sync.last_synced_at).toLocaleString()
                            : 'Never'}
                        </td>
                        <td className="mono">{sync.error_information || sync.sync_cursor || '-'}</td>
                      </tr>
                    )),
                  )}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {activeSummary?.provider === 'gmail' && (
        <GmailConsole connections={activeSummary.connections} />
      )}
      {activeSummary?.provider === 'google_calendar' && (
        <CalendarConsole connections={activeSummary.connections} />
      )}
      {activeSummary?.provider === 'github' && (
        <GitHubConsole connections={activeSummary.connections} />
      )}

      <ConfirmDialog
        open={disconnectTarget !== null}
        title="Disconnect & Revoke Integration"
        description={
          disconnectTarget
            ? `Disconnect ${disconnectTarget.provider} account "${disconnectTarget.connection.account_identifier}"? Encrypted OAuth tokens will be revoked and removed from the credential vault.`
            : ''
        }
        confirmLabel="Disconnect Account"
        variant="danger"
        isSubmitting={isBusy}
        onConfirm={() => void handleConfirmDisconnect()}
        onCancel={() => setDisconnectTarget(null)}
      />
    </div>
  );
}
