import { useCallback, useEffect, useState } from 'react';

import { ApprovalDialog } from '@/components/ApprovalDialog/ApprovalDialog';
import { ConfirmDialog } from '@/components/ConfirmDialog/ConfirmDialog';
import { LoadingScreen } from '@/components/LoadingScreen/LoadingScreen';
import { useToast } from '@/hooks/useToast';
import { apiClient } from '@/services/api/api-client';
import { ApiError } from '@/services/api/api-errors';
import type { ApprovalItem, ToolExecuteResponse, ToolItem } from '@/types/api';

import './Tools.css';

const DEFAULT_SAMPLE_PARAMS: Record<string, Record<string, unknown>> = {
  system_info: {},
  resource_monitor: {},
  directory_manager: { action: 'list', path: '.' },
  file_search: { directory: '.', pattern: '*', max_results: 20 },
  file_reader: { path: 'logs/backend.log', max_bytes: 4096 },
  file_writer: { path: 'artifacts/reports/sample.txt', content: 'Test note', mode: 'create' },
  file_manager: { action: 'stat', source: 'logs/backend.log' },
  filesystem_inspector: { action: 'stats', path: '.' },
  filesystem_organizer: { directory: 'artifacts/downloads', collision_policy: 'rename' },
  process_manager: { action: 'list', limit: 10 },
  windows_apps: { action: 'list' },
  windows_windows: { action: 'list' },
  windows_input: { action: 'press_key', hwnd: 1, key: 'enter' },
  browser_list_sessions: {},
  browser_create_session: { session_name: 'Managed Research Session' },
  browser_navigate: { session_id: '00000000-0000-0000-0000-000000000000', url: 'https://example.com' },
  browser_get_page_info: { session_id: '00000000-0000-0000-0000-000000000000' },
  browser_screenshot: { session_id: '00000000-0000-0000-0000-000000000000', full_page: false },
};

export function Tools() {
  const { showToast } = useToast();
  const [tools, setTools] = useState<ToolItem[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [selectedTool, setSelectedTool] = useState<ToolItem | null>(null);
  const [paramsText, setParamsText] = useState('{}');
  const [dryRun, setDryRun] = useState(false);
  const [isRunning, setIsRunning] = useState(false);
  const [executionOutput, setExecutionOutput] = useState<ToolExecuteResponse | null>(null);
  const [disableTarget, setDisableTarget] = useState<ToolItem | null>(null);
  const [pendingApproval, setPendingApproval] = useState<ApprovalItem | null>(null);
  const [lastSubmittedParams, setLastSubmittedParams] = useState<Record<string, unknown>>({});

  const loadTools = useCallback(async () => {
    try {
      const response = await apiClient.listTools(100, 0);
      setTools(response.items);
      setSelectedTool((prev) => {
        if (prev) {
          return response.items.find((t) => t.name === prev.name) ?? response.items[0] ?? null;
        }
        const initial = response.items[0] ?? null;
        if (initial) {
          setParamsText(JSON.stringify(DEFAULT_SAMPLE_PARAMS[initial.name] ?? {}, null, 2));
        }
        return initial;
      });
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed to load tool registry.';
      showToast({ title: 'Tools Load Failed', message, variant: 'critical' });
    } finally {
      setIsLoading(false);
    }
  }, [showToast]);

  useEffect(() => {
    void loadTools();
  }, [loadTools]);

  const handleSelectTool = (tool: ToolItem) => {
    setSelectedTool(tool);
    setExecutionOutput(null);
    setParamsText(JSON.stringify(DEFAULT_SAMPLE_PARAMS[tool.name] ?? {}, null, 2));
  };

  const applyToolToggle = async (tool: ToolItem, enabled: boolean) => {
    try {
      await apiClient.updateTool(tool.name, { enabled });
      showToast({
        title: enabled ? 'Tool Enabled' : 'Tool Disabled',
        message: `${tool.name} is now ${enabled ? 'enabled' : 'disabled'}.`,
        variant: 'default',
      });
      await loadTools();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed to update tool.';
      showToast({ title: 'Update Failed', message, variant: 'critical' });
    } finally {
      setDisableTarget(null);
    }
  };

  const runTool = async (approvalId?: string) => {
    if (!selectedTool) {
      return;
    }
    let parsedParams: Record<string, unknown>;
    try {
      parsedParams = JSON.parse(paramsText) as Record<string, unknown>;
    } catch {
      showToast({
        title: 'Invalid Parameters JSON',
        message: 'Provide a valid JSON object before running a tool.',
        variant: 'critical',
      });
      return;
    }

    setIsRunning(true);
    setLastSubmittedParams(parsedParams);
    try {
      const response = await apiClient.executeTool(selectedTool.name, {
        parameters: parsedParams,
        approval_id: approvalId ?? null,
        dry_run: dryRun,
      });
      setExecutionOutput(response);

      if (response.status === 'awaiting_approval' && response.approval_id) {
        const created = await apiClient.getApproval(response.approval_id);
        setPendingApproval(created);
        showToast({
          title: 'Approval Required',
          message: response.message,
          variant: 'default',
        });
      } else {
        showToast({
          title: 'Tool Executed',
          message: response.message,
          variant: 'default',
        });
      }
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Tool execution failed.';
      showToast({ title: 'Execution Blocked', message, variant: 'critical' });
    } finally {
      setIsRunning(false);
    }
  };

  const handleDialogApprove = async (approvalId: string) => {
    if (!selectedTool) {
      return;
    }
    try {
      await apiClient.approveRequest(approvalId);
      setPendingApproval(null);
      const retry = await apiClient.executeTool(selectedTool.name, {
        parameters: lastSubmittedParams,
        approval_id: approvalId,
        dry_run: dryRun,
      });
      setExecutionOutput(retry);
      showToast({
        title: 'Approved & Executed',
        message: retry.message,
        variant: 'default',
      });
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed after approval.';
      showToast({ title: 'Execution Failed', message, variant: 'critical' });
    }
  };

  const handleDialogReject = async (approvalId: string, reason?: string) => {
    try {
      await apiClient.rejectRequest(approvalId, reason);
      setPendingApproval(null);
      showToast({
        title: 'Operation Rejected',
        message: reason || 'Tool execution request was rejected.',
        variant: 'critical',
      });
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Rejection failed.';
      showToast({ title: 'Rejection Failed', message, variant: 'critical' });
    }
  };

  if (isLoading) {
    return <LoadingScreen message="Loading registered tools..." />;
  }

  return (
    <div className="tools-page">
      <section className="tools-page__list" aria-label="Registered tools">
        {tools.map((tool) => {
          const isSelected = selectedTool?.name === tool.name;
          return (
            <article
              key={tool.id}
              className={`tools-page__card ${isSelected ? 'tools-page__card--selected' : ''}`}
            >
              <button
                type="button"
                className="tools-page__card-select"
                onClick={() => handleSelectTool(tool)}
              >
                <div className="tools-page__card-header">
                  <span className="tools-page__name mono">{tool.name}</span>
                  <span className="tools-page__pill mono">{tool.default_risk.toUpperCase()}</span>
                </div>
                <p className="tools-page__desc">{tool.description}</p>
                <span className="tools-page__category mono">{tool.category}</span>
              </button>

              <div className="tools-page__card-footer">
                <span className="tools-page__state mono">
                  {tool.enabled ? 'ENABLED' : 'DISABLED'}
                </span>
                <button
                  type="button"
                  className="tools-page__toggle-btn"
                  onClick={() => {
                    if (tool.enabled) {
                      setDisableTarget(tool);
                    } else {
                      void applyToolToggle(tool, true);
                    }
                  }}
                >
                  {tool.enabled ? 'Disable' : 'Enable'}
                </button>
              </div>
            </article>
          );
        })}
      </section>

      <section className="tools-page__runner" aria-label="Safe tool runner">
        {selectedTool ? (
          <>
            <div className="tools-page__runner-header">
              <div>
                <h2 className="mono">{selectedTool.name}</h2>
                <p className="tools-page__desc">{selectedTool.description}</p>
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

            <div className="tools-page__field">
              <label htmlFor="tool-params-json" className="tools-page__label">
                Parameters (JSON)
              </label>
              <textarea
                id="tool-params-json"
                className="tools-page__textarea mono"
                rows={7}
                value={paramsText}
                onChange={(e) => setParamsText(e.target.value)}
              />
            </div>

            <div className="tools-page__runner-actions">
              <button
                type="button"
                className="tools-page__run-btn"
                disabled={isRunning || !selectedTool.enabled}
                onClick={() => void runTool()}
              >
                {isRunning ? 'Executing...' : 'Execute Tool'}
              </button>
            </div>

            {executionOutput && (
              <div className="tools-page__output">
                <div className="tools-page__output-header">
                  <span className="tools-page__label">
                    Result ({executionOutput.status}) — Policy: {executionOutput.policy_decision}
                  </span>
                  <span className="tools-page__pill mono">
                    {executionOutput.risk_level.toUpperCase()}
                  </span>
                </div>
                <pre className="tools-page__pre mono">
                  {JSON.stringify(executionOutput, null, 2)}
                </pre>
              </div>
            )}
          </>
        ) : (
          <p className="tools-page__desc">Select a tool to inspect or test it.</p>
        )}
      </section>

      <ConfirmDialog
        open={disableTarget !== null}
        title={`Disable '${disableTarget?.name ?? ''}'?`}
        description="Disabling this tool causes the security policy engine to deny execution until re-enabled."
        confirmLabel="Disable Tool"
        variant="danger"
        onConfirm={() => {
          if (disableTarget) {
            void applyToolToggle(disableTarget, false);
          }
        }}
        onCancel={() => setDisableTarget(null)}
      />

      <ApprovalDialog
        approval={pendingApproval}
        onApprove={(id) => void handleDialogApprove(id)}
        onReject={(id, reason) => void handleDialogReject(id, reason)}
        onClose={() => setPendingApproval(null)}
      />
    </div>
  );
}
