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
  BrowserArtifactListResponse,
  BrowserLocatorStrategy,
  BrowserPageContentItem,
  BrowserSessionItem,
} from '@/types/api';

import './Browser.css';

type InspectorTab = 'text' | 'headings' | 'links' | 'buttons' | 'forms';

interface BrowserActivityEntry {
  id: string;
  eventType: string;
  timestamp: string;
  summary: string;
}

interface PendingBrowserApproval {
  approval: ApprovalItem;
  toolName: string;
  parameters: Record<string, unknown>;
}

export function Browser() {
  const { showToast } = useToast();
  const [sessions, setSessions] = useState<BrowserSessionItem[]>([]);
  const [selectedSessionId, setSelectedSessionId] = useState<string>('');
  const [newSessionName, setNewSessionName] = useState('Managed Browser Session');
  const [urlInput, setUrlInput] = useState('https://example.com');
  const [contentSnapshot, setContentSnapshot] = useState<BrowserPageContentItem | null>(null);
  const [artifacts, setArtifacts] = useState<BrowserArtifactListResponse>({
    screenshots: [],
    downloads: [],
  });
  const [activeTab, setActiveTab] = useState<InspectorTab>('text');

  // Controlled interaction state
  const [locatorStrategy, setLocatorStrategy] = useState<BrowserLocatorStrategy>('role');
  const [locatorValue, setLocatorValue] = useState('button');
  const [locatorName, setLocatorName] = useState('');
  const [fillValue, setFillValue] = useState('');
  const [selectedKey, setSelectedKey] = useState('Enter');
  const [markAsSubmit, setMarkAsSubmit] = useState(false);
  const [downloadUrlInput, setDownloadUrlInput] = useState('');

  const [activityFeed, setActivityFeed] = useState<BrowserActivityEntry[]>([]);
  const [isInitialLoading, setIsInitialLoading] = useState(true);
  const [isBusy, setIsBusy] = useState(false);
  const [closeSessionTarget, setCloseSessionTarget] = useState<BrowserSessionItem | null>(null);
  const [pendingApproval, setPendingApproval] = useState<PendingBrowserApproval | null>(null);
  const [isApprovalSubmitting, setIsApprovalSubmitting] = useState(false);

  const selectedSession =
    sessions.find((session) => session.session_id === selectedSessionId) ?? sessions[0] ?? null;

  const loadWorkspace = useCallback(async () => {
    const [sessionsList, artifactsList] = await Promise.all([
      apiClient.listBrowserSessions(),
      apiClient.listBrowserArtifacts(),
    ]);
    setSessions(sessionsList);
    setArtifacts(artifactsList);
    setSelectedSessionId((prev) => {
      if (prev && sessionsList.some((s) => s.session_id === prev)) {
        return prev;
      }
      return sessionsList[0]?.session_id ?? '';
    });
  }, []);

  useEffect(() => {
    void (async () => {
      try {
        await loadWorkspace();
      } catch (error) {
        const msg = error instanceof ApiError ? error.message : 'Failed to load browser workspace.';
        showToast({ title: 'Browser Workspace Error', message: msg, variant: 'critical' });
      } finally {
        setIsInitialLoading(false);
      }
    })();
  }, [loadWorkspace, showToast]);

  useEffect(() => {
    const unsubscribe = websocketClient.subscribe((event) => {
      if (!event.event_type.startsWith('browser.')) {
        return;
      }
      const entry: BrowserActivityEntry = {
        id: `${event.timestamp}-${event.event_type}-${Math.random().toString(16).slice(2, 7)}`,
        eventType: event.event_type,
        timestamp: event.timestamp,
        summary: JSON.stringify(event.payload),
      };
      setActivityFeed((prev) => [entry, ...prev].slice(0, 20));
      void loadWorkspace().catch(() => {});
    });
    return () => unsubscribe();
  }, [loadWorkspace]);

  const inspectActivePage = useCallback(
    async (sessionId: string, pageId?: string) => {
      try {
        const snapshot = await apiClient.inspectBrowserPageContent(sessionId, pageId);
        setContentSnapshot(snapshot);
        setUrlInput(snapshot.url);
      } catch (error) {
        const msg = error instanceof ApiError ? error.message : 'Unable to inspect active page.';
        showToast({ title: 'Inspection Failed', message: msg, variant: 'critical' });
      }
    },
    [showToast],
  );

  const runBrowserTool = async (
    toolName: string,
    parameters: Record<string, unknown>,
    successTitle: string,
    refreshContentAfter = true,
  ) => {
    if (!selectedSession) {
      return;
    }
    setIsBusy(true);
    try {
      const response = await apiClient.executeTool(toolName, { parameters });
      if (response.status === 'awaiting_approval' && response.approval_id) {
        const approval = await apiClient.getApproval(response.approval_id);
        setPendingApproval({ approval, toolName, parameters });
        return;
      }
      showToast({ title: successTitle, message: response.message, variant: 'default' });
      await loadWorkspace();
      if (refreshContentAfter && selectedSession) {
        await inspectActivePage(selectedSession.session_id, selectedSession.active_page_id ?? undefined);
      }
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : `Browser tool '${toolName}' failed.`;
      showToast({ title: 'Browser Action Blocked / Failed', message: msg, variant: 'critical' });
    } finally {
      setIsBusy(false);
    }
  };

  const handleCreateSession = async (event: FormEvent) => {
    event.preventDefault();
    setIsBusy(true);
    try {
      const created = await apiClient.createBrowserSession({
        session_name: newSessionName.trim() || 'Managed Browser Session',
      });
      await loadWorkspace();
      setSelectedSessionId(created.session_id);
      setContentSnapshot(null);
      showToast({
        title: 'Browser Session Ready',
        message: `Launched ${created.headless ? 'headless' : 'visible'} Chromium session.`,
        variant: 'default',
      });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to create browser session.';
      showToast({ title: 'Launch Error', message: msg, variant: 'critical' });
    } finally {
      setIsBusy(false);
    }
  };

  const handleCloseSession = async () => {
    if (!closeSessionTarget) {
      return;
    }
    setIsBusy(true);
    try {
      await apiClient.closeBrowserSession(closeSessionTarget.session_id);
      if (contentSnapshot?.session_id === closeSessionTarget.session_id) {
        setContentSnapshot(null);
      }
      setCloseSessionTarget(null);
      await loadWorkspace();
      showToast({ title: 'Session Closed', message: 'Browser processes closed cleanly.', variant: 'default' });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to close browser session.';
      showToast({ title: 'Close Failed', message: msg, variant: 'critical' });
    } finally {
      setIsBusy(false);
    }
  };

  const handleApproveBrowserAction = async (approvalId: string) => {
    if (!pendingApproval || !selectedSession) {
      return;
    }
    setIsApprovalSubmitting(true);
    try {
      await apiClient.approveRequest(approvalId);
      const execRes = await apiClient.executeTool(pendingApproval.toolName, {
        parameters: pendingApproval.parameters,
        approval_id: approvalId,
      });
      showToast({
        title: 'Approved Action Completed',
        message: execRes.message,
        variant: 'default',
      });
      setPendingApproval(null);
      await loadWorkspace();
      await inspectActivePage(selectedSession.session_id, selectedSession.active_page_id ?? undefined);
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Approved browser action failed.';
      showToast({ title: 'Execution Failed', message: msg, variant: 'critical' });
    } finally {
      setIsApprovalSubmitting(false);
    }
  };

  const handleRejectBrowserAction = async (approvalId: string, reason?: string) => {
    setIsApprovalSubmitting(true);
    try {
      await apiClient.rejectRequest(approvalId, reason);
      setPendingApproval(null);
      showToast({ title: 'Action Rejected', message: 'Browser operation cancelled safely.', variant: 'critical' });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to reject request.';
      showToast({ title: 'Error', message: msg, variant: 'critical' });
    } finally {
      setIsApprovalSubmitting(false);
    }
  };

  const buildLocatorSpec = () => ({
    strategy: locatorStrategy,
    value: locatorValue.trim(),
    ...(locatorName.trim() ? { name: locatorName.trim() } : {}),
  });

  if (isInitialLoading) {
    return <LoadingScreen message="Initializing managed Playwright browser workspace..." />;
  }

  return (
    <div className="browser-page">
      <section className="browser-page__panel">
        <div className="browser-page__header">
          <div>
            <h2>Isolated Playwright Sessions</h2>
            <p className="browser-page__hint">
              Non-persistent Chromium sessions protected against SSRF, private-network redirects, and dangerous downloads.
            </p>
          </div>

          <form className="browser-page__launch-form" onSubmit={(e) => void handleCreateSession(e)}>
            <input
              type="text"
              className="browser-page__input"
              value={newSessionName}
              onChange={(e) => setNewSessionName(e.target.value)}
              placeholder="Session label"
              aria-label="New browser session name"
            />
            <button type="submit" className="browser-page__btn browser-page__btn--primary" disabled={isBusy}>
              Launch Chromium Session
            </button>
          </form>
        </div>

        {sessions.length === 0 ? (
          <p className="browser-page__empty">
            No active Playwright sessions. Launch a managed Chromium session above to navigate and inspect pages.
          </p>
        ) : (
          <div className="browser-page__sessions-grid">
            {sessions.map((session) => {
              const isSelected = selectedSession?.session_id === session.session_id;
              return (
                <article
                  key={session.session_id}
                  className={`browser-page__session-card ${isSelected ? 'browser-page__session-card--selected' : ''}`}
                >
                  <div className="browser-page__row-between">
                    <button
                      type="button"
                      className="browser-page__session-select"
                      onClick={() => setSelectedSessionId(session.session_id)}
                    >
                      <span className="browser-page__title-strong">{session.session_name}</span>
                      <span className="browser-page__mono-small mono">{session.session_id}</span>
                    </button>
                    <span className="browser-page__pill mono">
                      {session.headless ? 'HEADLESS' : 'VISIBLE'}
                    </span>
                  </div>

                  <div className="browser-page__row-between">
                    <span className="browser-page__hint">
                      {session.status.toUpperCase()} · {session.page_count} tab(s)
                    </span>
                    <div className="browser-page__btn-group">
                      <button
                        type="button"
                        className="browser-page__btn"
                        disabled={isBusy}
                        onClick={() => {
                          setIsBusy(true);
                          void apiClient
                            .createBrowserPage(session.session_id)
                            .then(() => loadWorkspace())
                            .catch((err) => {
                              showToast({
                                title: 'Tab Error',
                                message: err instanceof ApiError ? err.message : 'Unable to open tab.',
                                variant: 'critical',
                              });
                            })
                            .finally(() => setIsBusy(false));
                        }}
                      >
                        + Tab
                      </button>
                      <button
                        type="button"
                        className="browser-page__btn browser-page__btn--danger"
                        disabled={isBusy}
                        onClick={() => setCloseSessionTarget(session)}
                      >
                        Close
                      </button>
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>

      {selectedSession && (
        <div className="browser-page__workspace-grid">
          <section className="browser-page__panel browser-page__main-column">
            <div className="browser-page__tabs-strip">
              {selectedSession.pages.map((page) => (
                <div
                  key={page.page_id}
                  className={`browser-page__tab-chip ${page.is_active ? 'browser-page__tab-chip--active' : ''}`}
                >
                  <button
                    type="button"
                    className="browser-page__tab-activate"
                    disabled={isBusy}
                    onClick={() => {
                      void apiClient
                        .activateBrowserPage(selectedSession.session_id, page.page_id)
                        .then(() => loadWorkspace())
                        .then(() => inspectActivePage(selectedSession.session_id, page.page_id))
                        .catch(() => {});
                    }}
                  >
                    <span className="mono">{page.page_id}</span>
                    <span className="browser-page__tab-title">{page.title || page.url}</span>
                  </button>
                  {selectedSession.pages.length > 1 && (
                    <button
                      type="button"
                      className="browser-page__tab-close"
                      disabled={isBusy}
                      aria-label={`Close ${page.page_id}`}
                      onClick={() => {
                        void apiClient
                          .closeBrowserPage(selectedSession.session_id, page.page_id)
                          .then(() => loadWorkspace())
                          .catch((err) => {
                            showToast({
                              title: 'Close Tab Failed',
                              message: err instanceof ApiError ? err.message : 'Unable to close tab.',
                              variant: 'critical',
                            });
                          });
                      }}
                    >
                      x
                    </button>
                  )}
                </div>
              ))}
            </div>

            <form
              className="browser-page__nav-bar"
              onSubmit={(e) => {
                e.preventDefault();
                void runBrowserTool(
                  'browser_navigate',
                  {
                    session_id: selectedSession.session_id,
                    page_id: selectedSession.active_page_id ?? undefined,
                    url: urlInput.trim(),
                  },
                  'Navigated Safely',
                );
              }}
            >
              <button
                type="button"
                className="browser-page__btn"
                disabled={isBusy}
                onClick={() =>
                  void runBrowserTool(
                    'browser_go_back',
                    {
                      session_id: selectedSession.session_id,
                      page_id: selectedSession.active_page_id ?? undefined,
                    },
                    'Navigated Back',
                  )
                }
              >
                Back
              </button>
              <button
                type="button"
                className="browser-page__btn"
                disabled={isBusy}
                onClick={() =>
                  void runBrowserTool(
                    'browser_go_forward',
                    {
                      session_id: selectedSession.session_id,
                      page_id: selectedSession.active_page_id ?? undefined,
                    },
                    'Navigated Forward',
                  )
                }
              >
                Forward
              </button>
              <button
                type="button"
                className="browser-page__btn"
                disabled={isBusy}
                onClick={() =>
                  void runBrowserTool(
                    'browser_reload',
                    {
                      session_id: selectedSession.session_id,
                      page_id: selectedSession.active_page_id ?? undefined,
                    },
                    'Reloaded Page',
                  )
                }
              >
                Reload
              </button>

              <input
                type="text"
                className="browser-page__input browser-page__url-input mono"
                value={urlInput}
                onChange={(e) => setUrlInput(e.target.value)}
                placeholder="https://example.com"
                aria-label="Destination URL"
              />
              <button type="submit" className="browser-page__btn browser-page__btn--primary" disabled={isBusy}>
                Go
              </button>
              <button
                type="button"
                className="browser-page__btn"
                disabled={isBusy}
                onClick={() =>
                  void inspectActivePage(selectedSession.session_id, selectedSession.active_page_id ?? undefined)
                }
              >
                Inspect
              </button>
              <button
                type="button"
                className="browser-page__btn"
                disabled={isBusy}
                onClick={() =>
                  void runBrowserTool(
                    'browser_screenshot',
                    {
                      session_id: selectedSession.session_id,
                      page_id: selectedSession.active_page_id ?? undefined,
                    },
                    'Screenshot Saved',
                    false,
                  )
                }
              >
                Screenshot
              </button>
            </form>

            {contentSnapshot && (
              <div className="browser-page__meta-strip">
                <div className="browser-page__col">
                  <strong>{contentSnapshot.title || '(Untitled Page)'}</strong>
                  <span className="browser-page__mono-small mono">{contentSnapshot.url}</span>
                </div>
                <span className="browser-page__pill mono">UNTRUSTED DATA</span>
              </div>
            )}

            {contentSnapshot && (
              <div className="browser-page__untrusted-banner" role="note">
                <strong className="mono">UNTRUSTED WEBPAGE CONTENT</strong> — Extracted text, headings,
                links, and forms are treated strictly as external data. Passwords and hidden fields are
                never exposed.
              </div>
            )}

            <div className="browser-page__subtabs" role="tablist">
              {(['text', 'headings', 'links', 'buttons', 'forms'] as InspectorTab[]).map((tab) => (
                <button
                  key={tab}
                  type="button"
                  role="tab"
                  aria-selected={activeTab === tab}
                  className={`browser-page__subtab ${activeTab === tab ? 'browser-page__subtab--active' : ''}`}
                  onClick={() => setActiveTab(tab)}
                >
                  {tab.toUpperCase()}
                </button>
              ))}
            </div>

            {!contentSnapshot ? (
              <p className="browser-page__empty">
                Navigate to a public URL or click <strong>Inspect</strong> to extract visible page metadata safely.
              </p>
            ) : (
              <div className="browser-page__inspector-body">
                {activeTab === 'text' && (
                  <pre className="browser-page__code-box mono">
                    {contentSnapshot.visible_text || '(No visible text content on page.)'}
                  </pre>
                )}

                {activeTab === 'headings' && (
                  <ul className="browser-page__list">
                    {contentSnapshot.headings.length === 0 ? (
                      <li className="browser-page__empty">No visible headings extracted.</li>
                    ) : (
                      contentSnapshot.headings.map((h, i) => (
                        <li key={`${h.level}-${i}`} className="browser-page__list-row">
                          <span className="browser-page__pill mono">{h.level}</span>
                          <span>{h.text}</span>
                        </li>
                      ))
                    )}
                  </ul>
                )}

                {activeTab === 'links' && (
                  <ul className="browser-page__list">
                    {contentSnapshot.links.length === 0 ? (
                      <li className="browser-page__empty">No visible links extracted.</li>
                    ) : (
                      contentSnapshot.links.map((link, i) => (
                        <li key={`${link.href}-${i}`} className="browser-page__list-row">
                          <div className="browser-page__col">
                            <strong>{link.text}</strong>
                            <span className="browser-page__mono-small mono">{link.href}</span>
                          </div>
                          {link.href.startsWith('http') && (
                            <button
                              type="button"
                              className="browser-page__btn"
                              onClick={() => setUrlInput(link.href)}
                            >
                              Stage URL
                            </button>
                          )}
                        </li>
                      ))
                    )}
                  </ul>
                )}

                {activeTab === 'buttons' && (
                  <ul className="browser-page__list">
                    {contentSnapshot.buttons.length === 0 ? (
                      <li className="browser-page__empty">No visible interactive buttons extracted.</li>
                    ) : (
                      contentSnapshot.buttons.map((btn, i) => (
                        <li key={`${btn.label}-${i}`} className="browser-page__list-row">
                          <div className="browser-page__col">
                            <strong>{btn.label}</strong>
                            <span className="browser-page__hint mono">
                              type={btn.type} · {btn.disabled ? 'DISABLED' : 'ENABLED'}
                            </span>
                          </div>
                          <div className="browser-page__btn-group">
                            {btn.requires_approval_to_click && (
                              <span className="browser-page__pill mono">APPROVAL REQUIRED</span>
                            )}
                            <button
                              type="button"
                              className="browser-page__btn"
                              onClick={() => {
                                setLocatorStrategy('role');
                                setLocatorValue('button');
                                setLocatorName(btn.label);
                                setMarkAsSubmit(btn.requires_approval_to_click);
                              }}
                            >
                              Target Locator
                            </button>
                          </div>
                        </li>
                      ))
                    )}
                  </ul>
                )}

                {activeTab === 'forms' && (
                  <div className="browser-page__list">
                    {contentSnapshot.forms.length === 0 ? (
                      <p className="browser-page__empty">No forms detected on active page.</p>
                    ) : (
                      contentSnapshot.forms.map((form) => (
                        <article key={form.form_id} className="browser-page__form-card">
                          <div className="browser-page__row-between">
                            <span className="mono">{form.form_id} ({form.method.toUpperCase()})</span>
                            <span className="browser-page__pill mono">SUBMIT REQUIRES APPROVAL</span>
                          </div>
                          <p className="browser-page__mono-small mono">{form.action || '(current URL)'}</p>
                          <div className="browser-page__list">
                            {form.fields.map((field, idx) => (
                              <div key={`${form.form_id}-${idx}`} className="browser-page__field-row">
                                <span className="mono">
                                  {field.label || field.placeholder || field.name || field.type} ({field.type})
                                </span>
                                {field.sensitive_blocked ? (
                                  <span className="browser-page__pill browser-page__pill--danger mono">
                                    SENSITIVE BLOCKED
                                  </span>
                                ) : (
                                  <button
                                    type="button"
                                    className="browser-page__btn"
                                    onClick={() => {
                                      if (field.label) {
                                        setLocatorStrategy('label');
                                        setLocatorValue(field.label);
                                        setLocatorName('');
                                      } else if (field.placeholder) {
                                        setLocatorStrategy('placeholder');
                                        setLocatorValue(field.placeholder);
                                        setLocatorName('');
                                      } else if (field.name) {
                                        setLocatorStrategy('css');
                                        setLocatorValue(`[name="${field.name}"]`);
                                        setLocatorName('');
                                      }
                                    }}
                                  >
                                    Target Field
                                  </button>
                                )}
                              </div>
                            ))}
                          </div>
                        </article>
                      ))
                    )}
                  </div>
                )}
              </div>
            )}

            <section className="browser-page__interaction-box" aria-label="Controlled interactions">
              <h3>Controlled Element Interaction & Approval-Gated Download</h3>
              <div className="browser-page__interaction-grid">
                <select
                  className="browser-page__input"
                  value={locatorStrategy}
                  onChange={(e) => setLocatorStrategy(e.target.value as BrowserLocatorStrategy)}
                  aria-label="Locator strategy"
                >
                  <option value="role">role (recommended)</option>
                  <option value="label">label</option>
                  <option value="placeholder">placeholder</option>
                  <option value="text">text</option>
                  <option value="testid">testid</option>
                  <option value="css">css</option>
                </select>
                <input
                  type="text"
                  className="browser-page__input mono"
                  value={locatorValue}
                  onChange={(e) => setLocatorValue(e.target.value)}
                  placeholder="Locator value (e.g. button, textbox)"
                  aria-label="Locator value"
                />
                <input
                  type="text"
                  className="browser-page__input"
                  value={locatorName}
                  onChange={(e) => setLocatorName(e.target.value)}
                  placeholder="Accessible name (optional)"
                  aria-label="Accessible name"
                />
              </div>

              <div className="browser-page__interaction-actions">
                <input
                  type="text"
                  className="browser-page__input browser-page__fill-input"
                  value={fillValue}
                  onChange={(e) => setFillValue(e.target.value)}
                  placeholder="Non-sensitive input text to fill"
                  aria-label="Text to fill"
                />
                <button
                  type="button"
                  className="browser-page__btn"
                  disabled={isBusy || !locatorValue.trim()}
                  onClick={() =>
                    void runBrowserTool(
                      'browser_fill',
                      {
                        session_id: selectedSession.session_id,
                        page_id: selectedSession.active_page_id ?? undefined,
                        locator: buildLocatorSpec(),
                        value: fillValue,
                      },
                      'Filled Field',
                    )
                  }
                >
                  Fill Field
                </button>
                <label className="browser-page__checkbox-label">
                  <input
                    type="checkbox"
                    checked={markAsSubmit}
                    onChange={(e) => setMarkAsSubmit(e.target.checked)}
                  />
                  <span>Submit / sensitive action</span>
                </label>
                <button
                  type="button"
                  className="browser-page__btn browser-page__btn--primary"
                  disabled={isBusy || !locatorValue.trim()}
                  onClick={() =>
                    void runBrowserTool(
                      'browser_click',
                      {
                        session_id: selectedSession.session_id,
                        page_id: selectedSession.active_page_id ?? undefined,
                        locator: buildLocatorSpec(),
                        submit: markAsSubmit,
                      },
                      'Clicked Element',
                    )
                  }
                >
                  Click Element
                </button>
              </div>

              <div className="browser-page__interaction-actions">
                <button
                  type="button"
                  className="browser-page__btn"
                  disabled={isBusy || !locatorValue.trim() || !fillValue.trim()}
                  onClick={() =>
                    void runBrowserTool(
                      'browser_select_option',
                      {
                        session_id: selectedSession.session_id,
                        page_id: selectedSession.active_page_id ?? undefined,
                        locator: buildLocatorSpec(),
                        value: fillValue.trim(),
                      },
                      'Selected Option',
                    )
                  }
                >
                  Select Option
                </button>
                <button
                  type="button"
                  className="browser-page__btn"
                  disabled={isBusy || !locatorValue.trim()}
                  onClick={() =>
                    void runBrowserTool(
                      'browser_check',
                      {
                        session_id: selectedSession.session_id,
                        page_id: selectedSession.active_page_id ?? undefined,
                        locator: buildLocatorSpec(),
                      },
                      'Checked Control',
                    )
                  }
                >
                  Check
                </button>
                <button
                  type="button"
                  className="browser-page__btn"
                  disabled={isBusy || !locatorValue.trim()}
                  onClick={() =>
                    void runBrowserTool(
                      'browser_uncheck',
                      {
                        session_id: selectedSession.session_id,
                        page_id: selectedSession.active_page_id ?? undefined,
                        locator: buildLocatorSpec(),
                      },
                      'Unchecked Control',
                    )
                  }
                >
                  Uncheck
                </button>
                <select
                  className="browser-page__input"
                  value={selectedKey}
                  onChange={(e) => setSelectedKey(e.target.value)}
                  aria-label="Keyboard key"
                >
                  {['Enter', 'Tab', 'Escape', 'Space', 'ArrowDown', 'ArrowUp', 'PageDown', 'PageUp'].map(
                    (k) => (
                      <option key={k} value={k}>
                        Key: {k}
                      </option>
                    ),
                  )}
                </select>
                <button
                  type="button"
                  className="browser-page__btn"
                  disabled={isBusy}
                  onClick={() =>
                    void runBrowserTool(
                      'browser_press_key',
                      {
                        session_id: selectedSession.session_id,
                        page_id: selectedSession.active_page_id ?? undefined,
                        key: selectedKey,
                        ...(locatorValue.trim() ? { locator: buildLocatorSpec() } : {}),
                        submit: markAsSubmit,
                      },
                      `Pressed ${selectedKey}`,
                    )
                  }
                >
                  Press Key
                </button>
                <button
                  type="button"
                  className="browser-page__btn"
                  disabled={isBusy}
                  onClick={() =>
                    void runBrowserTool(
                      'browser_scroll',
                      {
                        session_id: selectedSession.session_id,
                        page_id: selectedSession.active_page_id ?? undefined,
                        direction: 'down',
                        amount: 450,
                      },
                      'Scrolled Down',
                      false,
                    )
                  }
                >
                  Scroll Down
                </button>
                <button
                  type="button"
                  className="browser-page__btn"
                  disabled={isBusy}
                  onClick={() =>
                    void runBrowserTool(
                      'browser_scroll',
                      {
                        session_id: selectedSession.session_id,
                        page_id: selectedSession.active_page_id ?? undefined,
                        direction: 'up',
                        amount: 450,
                      },
                      'Scrolled Up',
                      false,
                    )
                  }
                >
                  Scroll Up
                </button>
              </div>

              <div className="browser-page__interaction-actions">
                <input
                  type="text"
                  className="browser-page__input browser-page__fill-input mono"
                  value={downloadUrlInput}
                  onChange={(e) => setDownloadUrlInput(e.target.value)}
                  placeholder="Download URL (or leave blank to click targeted link)"
                  aria-label="Download URL"
                />
                <button
                  type="button"
                  className="browser-page__btn"
                  disabled={isBusy || (!downloadUrlInput.trim() && !locatorValue.trim())}
                  onClick={() =>
                    void runBrowserTool(
                      'browser_download',
                      {
                        session_id: selectedSession.session_id,
                        page_id: selectedSession.active_page_id ?? undefined,
                        ...(downloadUrlInput.trim()
                          ? { url: downloadUrlInput.trim() }
                          : { locator: buildLocatorSpec() }),
                      },
                      'Download Complete',
                      false,
                    )
                  }
                >
                  Request Safe Download
                </button>
              </div>
            </section>
          </section>

          <aside className="browser-page__side-column">
            <section className="browser-page__panel">
              <h3>Screenshots ({artifacts.screenshots.length})</h3>
              {artifacts.screenshots.length === 0 ? (
                <p className="browser-page__empty">No captured screenshots yet.</p>
              ) : (
                <div className="browser-page__gallery">
                  {artifacts.screenshots.slice(0, 6).map((shot) => (
                    <figure key={shot.filename} className="browser-page__shot-card">
                      <img
                        src={apiClient.resolveBrowserArtifactUrl(shot.artifact_url)}
                        alt={shot.filename}
                        className="browser-page__shot-img"
                      />
                      <figcaption className="browser-page__mono-small mono">
                        {shot.filename} ({Math.round(shot.size_bytes / 1024)} KB)
                      </figcaption>
                    </figure>
                  ))}
                </div>
              )}
            </section>

            <section className="browser-page__panel">
              <h3>Approved Downloads ({artifacts.downloads.length})</h3>
              {artifacts.downloads.length === 0 ? (
                <p className="browser-page__empty">No approved downloads recorded.</p>
              ) : (
                <ul className="browser-page__list">
                  {artifacts.downloads.slice(0, 8).map((dl) => (
                    <li key={dl.filename} className="browser-page__list-row">
                      <div className="browser-page__col">
                        <span className="mono">{dl.filename}</span>
                        <span className="browser-page__hint mono">{dl.size_bytes} bytes</span>
                      </div>
                      <a
                        href={apiClient.resolveBrowserArtifactUrl(dl.artifact_url)}
                        download={dl.filename}
                        className="browser-page__btn"
                      >
                        Save
                      </a>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="browser-page__panel">
              <h3>Live Browser Activity</h3>
              {activityFeed.length === 0 ? (
                <p className="browser-page__empty">Listening for real-time browser.* WebSocket events.</p>
              ) : (
                <ul className="browser-page__list">
                  {activityFeed.slice(0, 8).map((item) => (
                    <li key={item.id} className="browser-page__activity-row">
                      <span className="mono">{item.eventType}</span>
                      <span className="browser-page__mono-small mono">{item.summary}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </aside>
        </div>
      )}

      <ConfirmDialog
        open={closeSessionTarget !== null}
        title="Close Managed Browser Session"
        description={
          closeSessionTarget
            ? `Close Chromium session '${closeSessionTarget.session_name}' and discard its non-persistent browsing state?`
            : ''
        }
        confirmLabel="Close Session"
        variant="danger"
        isSubmitting={isBusy}
        onConfirm={() => void handleCloseSession()}
        onCancel={() => setCloseSessionTarget(null)}
      />

      <ApprovalDialog
        approval={pendingApproval?.approval ?? null}
        isSubmitting={isApprovalSubmitting}
        onApprove={(id) => void handleApproveBrowserAction(id)}
        onReject={(id, reason) => void handleRejectBrowserAction(id, reason)}
        onClose={() => setPendingApproval(null)}
      />
    </div>
  );
}
