import { useState } from 'react';

import { ApprovalDialog } from '@/components/ApprovalDialog/ApprovalDialog';
import { EmptyState } from '@/components/UI/EmptyState';
import { ErrorState } from '@/components/UI/ErrorState';
import { RefreshIcon } from '@/components/UI/Icons';
import { TableSkeleton } from '@/components/UI/Skeleton';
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

  if (isLoading && approvals.length === 0) {
    return <TableSkeleton rows={6} />;
  }

  return (
    <div className="approvals-page">
      <div className="approvals-page__toolbar">
        <div className="ui-tabs" role="tablist" aria-label="Approval status filter">
          {FILTER_TABS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={filter === tab.id}
              className={`ui-tab ${filter === tab.id ? 'ui-tab--active' : ''}`}
              onClick={() => setFilter(tab.id)}
            >
              {tab.label}
              {tab.id === 'pending' ? ` (${pendingCount})` : ''}
            </button>
          ))}
        </div>

        <button
          type="button"
          className="ui-btn"
          disabled={isLoading}
          onClick={() => void refresh()}
        >
          <RefreshIcon />
          <span>{isLoading ? 'Refreshing...' : 'Refresh Queue'}</span>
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
          title={`No ${filter} approvals`}
          description="High-risk tool actions require explicit single-use approval snapshots before PolicyEngine issues ExecutionAuthorization."
        />
      ) : (
        <div className="ui-table-wrap">
          <table className="ui-table">
            <thead>
              <tr>
                <th>Action</th>
                <th>Status</th>
                <th>Target</th>
                <th>Task</th>
                <th>Requested</th>
                <th>Expires</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {approvals.map((item) => {
                const isExpired =
                  item.status === 'expired' ||
                  (Boolean(item.expires_at) && Date.parse(item.expires_at!) <= Date.now());
                const isCriticalBadge =
                  item.status === 'rejected' || item.status === 'expired' || isExpired;

                return (
                  <tr key={item.id}>
                    <td className="mono">{item.action_type}</td>
                    <td>
                      <span
                        className={`approvals-page__status mono ${
                          isCriticalBadge ? 'approvals-page__status--critical' : ''
                        }`}
                      >
                        {isExpired && item.status === 'pending'
                          ? 'EXPIRED'
                          : item.status.toUpperCase()}
                      </span>
                    </td>
                    <td className="mono approvals-page__target" title={item.target}>
                      {item.target}
                    </td>
                    <td className="mono">{item.task_id.slice(0, 8)}</td>
                    <td className="mono">{new Date(item.requested_at).toLocaleString()}</td>
                    <td className="mono">
                      {item.expires_at ? new Date(item.expires_at).toLocaleString() : '-'}
                    </td>
                    <td>
                      <button
                        type="button"
                        className={`ui-btn ${
                          item.status === 'pending' && !isExpired ? 'ui-btn--primary' : ''
                        }`}
                        onClick={() => setSelectedApproval(item)}
                      >
                        {item.status === 'pending' && !isExpired ? 'Review & Decide' : 'View Details'}
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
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
          <div className="ui-table-wrap">
            <table className="ui-table">
              <thead>
                <tr>
                  <th>Event Type</th>
                  <th>Message</th>
                  <th>Time</th>
                </tr>
              </thead>
              <tbody>
                {logs.map((entry) => (
                  <tr key={entry.id}>
                    <td className="mono">{entry.event_type}</td>
                    <td>{entry.message}</td>
                    <td className="mono">{new Date(entry.created_at).toLocaleTimeString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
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
