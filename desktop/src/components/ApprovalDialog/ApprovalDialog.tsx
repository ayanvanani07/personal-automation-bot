import { useEffect, useRef, useState } from 'react';

import { useDialogA11y } from '@/hooks/useDialogA11y';
import type { ApprovalItem } from '@/types/api';

import './ApprovalDialog.css';

interface ApprovalDialogProps {
  approval: ApprovalItem | null;
  isSubmitting: boolean;
  onApprove: (approvalId: string) => void;
  onReject: (approvalId: string, reason?: string) => void;
  onClose: () => void;
}

const SENSITIVE_ACTION_KEYWORDS = [
  'delete',
  'remove',
  'terminate',
  'kill',
  'send',
  'trash',
  'close',
  'cancel',
  'overwrite',
  'download',
  'move',
];

function isSensitiveAction(actionType: string): boolean {
  const normalized = actionType.toLowerCase();
  return SENSITIVE_ACTION_KEYWORDS.some((kw) => normalized.includes(kw));
}

function isExpired(approval: ApprovalItem): boolean {
  if (approval.status === 'expired') return true;
  if (!approval.expires_at) return false;
  const ts = Date.parse(approval.expires_at);
  return Number.isFinite(ts) && ts <= Date.now();
}

export function ApprovalDialog({
  approval,
  isSubmitting,
  onApprove,
  onReject,
  onClose,
}: ApprovalDialogProps) {
  const [rejectionReason, setRejectionReason] = useState('');
  const panelRef = useRef<HTMLDivElement | null>(null);
  useDialogA11y(approval !== null, panelRef, onClose, !isSubmitting);

  useEffect(() => {
    setRejectionReason('');
  }, [approval?.id]);

  if (!approval) {
    return null;
  }

  const expired = isExpired(approval);
  const alreadyConsumed = Boolean(approval.consumed_at);
  const canApprove =
    approval.status === 'pending' && !expired && !alreadyConsumed && !isSubmitting;
  const canReject = approval.status === 'pending' && !expired && !isSubmitting;
  const sensitive = isSensitiveAction(approval.action_type);

  return (
    <div
      className="approval-dialog__backdrop motion-backdrop"
      role="presentation"
      onClick={() => {
        if (!isSubmitting) {
          onClose();
        }
      }}
    >
      <div
        ref={panelRef}
        tabIndex={-1}
        className="approval-dialog__panel motion-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="approval-dialog-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="approval-dialog__header">
          <h2 id="approval-dialog-title">Action Approval Request</h2>
          <span
            className={`approval-dialog__badge mono ${
              expired || sensitive ? 'approval-dialog__badge--critical' : ''
            }`}
          >
            {expired ? 'EXPIRED' : approval.status.toUpperCase()}
          </span>
        </div>

        {expired && (
          <div className="approval-dialog__warning" role="alert">
            <strong>Approval Expired:</strong> This approval request has passed its expiration
            window and cannot be granted. Re-initiate the action to create a fresh approval
            snapshot.
          </div>
        )}

        {!expired && sensitive && approval.status === 'pending' && (
          <div className="approval-dialog__warning" role="note">
            <strong>Sensitive / Destructive Action Warning:</strong> Approving grants single-use
            execution authorization for <code>{approval.action_type}</code> against the target and
            exact parameter snapshot below.
          </div>
        )}

        <dl className="approval-dialog__meta">
          <div className="approval-dialog__row">
            <dt>Tool / Action</dt>
            <dd className="mono">{approval.action_type}</dd>
          </div>
          <div className="approval-dialog__row">
            <dt>Target</dt>
            <dd className="mono">{approval.target}</dd>
          </div>
          <div className="approval-dialog__row">
            <dt>Task Reference</dt>
            <dd className="mono">
              {approval.task_id.slice(0, 8)}
              {approval.task_step_id ? ` · step ${approval.task_step_id.slice(0, 8)}` : ''}
            </dd>
          </div>
          <div className="approval-dialog__row">
            <dt>Requested At</dt>
            <dd className="mono">{new Date(approval.requested_at).toLocaleString()}</dd>
          </div>
          {approval.expires_at && (
            <div className="approval-dialog__row">
              <dt>Expires At</dt>
              <dd className="mono">{new Date(approval.expires_at).toLocaleString()}</dd>
            </div>
          )}
          {approval.consumed_at && (
            <div className="approval-dialog__row">
              <dt>Consumed At</dt>
              <dd className="mono">{new Date(approval.consumed_at).toLocaleString()}</dd>
            </div>
          )}
        </dl>

        <div className="approval-dialog__snapshot">
          <span className="approval-dialog__label">Sanitized Parameter Snapshot</span>
          <pre className="approval-dialog__pre mono">
            {JSON.stringify(approval.parameters_snapshot, null, 2)}
          </pre>
        </div>

        {approval.status === 'pending' && !expired && (
          <div className="approval-dialog__reason">
            <label htmlFor="approval-reject-reason" className="approval-dialog__label">
              Rejection Reason (optional)
            </label>
            <input
              id="approval-reject-reason"
              className="approval-dialog__input"
              placeholder="Explain why this action was denied..."
              value={rejectionReason}
              onChange={(e) => setRejectionReason(e.target.value)}
            />
          </div>
        )}

        <div className="approval-dialog__actions">
          <button
            type="button"
            className="approval-dialog__btn approval-dialog__btn--secondary"
            disabled={isSubmitting}
            onClick={onClose}
          >
            Close
          </button>

          {approval.status === 'pending' && (
            <>
              <button
                type="button"
                className="approval-dialog__btn approval-dialog__btn--reject"
                disabled={!canReject}
                onClick={() => onReject(approval.id, rejectionReason.trim() || undefined)}
              >
                {isSubmitting ? 'Submitting...' : 'Reject'}
              </button>
              <button
                type="button"
                className="approval-dialog__btn approval-dialog__btn--approve"
                disabled={!canApprove}
                onClick={() => onApprove(approval.id)}
              >
                {isSubmitting ? 'Submitting...' : 'Approve Once'}
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
