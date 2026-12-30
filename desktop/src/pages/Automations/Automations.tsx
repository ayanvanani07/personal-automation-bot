import { useCallback, useEffect, useState, type FormEvent } from 'react';

import { ApprovalDialog } from '@/components/ApprovalDialog/ApprovalDialog';
import { ConfirmDialog } from '@/components/ConfirmDialog/ConfirmDialog';
import { LoadingScreen } from '@/components/LoadingScreen/LoadingScreen';
import { useToast } from '@/hooks/useToast';
import { apiClient } from '@/services/api/api-client';
import { ApiError } from '@/services/api/api-errors';
import { websocketClient } from '@/services/websocket/websocket-client';
import type {
  ApprovalItem,
  DesktopSessionStatusItem,
  FilesystemSummaryItem,
  WindowInfoItem,
  WindowsApplicationItem,
  WindowsCatalogResponse,
} from '@/types/api';
import { AutomationRunsPanel } from '@/features/automations/AutomationRunsPanel';

import './Automations.css';

type DesktopTabId = 'applications' | 'windows' | 'system' | 'files' | 'runs';

interface ProposedMoveItem {
  source: string;
  destination: string;
  filename: string;
  category: string;
  size_bytes: number;
  collision_safe_renamed: boolean;
}

interface PendingApprovalAction {
  approval: ApprovalItem;
  toolName: string;
  parameters: Record<string, unknown>;
  onCompleted?: () => Promise<void> | void;
}

export function Automations() {
  const { showToast } = useToast();
  const [activeTab, setActiveTab] = useState<DesktopTabId>('applications');
  const [isInitialLoading, setIsInitialLoading] = useState(true);
  const [isBusy, setIsBusy] = useState(false);

  const [sessionStatus, setSessionStatus] = useState<DesktopSessionStatusItem | null>(null);
  const [catalog, setCatalog] = useState<WindowsCatalogResponse | null>(null);
  const [windowsList, setWindowsList] = useState<WindowInfoItem[]>([]);
  const [windowsError, setWindowsError] = useState<string | null>(null);

  const [systemData, setSystemData] = useState<Record<string, unknown> | null>(null);
  const [resourceData, setResourceData] = useState<Record<string, unknown> | null>(null);
  const [processesList, setProcessesList] = useState<Array<Record<string, unknown>>>([]);

  const [workspacePath, setWorkspacePath] = useState('.');
  const [fsSummary, setFsSummary] = useState<FilesystemSummaryItem | null>(null);
  const [proposedMoves, setProposedMoves] = useState<ProposedMoveItem[]>([]);
  const [fsError, setFsError] = useState<string | null>(null);

  // Custom app registration form
  const [showCustomForm, setShowCustomForm] = useState(false);
  const [customAppId, setCustomAppId] = useState('');
  const [customDisplayName, setCustomDisplayName] = useState('');
  const [customExePath, setCustomExePath] = useState('');

  // Approval / Confirmation state
  const [pendingAction, setPendingAction] = useState<PendingApprovalAction | null>(null);
  const [isApprovalSubmitting, setIsApprovalSubmitting] = useState(false);
  const [confirmRemoveApp, setConfirmRemoveApp] = useState<WindowsApplicationItem | null>(null);

  const loadApplicationsAndSession = useCallback(async (forceRefresh = false) => {
    const [sess, cat] = await Promise.all([
      apiClient.getDesktopSession(),
      forceRefresh ? apiClient.refreshWindowsApplications() : apiClient.listWindowsApplications(false),
    ]);
    setSessionStatus(sess);
    setCatalog(cat);
  }, []);

  const loadVisibleWindows = useCallback(async () => {
    try {
      const items = await apiClient.listVisibleWindows();
      setWindowsList(items);
      setWindowsError(null);
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Unable to enumerate desktop windows.';
      setWindowsError(msg);
      setWindowsList([]);
    }
  }, []);

  const loadSystemAndProcesses = useCallback(async () => {
    const [sysRes, resRes, procRes, sess] = await Promise.all([
      apiClient.executeTool('system_info', { parameters: {} }),
      apiClient.executeTool('resource_monitor', { parameters: {} }),
      apiClient.executeTool('process_manager', { parameters: { action: 'list', limit: 20 } }),
      apiClient.getDesktopSession(),
    ]);
    setSessionStatus(sess);
    setSystemData((sysRes.result?.data as Record<string, unknown>) ?? null);
    setResourceData((resRes.result?.data as Record<string, unknown>) ?? null);
    const procData = procRes.result?.data as { processes?: Array<Record<string, unknown>> } | undefined;
    setProcessesList(procData?.processes ?? []);
  }, []);

  const loadFilesystem = useCallback(async (targetPath: string) => {
    try {
      const summary = await apiClient.getFilesystemSummary(targetPath || '.');
      setFsSummary(summary);
      setFsError(null);
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to inspect directory.';
      setFsError(msg);
      setFsSummary(null);
    }
  }, []);

  useEffect(() => {
    void (async () => {
      try {
        await Promise.all([loadApplicationsAndSession(false), loadFilesystem('.')]);
      } catch (error) {
        const msg = error instanceof ApiError ? error.message : 'Failed to load desktop workspace.';
        showToast({ title: 'Desktop Workspace Error', message: msg, variant: 'critical' });
      } finally {
        setIsInitialLoading(false);
      }
    })();
  }, [loadApplicationsAndSession, loadFilesystem, showToast]);

  useEffect(() => {
    if (activeTab === 'windows') {
      void loadVisibleWindows();
    } else if (activeTab === 'system') {
      void loadSystemAndProcesses().catch((err) => {
        const msg = err instanceof ApiError ? err.message : 'System check failed.';
        showToast({ title: 'System Telemetry Failed', message: msg, variant: 'critical' });
      });
    }
  }, [activeTab, loadSystemAndProcesses, loadVisibleWindows, showToast]);

  useEffect(() => {
    const unsubscribe = websocketClient.subscribe((event) => {
      switch (event.event_type) {
        case 'windows.application_discovered':
        case 'windows.application_launched':
          void loadApplicationsAndSession(false).catch(() => {});
          break;
        case 'windows.window_state_changed':
        case 'windows.window_closed':
          if (activeTab === 'windows') {
            void loadVisibleWindows();
          }
          break;
        case 'filesystem.organization_completed':
          void loadFilesystem(workspacePath);
          break;
        default:
          break;
      }
    });
    return () => unsubscribe();
  }, [activeTab, loadApplicationsAndSession, loadFilesystem, loadVisibleWindows, workspacePath]);

  const executeGatedAction = async (
    toolName: string,
    parameters: Record<string, unknown>,
    successTitle: string,
    onCompleted?: () => Promise<void> | void,
  ) => {
    setIsBusy(true);
    try {
      const response = await apiClient.executeTool(toolName, { parameters });
      if (response.status === 'awaiting_approval' && response.approval_id) {
        const approval = await apiClient.getApproval(response.approval_id);
        setPendingAction({ approval, toolName, parameters, onCompleted });
        return;
      }
      showToast({
        title: successTitle,
        message: response.message,
        variant: 'default',
      });
      if (onCompleted) {
        await onCompleted();
      }
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : `Action on '${toolName}' failed.`;
      showToast({ title: 'Action Blocked / Failed', message: msg, variant: 'critical' });
    } finally {
      setIsBusy(false);
    }
  };

  const handleApproveAction = async (approvalId: string) => {
    if (!pendingAction) {
      return;
    }
    setIsApprovalSubmitting(true);
    try {
      await apiClient.approveRequest(approvalId);
      const execRes = await apiClient.executeTool(pendingAction.toolName, {
        parameters: pendingAction.parameters,
        approval_id: approvalId,
      });
      showToast({
        title: 'Approved Action Completed',
        message: execRes.message,
        variant: 'default',
      });
      const doneCb = pendingAction.onCompleted;
      setPendingAction(null);
      if (doneCb) {
        await doneCb();
      }
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Approved execution failed.';
      showToast({ title: 'Execution Failed', message: msg, variant: 'critical' });
    } finally {
      setIsApprovalSubmitting(false);
    }
  };

  const handleRejectAction = async (approvalId: string, reason?: string) => {
    setIsApprovalSubmitting(true);
    try {
      await apiClient.rejectRequest(approvalId, reason);
      setPendingAction(null);
      showToast({ title: 'Action Rejected', message: 'Operation cancelled safely.', variant: 'critical' });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Rejection failed.';
      showToast({ title: 'Error', message: msg, variant: 'critical' });
    } finally {
      setIsApprovalSubmitting(false);
    }
  };

  const handleRegisterCustomApp = async (event: FormEvent) => {
    event.preventDefault();
    if (!customAppId.trim() || !customDisplayName.trim() || !customExePath.trim()) {
      return;
    }
    setIsBusy(true);
    try {
      await apiClient.registerCustomApplication({
        app_id: customAppId.trim(),
        display_name: customDisplayName.trim(),
        executable_path: customExePath.trim(),
      });
      setCustomAppId('');
      setCustomDisplayName('');
      setCustomExePath('');
      setShowCustomForm(false);
      await loadApplicationsAndSession(false);
      showToast({ title: 'Application Registered', message: 'Custom entry verified and saved.', variant: 'default' });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Registration rejected.';
      showToast({ title: 'Registration Error', message: msg, variant: 'critical' });
    } finally {
      setIsBusy(false);
    }
  };

  const handleProposeOrganization = async () => {
    setIsBusy(true);
    try {
      const res = await apiClient.executeTool('filesystem_inspector', {
        parameters: { action: 'organize_plan', path: workspacePath || '.' },
      });
      const data = res.result?.data as { proposed_moves?: ProposedMoveItem[] } | undefined;
      const moves = data?.proposed_moves ?? [];
      setProposedMoves(moves);
      showToast({
        title: 'Organization Proposal Ready',
        message: `${moves.length} collision-safe move(s) proposed (no files moved yet).`,
        variant: 'default',
      });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Organization scan failed.';
      showToast({ title: 'Scan Failed', message: msg, variant: 'critical' });
    } finally {
      setIsBusy(false);
    }
  };

  if (isInitialLoading) {
    return <LoadingScreen message="Loading Windows & Filesystem workspace..." />;
  }

  return (
    <div className="automations-page">
      <section className="automations-page__banner">
        <div className="automations-page__banner-meta">
          <span className="automations-page__pill mono">
            {sessionStatus?.is_windows ? 'WIN32 DESKTOP' : (sessionStatus?.platform ?? 'HOST').toUpperCase()}
          </span>
          <span className="automations-page__pill mono">
            {sessionStatus?.desktop_available ? 'SESSION ACTIVE' : 'SESSION UNAVAILABLE'}
          </span>
          {sessionStatus?.virtual_screen && (
            <span className="automations-page__pill mono">
              {sessionStatus.virtual_screen.width}×{sessionStatus.virtual_screen.height}
            </span>
          )}
        </div>
        <div className="automations-page__tabs" role="tablist" aria-label="Desktop and files panels">
          {(['applications', 'windows', 'system', 'files', 'runs'] as DesktopTabId[]).map((tab) => (
            <button
              key={tab}
              type="button"
              role="tab"
              aria-selected={activeTab === tab}
              className={`automations-page__tab ${activeTab === tab ? 'automations-page__tab--active' : ''}`}
              onClick={() => setActiveTab(tab)}
            >
              {tab === 'runs'
                ? 'Automation Runs'
                : tab.charAt(0).toUpperCase() + tab.slice(1)}
            </button>
          ))}
        </div>
      </section>

      {activeTab === 'applications' && (
        <section className="automations-page__panel">
          <div className="automations-page__panel-header">
            <div>
              <h2>Registered Windows Applications ({catalog?.total ?? 0})</h2>
              <p className="automations-page__hint">
                Validated application catalog without shell execution or arbitrary CLI arguments.
              </p>
            </div>
            <div className="automations-page__controls">
              <button
                type="button"
                className="automations-page__btn"
                disabled={isBusy}
                onClick={() => void loadApplicationsAndSession(true)}
              >
                Refresh Catalog
              </button>
              <button
                type="button"
                className="automations-page__btn automations-page__btn--primary"
                onClick={() => setShowCustomForm((prev) => !prev)}
              >
                {showCustomForm ? 'Close Form' : '+ Register Custom App'}
              </button>
            </div>
          </div>

          {showCustomForm && (
            <form className="automations-page__form" onSubmit={(e) => void handleRegisterCustomApp(e)}>
              <input
                className="automations-page__input mono"
                placeholder="app_id (e.g. obs_studio)"
                value={customAppId}
                onChange={(e) => setCustomAppId(e.target.value)}
              />
              <input
                className="automations-page__input"
                placeholder="Display Name"
                value={customDisplayName}
                onChange={(e) => setCustomDisplayName(e.target.value)}
              />
              <input
                className="automations-page__input mono"
                placeholder="Full validated .exe path"
                value={customExePath}
                onChange={(e) => setCustomExePath(e.target.value)}
              />
              <button type="submit" className="automations-page__btn automations-page__btn--primary" disabled={isBusy}>
                Save
              </button>
            </form>
          )}

          {!catalog || catalog.applications.length === 0 ? (
            <p className="automations-page__empty">
              No Windows applications discovered on this host or catalog cache is empty.
            </p>
          ) : (
            <div className="automations-page__grid">
              {catalog.applications.map((app) => (
                <article key={app.app_id} className="automations-page__card">
                  <div className="automations-page__card-top">
                    <span className="automations-page__card-title">{app.display_name}</span>
                    <span className="automations-page__pill mono">{app.source_type.toUpperCase()}</span>
                  </div>
                  <div className="automations-page__card-meta mono">
                    <span>ID: {app.app_id}</span>
                    <span>{app.executable_available ? 'EXE READY' : 'MISSING EXE'}</span>
                    <span>
                      {app.is_running ? `RUNNING (${app.running_pids.slice(0, 3).join(', ')})` : 'STOPPED'}
                    </span>
                  </div>
                  <div className="automations-page__controls">
                    <button
                      type="button"
                      className="automations-page__btn automations-page__btn--primary"
                      disabled={isBusy || !app.executable_available}
                      onClick={() =>
                        void executeGatedAction(
                          'windows_apps',
                          { action: 'launch', application: app.app_id },
                          `Launched ${app.display_name}`,
                          () => loadApplicationsAndSession(false),
                        )
                      }
                    >
                      Launch
                    </button>
                    {app.source_type === 'custom' && (
                      <button
                        type="button"
                        className="automations-page__btn automations-page__btn--danger"
                        disabled={isBusy}
                        onClick={() => setConfirmRemoveApp(app)}
                      >
                        Remove
                      </button>
                    )}
                  </div>
                </article>
              ))}
            </div>
          )}
        </section>
      )}

      {activeTab === 'windows' && (
        <section className="automations-page__panel">
          <div className="automations-page__panel-header">
            <div>
              <h2>Visible Desktop Windows ({windowsList.length})</h2>
              <p className="automations-page__hint">
                Identity-verified controls; protected shell/elevated windows are guarded and closing requires approval.
              </p>
            </div>
            <button
              type="button"
              className="automations-page__btn"
              disabled={isBusy}
              onClick={() => void loadVisibleWindows()}
            >
              Refresh Windows
            </button>
          </div>

          {windowsError && <div className="automations-page__error">{windowsError}</div>}

          {windowsList.length === 0 ? (
            <p className="automations-page__empty">No non-protected application windows detected.</p>
          ) : (
            <div className="automations-page__list">
              {windowsList.map((win) => (
                <article key={`${win.hwnd}-${win.pid}`} className="automations-page__row">
                  <div className="automations-page__row-info">
                    <div className="automations-page__card-top">
                      <span className="automations-page__card-title">{win.title}</span>
                      <div className="automations-page__card-meta mono">
                        {win.is_foreground && <span className="automations-page__pill">FOREGROUND</span>}
                        <span className="automations-page__pill">{win.state.toUpperCase()}</span>
                        {win.is_elevated && <span className="automations-page__pill">ELEVATED (LOCKED)</span>}
                      </div>
                    </div>
                    <span className="automations-page__hint mono">
                      {win.process_name} · PID {win.pid} · HWND {win.hwnd}
                    </span>
                  </div>
                  <div className="automations-page__controls">
                    <button
                      type="button"
                      className="automations-page__btn"
                      disabled={isBusy || win.is_elevated}
                      onClick={() =>
                        void executeGatedAction(
                          'windows_windows',
                          {
                            action: 'focus',
                            hwnd: win.hwnd,
                            expected_pid: win.pid,
                            expected_process_name: win.process_name,
                          },
                          'Window Focused',
                          loadVisibleWindows,
                        )
                      }
                    >
                      Focus
                    </button>
                    <button
                      type="button"
                      className="automations-page__btn"
                      disabled={isBusy || win.is_elevated}
                      onClick={() =>
                        void executeGatedAction(
                          'windows_windows',
                          {
                            action: win.state === 'minimized' ? 'restore' : 'minimize',
                            hwnd: win.hwnd,
                            expected_pid: win.pid,
                            expected_process_name: win.process_name,
                          },
                          win.state === 'minimized' ? 'Window Restored' : 'Window Minimized',
                          loadVisibleWindows,
                        )
                      }
                    >
                      {win.state === 'minimized' ? 'Restore' : 'Minimize'}
                    </button>
                    <button
                      type="button"
                      className="automations-page__btn automations-page__btn--danger"
                      disabled={isBusy || win.is_elevated || win.is_protected}
                      onClick={() =>
                        void executeGatedAction(
                          'windows_windows',
                          {
                            action: 'close',
                            hwnd: win.hwnd,
                            expected_pid: win.pid,
                            expected_process_name: win.process_name,
                          },
                          'Window Closed',
                          loadVisibleWindows,
                        )
                      }
                    >
                      Close
                    </button>
                  </div>
                </article>
              ))}
            </div>
          )}
        </section>
      )}

      {activeTab === 'system' && (
        <section className="automations-page__panel">
          <div className="automations-page__panel-header">
            <div>
              <h2>Windows System &amp; Process Telemetry</h2>
              <p className="automations-page__hint">
                Live OS hardware metrics and top active processes with protected-process safety enforcement.
              </p>
            </div>
            <button
              type="button"
              className="automations-page__btn"
              disabled={isBusy}
              onClick={() => void loadSystemAndProcesses()}
            >
              Refresh Metrics
            </button>
          </div>

          <div className="automations-page__metrics-grid">
            <div className="automations-page__card">
              <span className="automations-page__hint mono">OPERATING SYSTEM</span>
              <strong>
                {String(systemData?.os_name ?? '-')} {String(systemData?.os_release ?? '')}
              </strong>
              <span className="automations-page__hint mono">
                CPU: {String(systemData?.cpu_model ?? 'Unknown')}
              </span>
            </div>
            <div className="automations-page__card">
              <span className="automations-page__hint mono">CPU &amp; MEMORY</span>
              <strong>
                CPU {String(resourceData?.cpu_percent ?? 0)}% · RAM {String(resourceData?.memory_percent ?? 0)}%
              </strong>
              <span className="automations-page__hint mono">
                Available: {String(resourceData?.memory_available_mb ?? 0)} / {String(resourceData?.memory_total_mb ?? 0)} MB
              </span>
            </div>
            <div className="automations-page__card">
              <span className="automations-page__hint mono">WORKSPACE DISK</span>
              <strong>{String(resourceData?.disk_percent ?? 0)}% Used</strong>
              <span className="automations-page__hint mono">
                Free: {String(resourceData?.disk_free_gb ?? 0)} / {String(resourceData?.disk_total_gb ?? 0)} GB
              </span>
            </div>
          </div>

          <div className="automations-page__list">
            {processesList.map((proc) => (
              <article key={String(proc.pid)} className="automations-page__row">
                <div className="automations-page__row-info">
                  <span className="automations-page__card-title mono">
                    {String(proc.name)} (PID {String(proc.pid)})
                  </span>
                  <span className="automations-page__hint mono">
                    MEM: {String(proc.memory_percent)}% · STATUS: {String(proc.status)}
                    {proc.is_protected ? ' · PROTECTED' : ''}
                  </span>
                </div>
                <button
                  type="button"
                  className="automations-page__btn automations-page__btn--danger"
                  disabled={isBusy || Boolean(proc.is_protected)}
                  onClick={() =>
                    void executeGatedAction(
                      'process_manager',
                      {
                        action: 'terminate',
                        pid: Number(proc.pid),
                        expected_name: String(proc.name),
                      },
                      `Terminated PID ${String(proc.pid)}`,
                      loadSystemAndProcesses,
                    )
                  }
                >
                  Terminate
                </button>
              </article>
            ))}
          </div>
        </section>
      )}

      {activeTab === 'files' && (
        <section className="automations-page__panel">
          <div className="automations-page__panel-header">
            <div>
              <h2>Confined Workspace Files &amp; Safe Organization</h2>
              <p className="automations-page__hint">
                Deterministic file classification with read-only proposals and collision-safe approved execution.
              </p>
            </div>
            <div className="automations-page__controls">
              <input
                className="automations-page__input mono"
                aria-label="Workspace subpath"
                value={workspacePath}
                onChange={(e) => setWorkspacePath(e.target.value)}
                placeholder="."
              />
              <button
                type="button"
                className="automations-page__btn"
                disabled={isBusy}
                onClick={() => void loadFilesystem(workspacePath)}
              >
                Scan
              </button>
              <button
                type="button"
                className="automations-page__btn"
                disabled={isBusy}
                onClick={() =>
                  void executeGatedAction(
                    'windows_apps',
                    { action: 'open_folder', path: workspacePath || '.' },
                    'Opened Folder in Explorer',
                  )
                }
              >
                Open in Explorer
              </button>
              <button
                type="button"
                className="automations-page__btn automations-page__btn--primary"
                disabled={isBusy}
                onClick={() => void handleProposeOrganization()}
              >
                Propose Organization
              </button>
            </div>
          </div>

          {fsError && <div className="automations-page__error">{fsError}</div>}

          {fsSummary && (
            <div className="automations-page__metrics-grid">
              <div className="automations-page__card">
                <span className="automations-page__hint mono">COUNTS</span>
                <strong>
                  {fsSummary.file_count} files · {fsSummary.directory_count} folders
                </strong>
                <span className="automations-page__hint mono">
                  Empty folders: {fsSummary.empty_directory_count}
                </span>
              </div>
              <div className="automations-page__card">
                <span className="automations-page__hint mono">CATEGORIES</span>
                <span className="automations-page__hint mono">
                  {Object.entries(fsSummary.categories)
                    .map(([k, v]) => `${k}:${v}`)
                    .join(' · ') || 'None'}
                </span>
              </div>
              <div className="automations-page__card">
                <span className="automations-page__hint mono">EXTENSIONS</span>
                <span className="automations-page__hint mono">
                  {Object.entries(fsSummary.extensions)
                    .slice(0, 8)
                    .map(([k, v]) => `${k}:${v}`)
                    .join(' · ') || 'None'}
                </span>
              </div>
            </div>
          )}

          {proposedMoves.length > 0 && (
            <div className="automations-page__list">
              <div className="automations-page__panel-header">
                <h3>Proposed Organization Moves ({proposedMoves.length})</h3>
                <button
                  type="button"
                  className="automations-page__btn automations-page__btn--primary"
                  disabled={isBusy}
                  onClick={() =>
                    void executeGatedAction(
                      'filesystem_organizer',
                      {
                        directory: workspacePath || '.',
                        collision_policy: 'rename',
                        operations: proposedMoves.map((m) => ({
                          source: m.source,
                          destination: m.destination,
                        })),
                      },
                      'Files Organized',
                      async () => {
                        setProposedMoves([]);
                        await loadFilesystem(workspacePath);
                      },
                    )
                  }
                >
                  Apply Organization
                </button>
              </div>
              {proposedMoves.slice(0, 25).map((mv, idx) => (
                <article key={idx} className="automations-page__row">
                  <div className="automations-page__row-info">
                    <span className="automations-page__card-title mono">
                      {mv.filename} → {mv.category}/
                    </span>
                    <span className="automations-page__hint mono">
                      {mv.size_bytes} bytes
                      {mv.collision_safe_renamed ? ' · collision-safe rename' : ''}
                    </span>
                  </div>
                </article>
              ))}
            </div>
          )}
        </section>
      )}

      {activeTab === 'runs' && <AutomationRunsPanel />}

      <ApprovalDialog
        approval={pendingAction?.approval ?? null}
        isSubmitting={isApprovalSubmitting}
        onApprove={(id) => void handleApproveAction(id)}
        onReject={(id, reason) => void handleRejectAction(id, reason)}
        onClose={() => setPendingAction(null)}
      />

      <ConfirmDialog
        open={confirmRemoveApp !== null}
        title="Remove custom Windows application?"
        description="Removing removes only this app registration from Personal Automation Bot, never uninstalling the program from Windows."
        confirmLabel="Remove Entry"
        variant="danger"
        onConfirm={() => {
          if (confirmRemoveApp) {
            void apiClient
              .deleteCustomApplication(confirmRemoveApp.app_id)
              .then(() => loadApplicationsAndSession(false))
              .finally(() => setConfirmRemoveApp(null));
          }
        }}
        onCancel={() => setConfirmRemoveApp(null)}
      />
    </div>
  );
}
