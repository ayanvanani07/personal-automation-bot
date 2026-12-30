import { useState } from 'react';

import { ApprovalDialog } from '@/components/ApprovalDialog/ApprovalDialog';
import { EmptyState } from '@/components/UI/EmptyState';
import { ErrorState } from '@/components/UI/ErrorState';
import { useApprovals } from '@/features/approvals/useApprovals';
import type { ApprovalItem, ApprovalStatus } from '@/types/api';

import './Approvals.css';

const FILTER_TABS: Array<{ id: ApprovalStatus | 'all'; label: string }> = [
  { id: 'pending', label: 'Pending' },
  { id: 'approved', label: 'Approved' },
  { id: 'rejected', label: 'Rejected' },
  { id: 'expired', label: 'Expired' },
  { id: 'cancelled', label: 'Cancelled' },
  { id: 'all', label: 'All History' },
];

export function Approvals() {
  const [filter, setFilter] = useState<ApprovalStatus | 'all'>('pending');
  const [selectedApproval, setSelectedApproval] = useState<ApprovalItem | null>(null);
  const { approvals, pendingCount, logs, isLoading, loadError, isMutating, refresh, approve, reject } =
    useApprovals(filter);

  return (
    <div className="approvals-page">
      <div className="approvals-page__toolbar">
        <div className="approvals-page__tabs" role="tablist" aria-label="Approval status filter">
          {FILTER_TABS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={filter === tab.id}
              className={`approvals-page__tab ${
                filter === tab.id ? 'approvals-page__tab--active' : ''
              }`}
              onClick={() => setFilter(tab.id)}
            >
              {tab.label}
              {tab.id === 'pending' ? ` (${pendingCount})` : ''}
            </button>
          ))}
        </div>

        <button
          type="button"
          className="approvals-page__inspect-btn"
          disabled={isLoading}
          onClick={() => void refresh()}
        >
          {isLoading ? 'Refreshing...' : 'Refresh Queue'}
        </button>
      </div>

      {loadError && (
        <ErrorState
          title="Approval Queue Unavailable"
          message={loadError}
          retryLabel="Reload Approvals"
          onRetry={() => void refresh()}
        />
      )}

      {approvals.length === 0 ? (
        <EmptyState
          title={isLoading ? 'Loading Approvals...' : `No ${filter} approvals`}
          description="High-risk tool actions require explicit single-use approval snapshots before PolicyEngine issues ExecutionAuthorization."
        />
      ) : (
        <div className="approvals-page__list">
          {approvals.map((item) => {
            const isExpired =
              item.status === 'expired' ||
              (Boolean(item.expires_at) && Date.parse(item.expires_at!) <= Date.now());
            const isCriticalBadge =
              item.status === 'rejected' || item.status === 'expired' || isExpired;

            return (
              <article key={item.id} className="approvals-page__card">
                <div className="approvals-page__card-main">
                  <div className="approvals-page__card-top">
                    <span className="approvals-page__action mono">{item.action_type}</span>
                    <span
                      className={`approvals-page__status mono ${
                        isCriticalBadge ? 'approvals-page__status--critical' : ''
                      }`}
                    >
                      {isExpired && item.status === 'pending'
                        ? 'EXPIRED'
                        : item.status.toUpperCase()}
                    </span>
                    {item.consumed_at && (
                      <span className="approvals-page__status mono">CONSUMED</span>
                    )}
                  </div>
                  <p className="approvals-page__target mono">{item.target}</p>
                  <span className="approvals-page__timestamp mono">
                    Task {item.task_id.slice(0, 8)} · Requested{' '}
                    {new Date(item.requested_at).toLocaleString()}
                    {item.expires_at
                      ? ` · Expires ${new Date(item.expires_at).toLocaleString()}`
                      : ''}
                    {item.rejection_reason ? ` · Reason: ${item.rejection_reason}` : ''}
                  </span>
                </div>
                <button
                  type="button"
                  className="approvals-page__inspect-btn"
                  onClick={() => setSelectedApproval(item)}
                >
                  {item.status === 'pending' && !isExpired ? 'Review & Decide' : 'View Details'}
                </button>
              </article>
            );
          })}
        </div>
      )}

      <section className="approvals-page__audit">
        <div className="approvals-page__audit-header">
          <h2>Recent Audit Activity</h2>
          <span className="approvals-page__audit-count mono">{logs.length}</span>
        </div>
        {logs.length === 0 ? (
          <p className="approvals-page__audit-empty">No audit events recorded yet.</p>
        ) : (
          <ul className="approvals-page__log-list">
            {logs.map((entry) => (
              <li key={entry.id} className="approvals-page__log-item">
                <span className="approvals-page__log-type mono">{entry.event_type}</span>
                <span className="approvals-page__log-msg">{entry.message}</span>
                <span className="approvals-page__log-time mono">
                  {new Date(entry.created_at).toLocaleTimeString()}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <ApprovalDialog
        approval={selectedApproval}
        isSubmitting={isMutating}
        onApprove={(id) => {
          void approve(id).then((ok) => {
            if (ok) {
              setSelectedApproval(null);
            }
          });
        }}
        onReject={(id, reason) => {
          void reject(id, reason).then((ok) => {
            if (ok) {
              setSelectedApproval(null);
            }
          });
        }}
        onClose={() => setSelectedApproval(null)}
      />
    </div>
  );
}
