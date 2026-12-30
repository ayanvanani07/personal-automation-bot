import { useCallback, useEffect, useMemo, useState } from 'react';

import { ApprovalDialog } from '@/components/ApprovalDialog/ApprovalDialog';
import { ConfirmDialog } from '@/components/ConfirmDialog/ConfirmDialog';
import { EmptyState } from '@/components/UI/EmptyState';
import { ErrorState } from '@/components/UI/ErrorState';
import { SearchBar } from '@/components/UI/SearchBar';
import { PageSkeleton } from '@/components/UI/Skeleton';
import { useToast } from '@/hooks/useToast';
import { apiClient } from '@/services/api/api-client';
import { ApiError } from '@/services/api/api-errors';
import { websocketClient } from '@/services/websocket/websocket-client';
import type {
  ApprovalItem,
  RiskLevel,
  ToolCategory,
  ToolExecuteResponse,
  ToolItem,
} from '@/types/api';

import './Tools.css';

const SAMPLE_PAYLOADS: Record<string, string> = {
  system_info: JSON.stringify({}, null, 2),
  file_list: JSON.stringify({ path: '.' }, null, 2),
  file_read: JSON.stringify({ path: 'README.md', max_lines: 25 }, null, 2),
  file_search: JSON.stringify({ path: '.', query: 'README' }, null, 2),
  file_write: JSON.stringify(
    { path: 'notes/phase3-check.txt', content: 'Verified', overwrite: true },
    null,
    2,
  ),
  windows_list_apps: JSON.stringify({ refresh: false }, null, 2),
  windows_list_windows: JSON.stringify({ visible_only: true }, null, 2),
  browser_list_sessions: JSON.stringify({}, null, 2),
  gmail_list_messages: JSON.stringify({ max_results: 5, unread_only: false }, null, 2),
  calendar_list_events: JSON.stringify({ calendar_id: 'primary', max_results: 5 }, null, 2),
  github_list_repositories: JSON.stringify({ per_page: 5 }, null, 2),
};

function defaultPayloadFor(toolName: string): string {
  return SAMPLE_PAYLOADS[toolName] ?? JSON.stringify({}, null, 2);
}

export function Tools() {
  const { showToast } = useToast();
  const [tools, setTools] = useState<ToolItem[]>([]);
  const [selectedName, setSelectedName] = useState<string>('');
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [categoryFilter, setCategoryFilter] = useState<'all' | ToolCategory>('all');
  const [riskFilter, setRiskFilter] = useState<'all' | RiskLevel>('all');
  const [enabledFilter, setEnabledFilter] = useState<'all' | 'enabled' | 'disabled'>('all');

  const [payloadText, setPayloadText] = useState<string>('{}');
  const [dryRun, setDryRun] = useState<boolean>(true);
  const [showSchema, setShowSchema] = useState<boolean>(false);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [isRunning, setIsRunning] = useState<boolean>(false);
  const [lastResult, setLastResult] = useState<ToolExecuteResponse | null>(null);

  const [confirmToggleTool, setConfirmToggleTool] = useState<ToolItem | null>(null);
  const [pendingApproval, setPendingApproval] = useState<{
    approval: ApprovalItem;
    toolName: string;
    parameters: Record<string, unknown>;
  } | null>(null);
  const [isApprovalSubmitting, setIsApprovalSubmitting] = useState(false);

  const loadTools = useCallback(async () => {
    setLoadError(null);
    try {
      const response = await apiClient.listTools(100, 0);
      setTools(response.items);
      if (response.items.length > 0 && !selectedName) {
        const first = response.items[0];
        setSelectedName(first.name);
        setPayloadText(defaultPayloadFor(first.name));
      }
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Unable to fetch tools.';
      setLoadError(message);
      showToast({ title: 'Tools Load Failed', message, variant: 'critical' });
    } finally {
      setIsLoading(false);
    }
  }, [selectedName, showToast]);

  useEffect(() => {
    void loadTools();
  }, [loadTools]);

  useEffect(() => {
    return websocketClient.subscribe((event) => {
      if (event.event_type === 'tool.updated' || event.event_type === 'tool.executed') {
        void loadTools();
      }
    });
  }, [loadTools]);

  const categories = useMemo(
    () => Array.from(new Set(tools.map((t) => t.category))).sort(),
    [tools],
  );

  const filteredTools = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return tools.filter((tool) => {
      if (categoryFilter !== 'all' && tool.category !== categoryFilter) return false;
      if (riskFilter !== 'all' && tool.default_risk !== riskFilter) return false;
      if (enabledFilter === 'enabled' && !tool.enabled) return false;
      if (enabledFilter === 'disabled' && tool.enabled) return false;
      if (!q) return true;
      return (
        tool.name.toLowerCase().includes(q) ||
        (tool.description ?? '').toLowerCase().includes(q) ||
        tool.category.toLowerCase().includes(q)
      );
    });
  }, [tools, searchQuery, categoryFilter, riskFilter, enabledFilter]);

  const selectedTool = useMemo(
    () => tools.find((tool) => tool.name === selectedName) ?? filteredTools[0] ?? null,
    [tools, filteredTools, selectedName],
  );

  const selectTool = (tool: ToolItem) => {
    setSelectedName(tool.name);
    setPayloadText(defaultPayloadFor(tool.name));
    setLastResult(null);
  };

  const handleToggleTool = async (tool: ToolItem) => {
    try {
      const updated = await apiClient.updateTool(tool.name, { enabled: !tool.enabled });
      setTools((prev) => prev.map((t) => (t.name === updated.name ? updated : t)));
      showToast({
        title: `Tool ${updated.enabled ? 'Enabled' : 'Disabled'}`,
        message: `${updated.name} updated.`,
        variant: 'default',
      });
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Unable to update tool.';
      showToast({ title: 'Update Failed', message, variant: 'critical' });
    } finally {
      setConfirmToggleTool(null);
    }
  };

  const handleRunTool = async (approvalId?: string) => {
    if (!selectedTool) return;
    let parsedParams: Record<string, unknown>;
    try {
      const raw = JSON.parse(payloadText);
      if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
        throw new Error('Parameters must be a JSON object.');
      }
      parsedParams = raw as Record<string, unknown>;
    } catch (error) {
      showToast({
        title: 'Invalid Parameters JSON',
        message: error instanceof Error ? error.message : 'Parse error.',
        variant: 'critical',
      });
      return;
    }

    setIsRunning(true);
    try {
      const result = await apiClient.executeTool(selectedTool.name, {
        parameters: parsedParams,
        dry_run: dryRun,
        approval_id: approvalId ?? null,
      });
      setLastResult(result);

      if (result.status === 'awaiting_approval' && result.approval_id) {
        const approval = await apiClient.getApproval(result.approval_id);
        setPendingApproval({
          approval,
          toolName: selectedTool.name,
          parameters: parsedParams,
        });
      } else {
        showToast({
          title: 'Tool Executed',
          message: result.message,
          variant: 'default',
        });
      }
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Tool execution blocked or failed.';
      showToast({ title: 'Execution Blocked', message, variant: 'critical' });
    } finally {
      setIsRunning(false);
    }
  };

  const handleApproveAndReplay = async (approvalId: string) => {
    if (!pendingApproval || isApprovalSubmitting) return;
    setIsApprovalSubmitting(true);
    try {
      await apiClient.approveRequest(approvalId);
      const { toolName, parameters } = pendingApproval;
      setPendingApproval(null);
      const replay = await apiClient.executeTool(toolName, {
        parameters,
        dry_run: dryRun,
        approval_id: approvalId,
      });
      setLastResult(replay);
      showToast({ title: 'Approved & Executed', message: replay.message, variant: 'default' });
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Approval execution failed.';
      showToast({ title: 'Approval Failed', message, variant: 'critical' });
    } finally {
      setIsApprovalSubmitting(false);
    }
  };

  const handleReject = async (approvalId: string, reason?: string) => {
    if (isApprovalSubmitting) return;
    setIsApprovalSubmitting(true);
    try {
      await apiClient.rejectRequest(approvalId, reason);
      setPendingApproval(null);
      showToast({
        title: 'Execution Rejected',
        message: 'Pending approval denied.',
        variant: 'critical',
      });
    } finally {
      setIsApprovalSubmitting(false);
    }
  };

  if (isLoading && tools.length === 0) {
    return <PageSkeleton split />;
  }

  const needsApprovalNotice = Boolean(
    selectedTool &&
      (selectedTool.requires_approval_by_default ||
        selectedTool.default_risk === 'high' ||
        selectedTool.default_risk === 'critical'),
  );

  return (
    <div className="tools-page">
      <div className="tools-page__toolbar">
        <SearchBar
          value={searchQuery}
          onChange={setSearchQuery}
          placeholder="Search tools by name, capability, or category..."
          ariaLabel="Search tools"
        />

        <div className="tools-page__filters">
          <select
            aria-label="Filter by risk level"
            className="tools-page__select"
            value={riskFilter}
            onChange={(e) => setRiskFilter(e.target.value as 'all' | RiskLevel)}
          >
            <option value="all">All Risk Levels</option>
            <option value="low">Low Risk</option>
            <option value="medium">Medium Risk</option>
            <option value="high">High Risk</option>
            <option value="critical">Critical Risk</option>
          </select>

          <select
            aria-label="Filter by availability"
            className="tools-page__select"
            value={enabledFilter}
            onChange={(e) => setEnabledFilter(e.target.value as 'all' | 'enabled' | 'disabled')}
          >
            <option value="all">All States ({tools.length})</option>
            <option value="enabled">Enabled Only</option>
            <option value="disabled">Disabled Only</option>
          </select>
        </div>
      </div>

      <div className="ui-tabs tools-page__cat-tabs" role="tablist" aria-label="Tool categories">
        <button
          type="button"
          className={`ui-tab ${categoryFilter === 'all' ? 'ui-tab--active' : ''}`}
          onClick={() => setCategoryFilter('all')}
        >
          All ({tools.length})
        </button>
        {categories.map((cat) => (
          <button
            key={cat}
            type="button"
            className={`ui-tab ${categoryFilter === cat ? 'ui-tab--active' : ''}`}
            onClick={() => setCategoryFilter(cat)}
          >
            {cat.replace(/_/g, ' ')}
          </button>
        ))}
      </div>

      {loadError && (
        <ErrorState
          title="Tool Registry Unavailable"
          message={loadError}
          retryLabel="Reload Registry"
          onRetry={() => void loadTools()}
        />
      )}

      <div className="tools-page__split">
        <section className="tools-page__table-panel" aria-label="Registered tools">
          {filteredTools.length === 0 ? (
            <EmptyState
              title="No Matching Registered Tools"
              description="Adjust your search query or category filter to inspect registered capabilities."
              actionLabel={searchQuery || categoryFilter !== 'all' ? 'Reset Filters' : undefined}
              onAction={() => {
                setSearchQuery('');
                setCategoryFilter('all');
                setRiskFilter('all');
                setEnabledFilter('all');
              }}
            />
          ) : (
            <div className="ui-table-wrap">
              <table className="ui-table">
                <thead>
                  <tr>
                    <th>Tool &amp; Description</th>
                    <th>Category</th>
                    <th>Risk</th>
                    <th>Policy</th>
                    <th>State</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredTools.map((tool) => {
                    const selected = tool.name === selectedTool?.name;
                    const isHighRisk =
                      tool.default_risk === 'high' || tool.default_risk === 'critical';
                    return (
                      <tr
                        key={tool.id}
                        className={`ui-table__row--clickable ${
                          selected ? 'ui-table__row--selected' : ''
                        }`}
                        onClick={() => selectTool(tool)}
                      >
                        <td>
                          <button
                            type="button"
                            className="tools-page__tool-btn mono"
                            onClick={(e) => {
                              e.stopPropagation();
                              selectTool(tool);
                            }}
                          >
                            {tool.name}
                          </button>
                          <span
                            className="tools-page__tool-sub"
                            title={tool.description ?? undefined}
                          >
                            {tool.description ?? 'Registered automation capability'}
                          </span>
                        </td>
                        <td className="mono">{tool.category}</td>
                        <td>
                          <span
                            className={`tools-page__pill mono ${
                              isHighRisk ? 'tools-page__pill--critical' : ''
                            }`}
                          >
                            {tool.default_risk.toUpperCase()}
                          </span>
                        </td>
                        <td className="mono">
                          {tool.requires_approval_by_default ? 'Approval' : 'Policy'}
                        </td>
                        <td>
                          <button
                            type="button"
                            className="ui-btn"
                            onClick={(e) => {
                              e.stopPropagation();
                              setConfirmToggleTool(tool);
                            }}
                          >
                            {tool.enabled ? 'Enabled' : 'Disabled'}
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="tools-page__runner" aria-label="Safe tool test runner">
          {!selectedTool ? (
            <EmptyState
              title="Select a Tool"
              description="Choose any registered tool from the registry table to inspect parameters and run a controlled test."
            />
          ) : (
            <>
              <div className="tools-page__runner-header">
                <div>
                  <h2 className="mono">{selectedTool.name}</h2>
                  <p className="tools-page__desc">
                    {selectedTool.description ?? 'Execute via PermissionManager & ToolRegistry'}
                  </p>
                </div>
                <label className="tools-page__dryrun">
                  <input
                    type="checkbox"
                    checked={dryRun}
                    onChange={(e) => setDryRun(e.target.checked)}
                  />
                  <span>Dry Run</span>
                </label>
              </div>

              <div
                className={`tools-page__notice ${
                  needsApprovalNotice ? 'tools-page__notice--critical' : ''
                }`}
              >
                {needsApprovalNotice
                  ? 'Approval Policy Notice: Live execution pauses for explicit human approval before ToolRegistry.execute_authorized() runs.'
                  : 'Standard Policy: Evaluated deterministically by PolicyEngine & PermissionManager before execution.'}
              </div>

              <div className="tools-page__runner-actions">
                <button
                  type="button"
                  className="ui-btn"
                  onClick={() => setShowSchema((prev) => !prev)}
                >
                  {showSchema ? 'Hide Parameter Schema' : 'Inspect Parameter Schema'}
                </button>
                <button
                  type="button"
                  className="ui-btn"
                  onClick={() => setPayloadText(defaultPayloadFor(selectedTool.name))}
                >
                  Load Sample Payload
                </button>
              </div>

              {showSchema && (
                <pre className="tools-page__pre mono">
                  {JSON.stringify(selectedTool.parameters_schema, null, 2)}
                </pre>
              )}

              <div className="tools-page__field">
                <label className="tools-page__label" htmlFor="tool-params-input">
                  JSON Parameters
                </label>
                <textarea
                  id="tool-params-input"
                  className="tools-page__textarea mono"
                  rows={7}
                  value={payloadText}
                  onChange={(e) => setPayloadText(e.target.value)}
                />
              </div>

              <div className="tools-page__runner-actions">
                <span className="tools-page__category mono">
                  Risk: {selectedTool.default_risk.toUpperCase()} ·{' '}
                  {selectedTool.enabled ? 'ENABLED' : 'DISABLED'}
                </span>
                <button
                  type="button"
                  className="ui-btn ui-btn--md ui-btn--primary"
                  disabled={isRunning || !selectedTool.enabled}
                  onClick={() => void handleRunTool()}
                >
                  {isRunning ? 'Evaluating...' : 'Execute Tool'}
                </button>
              </div>

              {lastResult && (
                <div className="tools-page__output">
                  <div className="tools-page__output-header">
                    <span className="tools-page__label">Latest Execution Result</span>
                    <span className="tools-page__pill mono">{lastResult.status}</span>
                  </div>
                  <pre className="tools-page__pre mono">{JSON.stringify(lastResult, null, 2)}</pre>
                </div>
              )}
            </>
          )}
        </section>
      </div>

      <ConfirmDialog
        open={confirmToggleTool !== null}
        title={confirmToggleTool?.enabled ? 'Disable Tool' : 'Enable Tool'}
        description={
          confirmToggleTool
            ? `${confirmToggleTool.enabled ? 'Disable' : 'Enable'} tool '${confirmToggleTool.name}' in the registry?`
            : ''
        }
        confirmLabel={confirmToggleTool?.enabled ? 'Disable Tool' : 'Enable Tool'}
        variant={confirmToggleTool?.enabled ? 'danger' : 'default'}
        onConfirm={() => {
          if (confirmToggleTool) {
            void handleToggleTool(confirmToggleTool);
          }
        }}
        onCancel={() => setConfirmToggleTool(null)}
      />

      <ApprovalDialog
        approval={pendingApproval?.approval ?? null}
        isSubmitting={isApprovalSubmitting}
        onApprove={(id) => void handleApproveAndReplay(id)}
        onReject={(id, reason) => void handleReject(id, reason)}
        onClose={() => setPendingApproval(null)}
      />
    </div>
  );
}
