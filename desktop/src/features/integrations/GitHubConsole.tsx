import { useCallback, useEffect, useState } from 'react';

import { ApprovalDialog } from '@/components/ApprovalDialog/ApprovalDialog';
import { EmptyState } from '@/components/UI/EmptyState';
import { ErrorState } from '@/components/UI/ErrorState';
import { SearchBar } from '@/components/UI/SearchBar';
import { useToast } from '@/hooks/useToast';
import { apiClient } from '@/services/api/api-client';
import { ApiError } from '@/services/api/api-errors';
import type {
  ApprovalItem,
  GitHubIssueEntry,
  GitHubPullRequestEntry,
  GitHubRepositoryEntry,
  IntegrationConnectionItem,
} from '@/types/api';

import './IntegrationConsoles.css';

interface GitHubConsoleProps {
  connections: IntegrationConnectionItem[];
}

export function GitHubConsole({ connections }: GitHubConsoleProps) {
  const { showToast } = useToast();
  const connected = connections.filter((c) => c.connection_status === 'connected');
  const [selectedConnId, setSelectedConnId] = useState<string>(connected[0]?.id ?? '');
  const [searchQuery, setSearchQuery] = useState('');
  const [repos, setRepos] = useState<GitHubRepositoryEntry[]>([]);
  const [selectedRepo, setSelectedRepo] = useState<string>('');
  const [issues, setIssues] = useState<GitHubIssueEntry[]>([]);
  const [pullRequests, setPullRequests] = useState<GitHubPullRequestEntry[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [issueTitle, setIssueTitle] = useState('');
  const [issueBody, setIssueBody] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [pendingApproval, setPendingApproval] = useState<{
    approval: ApprovalItem;
    parameters: Record<string, unknown>;
  } | null>(null);
  const [isApprovalSubmitting, setIsApprovalSubmitting] = useState(false);

  useEffect(() => {
    if (!selectedConnId && connected[0]?.id) {
      setSelectedConnId(connected[0].id);
    }
  }, [connected, selectedConnId]);

  const loadRepos = useCallback(async () => {
    if (connected.length === 0) return;
    setIsLoading(true);
    setLoadError(null);
    try {
      const res = await apiClient.listGitHubRepositories({
        connectionId: selectedConnId || undefined,
        q: searchQuery || undefined,
        perPage: 20,
      });
      setRepos(res.repositories);
      if (!selectedRepo && res.repositories[0]?.full_name) {
        setSelectedRepo(res.repositories[0].full_name);
      }
    } catch (error) {
      setLoadError(
        error instanceof ApiError ? error.message : 'Unable to fetch GitHub repositories.',
      );
    } finally {
      setIsLoading(false);
    }
  }, [connected.length, searchQuery, selectedConnId, selectedRepo]);

  const loadRepoActivity = useCallback(
    async (repoSlug: string) => {
      if (!repoSlug || connected.length === 0) return;
      try {
        const [issRes, prRes] = await Promise.all([
          apiClient.listGitHubIssues(repoSlug, 'open', selectedConnId || undefined),
          apiClient.listGitHubPullRequests(repoSlug, 'open', selectedConnId || undefined),
        ]);
        setIssues(issRes.issues);
        setPullRequests(prRes.pull_requests);
      } catch {
        setIssues([]);
        setPullRequests([]);
      }
    },
    [connected.length, selectedConnId],
  );

  useEffect(() => {
    void loadRepos();
  }, [loadRepos]);

  useEffect(() => {
    if (selectedRepo) {
      void loadRepoActivity(selectedRepo);
    }
  }, [selectedRepo, loadRepoActivity]);

  const handleCreateIssue = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedRepo || !issueTitle.trim()) return;
    const parameters: Record<string, unknown> = {
      repository: selectedRepo,
      title: issueTitle.trim(),
      ...(issueBody.trim() ? { body: issueBody.trim() } : {}),
      ...(selectedConnId ? { connection_id: selectedConnId } : {}),
    };
    setIsSubmitting(true);
    try {
      const res = await apiClient.executeTool('github_create_issue', {
        parameters,
        dry_run: false,
      });
      if (res.status === 'awaiting_approval' && res.approval_id) {
        const approval = await apiClient.getApproval(res.approval_id);
        setPendingApproval({ approval, parameters });
      } else {
        showToast({ title: 'Issue Created', message: res.message, variant: 'default' });
        setIssueTitle('');
        setIssueBody('');
        await loadRepoActivity(selectedRepo);
      }
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'GitHub write blocked.';
      showToast({ title: 'Issue Creation Blocked', message: msg, variant: 'critical' });
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleApproveIssue = async (approvalId: string) => {
    if (!pendingApproval || isApprovalSubmitting) return;
    setIsApprovalSubmitting(true);
    try {
      await apiClient.approveRequest(approvalId);
      const { parameters } = pendingApproval;
      setPendingApproval(null);
      const res = await apiClient.executeTool('github_create_issue', {
        parameters,
        dry_run: false,
        approval_id: approvalId,
      });
      showToast({ title: 'GitHub Issue Created', message: res.message, variant: 'default' });
      setIssueTitle('');
      setIssueBody('');
      if (selectedRepo) {
        await loadRepoActivity(selectedRepo);
      }
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'GitHub execution failed.';
      showToast({ title: 'Issue Error', message: msg, variant: 'critical' });
    } finally {
      setIsApprovalSubmitting(false);
    }
  };

  if (connected.length === 0) {
    return (
      <section className="int-console">
        <EmptyState
          title="Connect a GitHub Account"
          description="Connect a GitHub OAuth account above to browse repositories, open issues, pull requests, and file approval-gated issues."
        />
      </section>
    );
  }

  return (
    <section className="int-console">
      <div className="int-console__header">
        <div>
          <h2>GitHub Workspace</h2>
          <p className="int-console__meta">
            Repository issues and PR content are external inputs; write operations pass through
            ToolRegistry approvals.
          </p>
        </div>

        <div className="int-console__controls">
          <select
            aria-label="GitHub account"
            className="int-console__select mono"
            value={selectedConnId}
            onChange={(e) => setSelectedConnId(e.target.value)}
          >
            {connected.map((conn) => (
              <option key={conn.id} value={conn.id}>
                {conn.account_identifier}
              </option>
            ))}
          </select>

          <button
            type="button"
            className="ui-btn"
            disabled={isLoading}
            onClick={() => void loadRepos()}
          >
            {isLoading ? 'Syncing...' : 'Refresh Repos'}
          </button>
        </div>
      </div>

      <SearchBar
        value={searchQuery}
        onChange={setSearchQuery}
        placeholder="Search GitHub repositories..."
        ariaLabel="Search GitHub repositories"
      />

      {loadError && (
        <ErrorState
          title="GitHub Load Error"
          message={loadError}
          retryLabel="Retry GitHub"
          onRetry={() => void loadRepos()}
        />
      )}

      <div className="int-console__split">
        <div className="int-console__list">
          {repos.length === 0 ? (
            <EmptyState
              title="No Repositories Found"
              description="No GitHub repositories matched your filter."
            />
          ) : (
            repos.map((repo) => (
              <button
                key={repo.id}
                type="button"
                className={`int-console__card ${
                  selectedRepo === repo.full_name ? 'int-console__card--active' : ''
                }`}
                onClick={() => setSelectedRepo(repo.full_name)}
              >
                <strong className="mono">{repo.full_name}</strong>
                <span className="int-console__meta mono">
                  {repo.default_branch} · {repo.open_issues_count} issues ·{' '}
                  {repo.private ? 'PRIVATE' : 'PUBLIC'}
                </span>
                {repo.description && <span className="int-console__meta">{repo.description}</span>}
              </button>
            ))
          )}
        </div>

        <div className="int-console__detail">
          {!selectedRepo ? (
            <EmptyState
              title="Select a Repository"
              description="Choose a repository on the left to inspect open issues and pull requests."
            />
          ) : (
            <>
              <strong className="mono">{selectedRepo}</strong>
              <span className="int-console__meta mono">
                Open Issues ({issues.length}) · Open PRs ({pullRequests.length})
              </span>

              {issues.slice(0, 6).map((iss) => (
                <div key={iss.number} className="int-console__banner">
                  <strong className="mono">#{iss.number}</strong> {iss.title} ({iss.author})
                </div>
              ))}

              {pullRequests.slice(0, 6).map((pr) => (
                <div key={pr.number} className="int-console__banner">
                  <strong className="mono">PR #{pr.number}</strong> {pr.title} [{pr.head_ref} →{' '}
                  {pr.base_ref}]
                </div>
              ))}
            </>
          )}
        </div>
      </div>

      {selectedRepo && (
        <form className="int-console__form" onSubmit={(e) => void handleCreateIssue(e)}>
          <h3>Create GitHub Issue in {selectedRepo} (Approval-Gated)</h3>
          <input
            required
            className="int-console__input"
            placeholder="Issue title"
            value={issueTitle}
            onChange={(e) => setIssueTitle(e.target.value)}
          />
          <textarea
            rows={3}
            className="int-console__textarea"
            placeholder="Issue description (optional)"
            value={issueBody}
            onChange={(e) => setIssueBody(e.target.value)}
          />
          <div className="int-console__controls">
            <button
              type="submit"
              className="ui-btn ui-btn--primary"
              disabled={isSubmitting || !issueTitle.trim()}
            >
              Create Issue (Requires Approval)
            </button>
          </div>
        </form>
      )}

      <ApprovalDialog
        approval={pendingApproval?.approval ?? null}
        isSubmitting={isApprovalSubmitting}
        onApprove={(id) => void handleApproveIssue(id)}
        onReject={(id, reason) => {
          void apiClient.rejectRequest(id, reason).finally(() => setPendingApproval(null));
        }}
        onClose={() => setPendingApproval(null)}
      />
    </section>
  );
}
