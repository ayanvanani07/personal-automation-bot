import { useState } from 'react';

import { ApprovalDialog } from '@/components/ApprovalDialog/ApprovalDialog';
import { LoadingScreen } from '@/components/LoadingScreen/LoadingScreen';
import { useApprovals } from '@/features/approvals/useApprovals';
import type { ApprovalItem, ApprovalStatus } from '@/types/api';

import './Approvals.css';

const FILTER_OPTIONS: Array<{ label: string; value: ApprovalStatus | undefined }> = [
  { label: 'Pending', value: 'pending' },
  { label: 'Approved', value: 'approved' },
  { label: 'Rejected', value: 'rejected' },
  { label: 'All', value: undefined },
];

export function Approvals() {
  const [statusFilter, setStatusFilter] = useState<ApprovalStatus | undefined>('pending');
  const [selectedApproval, setSelectedApproval] = useState<ApprovalItem | null>(null);
  const { approvals, logs, isLoading, isMutating, approve, reject } = useApprovals(statusFilter);

  const handleApprove = async (approvalId: string) => {
    const ok = await approve(approvalId);
    if (ok) {
      setSelectedApproval(null);
    }
  };

  const handleReject = async (approvalId: string, reason?: string) => {
    const ok = await reject(approvalId, reason);
    if (ok) {
      setSelectedApproval(null);
    }
  };

  return (
    <div className="approvals-page">
      <div className="approvals-page__toolbar">
        <div className="approvals-page__tabs" role="tablist" aria-label="Approval status filter">
          {FILTER_OPTIONS.map((option) => {
            const isSelected = statusFilter === option.value;
            return (
              <button
                key={option.label}
                type="button"
                role="tab"
                aria-selected={isSelected}
                className={`approvals-page__tab ${isSelected ? 'approvals-page__tab--active' : ''}`}
                onClick={() => setStatusFilter(option.value)}
              >
                {option.label}
              </button>
            );
          })}
        </div>
      </div>

      {isLoading ? (
        <LoadingScreen message="Loading approval queue..." />
      ) : approvals.length === 0 ? (
        <section className="approvals-page__empty">
          <h2>No {statusFilter ?? ''} approval requests</h2>
          <p>
            High-risk and critical-risk operations appear here with their full parameter snapshot
            before execution proceeds.
          </p>
        </section>
      ) : (
        <section className="approvals-page__list" aria-label="Approval requests">
          {approvals.map((item) => (
            <article key={item.id} className="approvals-page__card">
              <div className="approvals-page__card-main">
                <div className="approvals-page__card-top">
                  <span className="approvals-page__action mono">{item.action_type}</span>
                  <span
                    className={`approvals-page__status mono ${
                      item.status === 'rejected' ? 'approvals-page__status--critical' : ''
                    }`}
                  >
                    {item.status.toUpperCase()}
                  </span>
                </div>
                <p className="approvals-page__target mono">{item.target}</p>
                <p className="approvals-page__timestamp">
                  Requested {new Date(item.requested_at).toLocaleString()}
                </p>
              </div>
              <button
                type="button"
                className="approvals-page__inspect-btn"
                onClick={() => setSelectedApproval(item)}
              >
                {item.status === 'pending' ? 'Review' : 'Inspect'}
              </button>
            </article>
          ))}
        </section>
      )}

      <section className="approvals-page__audit">
        <div className="approvals-page__audit-header">
          <h2>Recent Security & Execution Audit Logs</h2>
          <span className="approvals-page__audit-count mono">{logs.length}</span>
        </div>
        {logs.length === 0 ? (
          <p className="approvals-page__audit-empty">No audit log events recorded yet.</p>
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
        onApprove={(id) => void handleApprove(id)}
        onReject={(id, reason) => void handleReject(id, reason)}
        onClose={() => setSelectedApproval(null)}
      />
    </div>
  );
}
