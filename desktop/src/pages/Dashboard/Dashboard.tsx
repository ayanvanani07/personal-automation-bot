import type { BackendDiagnostics } from '@/hooks/useBackendStatus';
import { API_CONFIG } from '@/services/api/api-config';

import './Dashboard.css';

interface DashboardProps {
  diagnostics: BackendDiagnostics;
}

export function Dashboard({ diagnostics }: DashboardProps) {
  const {
    connectionState,
    health,
    systemStatus,
    appInfo,
    platformInfo,
    electronBackendStatus,
    isElectronRuntime,
    errorMessage,
    lastUpdatedAt,
  } = diagnostics;

  return (
    <div className="dashboard">
      {errorMessage && (
        <div className="dashboard__alert" role="alert">
          <div>
            <strong className="dashboard__alert-title">Backend Connection Issue:</strong>{' '}
            {errorMessage}
          </div>
          <span className="mono">{API_CONFIG.baseUrl}</span>
        </div>
      )}

      <section className="dashboard__grid" aria-label="Foundation health summary">
        <article className="dashboard__card">
          <div className="dashboard__card-header">
            <h2>FastAPI Backend</h2>
            <span className={`dashboard__tag dashboard__tag--${connectionState}`}>
              {health ? health.status.toUpperCase() : connectionState.toUpperCase()}
            </span>
          </div>
          <dl className="dashboard__metrics">
            <div className="dashboard__metric">
              <dt>API Base URL</dt>
              <dd className="mono">{API_CONFIG.baseUrl}</dd>
            </div>
            <div className="dashboard__metric">
              <dt>Service Version</dt>
              <dd className="mono">{health?.version ?? 'Unavailable'}</dd>
            </div>
            <div className="dashboard__metric">
              <dt>Environment</dt>
              <dd>{health?.environment ?? 'Unavailable'}</dd>
            </div>
            <div className="dashboard__metric">
              <dt>Uptime</dt>
              <dd className="mono">
                {systemStatus ? `${systemStatus.uptime_seconds.toFixed(1)}s` : '—'}
              </dd>
            </div>
          </dl>
        </article>

        <article className="dashboard__card">
          <div className="dashboard__card-header">
            <h2>SQLite Database</h2>
            <span
              className={`dashboard__tag ${
                health?.database === 'connected'
                  ? 'dashboard__tag--connected'
                  : 'dashboard__tag--disconnected'
              }`}
            >
              {health?.database === 'connected' ? 'CONNECTED' : 'DISCONNECTED'}
            </span>
          </div>
          <dl className="dashboard__metrics">
            <div className="dashboard__metric">
              <dt>Dialect</dt>
              <dd className="mono">{systemStatus?.database_dialect ?? 'sqlite'}</dd>
            </div>
            <div className="dashboard__metric">
              <dt>Python Runtime</dt>
              <dd className="mono">{systemStatus?.python_version ?? 'Unavailable'}</dd>
            </div>
            <div className="dashboard__metric">
              <dt>Host Platform</dt>
              <dd className="mono">{systemStatus?.platform ?? 'Unavailable'}</dd>
            </div>
            <div className="dashboard__metric">
              <dt>Last Checked</dt>
              <dd className="mono">{lastUpdatedAt ?? 'Pending'}</dd>
            </div>
          </dl>
        </article>

        <article className="dashboard__card">
          <div className="dashboard__card-header">
            <h2>Desktop Shell & Preload IPC</h2>
            <span
              className={`dashboard__tag ${
                isElectronRuntime ? 'dashboard__tag--connected' : 'dashboard__tag--neutral'
              }`}
            >
              {isElectronRuntime ? 'ELECTRON' : 'BROWSER'}
            </span>
          </div>
          <dl className="dashboard__metrics">
            <div className="dashboard__metric">
              <dt>App Name</dt>
              <dd>{appInfo?.name ?? 'Personal Automation Bot'}</dd>
            </div>
            <div className="dashboard__metric">
              <dt>Desktop Version</dt>
              <dd className="mono">{appInfo?.version ?? '0.1.0'}</dd>
            </div>
            <div className="dashboard__metric">
              <dt>Platform / Arch</dt>
              <dd className="mono">
                {platformInfo ? `${platformInfo.platform} (${platformInfo.arch})` : 'Web DOM'}
              </dd>
            </div>
            <div className="dashboard__metric">
              <dt>Managed Backend</dt>
              <dd>
                {electronBackendStatus
                  ? electronBackendStatus.managedByElectron
                    ? 'Spawned by Electron'
                    : 'External / Attached'
                  : 'N/A in Browser'}
              </dd>
            </div>
          </dl>
        </article>
      </section>

      <section className="dashboard__card dashboard__foundation">
        <div className="dashboard__card-header">
          <h2>System Foundation Status</h2>
          <span className="dashboard__tag dashboard__tag--connected">READY</span>
        </div>
        <p className="dashboard__description">
          Core Electron isolation, monochrome design system, FastAPI backend, SQLite migrations,
          WebSocket event bus, security policy &amp; approval controls, DPAPI credential vault, and
          confined filesystem/system tools are active. AI orchestration, workflow execution, browser
          control, and external integrations remain cleanly reserved for Phase 4+.
        </p>
      </section>
    </div>
  );
}
