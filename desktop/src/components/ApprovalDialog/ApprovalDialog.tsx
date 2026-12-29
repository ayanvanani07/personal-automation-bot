import { useEffect, useState } from 'react';

import type { ApprovalItem } from '@/types/api';

import './ApprovalDialog.css';

interface ApprovalDialogProps {
  approval: ApprovalItem | null;
  isSubmitting?: boolean;
  onApprove: (approvalId: string) => void;
  onReject: (approvalId: string, reason?: string) => void;
  onClose: () => void;
}

export function ApprovalDialog({
  approval,
  isSubmitting = false,
  onApprove,
  onReject,
  onClose,
}: ApprovalDialogProps) {
  const [reason, setReason] = useState('');

  useEffect(() => {
    setReason('');
  }, [approval?.id]);

  useEffect(() => {
    if (!approval) {
      return;
    }
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !isSubmitting) {
        onClose();
      }
    };
    window.addEventListener('keydown', handleKey);
    return () => window.removeEventListener('keydown', handleKey);
  }, [approval, isSubmitting, onClose]);

  if (!approval) {
    return null;
  }

  return (
    <div className="approval-dialog__backdrop" role="presentation" onClick={onClose}>
      <div
        className="approval-dialog__panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby="approval-dialog-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="approval-dialog__header">
          <h2 id="approval-dialog-title">Security Approval Request</h2>
          <span className="approval-dialog__badge mono">{approval.status.toUpperCase()}</span>
        </div>

        <dl className="approval-dialog__meta">
          <div className="approval-dialog__row">
            <dt>Action Type</dt>
            <dd className="mono">{approval.action_type}</dd>
          </div>
          <div className="approval-dialog__row">
            <dt>Target</dt>
            <dd className="mono">{approval.target}</dd>
          </div>
          <div className="approval-dialog__row">
            <dt>Requested At</dt>
            <dd className="mono">{new Date(approval.requested_at).toLocaleString()}</dd>
          </div>
          {approval.consumed_at && (
            <div className="approval-dialog__row">
              <dt>Consumed At</dt>
              <dd className="mono">{new Date(approval.consumed_at).toLocaleString()}</dd>
            </div>
          )}
        </dl>

        <div className="approval-dialog__snapshot">
          <span className="approval-dialog__label">Parameters Snapshot</span>
          <pre className="approval-dialog__pre mono">
            {JSON.stringify(approval.parameters_snapshot, null, 2)}
          </pre>
        </div>

        {approval.status === 'pending' && (
          <div className="approval-dialog__reason">
            <label htmlFor="approval-reject-reason" className="approval-dialog__label">
              Optional Rejection Reason
            </label>
            <input
              id="approval-reject-reason"
              type="text"
              className="approval-dialog__input"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="Explain why this operation is rejected..."
              disabled={isSubmitting}
            />
          </div>
        )}

        <div className="approval-dialog__actions">
          <button
            type="button"
            className="approval-dialog__btn approval-dialog__btn--secondary"
            onClick={onClose}
            disabled={isSubmitting}
          >
            Close
          </button>
          {approval.status === 'pending' && (
            <>
              <button
                type="button"
                className="approval-dialog__btn approval-dialog__btn--reject"
                onClick={() => onReject(approval.id, reason || undefined)}
                disabled={isSubmitting}
              >
                Reject
              </button>
              <button
                type="button"
                className="approval-dialog__btn approval-dialog__btn--approve"
                onClick={() => onApprove(approval.id)}
                disabled={isSubmitting}
              >
                {isSubmitting ? 'Applying...' : 'Approve'}
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
