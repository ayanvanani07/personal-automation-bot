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
  GmailMessageDetailItem,
  GmailMessageSummaryItem,
  IntegrationConnectionItem,
} from '@/types/api';

import './IntegrationConsoles.css';

interface GmailConsoleProps {
  connections: IntegrationConnectionItem[];
}

export function GmailConsole({ connections }: GmailConsoleProps) {
  const { showToast } = useToast();
  const connected = connections.filter((c) => c.connection_status === 'connected');
  const [selectedConnId, setSelectedConnId] = useState<string>(connected[0]?.id ?? '');
  const [searchQuery, setSearchQuery] = useState('');
  const [unreadOnly, setUnreadOnly] = useState(false);

  const [messages, setMessages] = useState<GmailMessageSummaryItem[]>([]);
  const [selectedDetail, setSelectedDetail] = useState<GmailMessageDetailItem | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [toInput, setToInput] = useState('');
  const [subjectInput, setSubjectInput] = useState('');
  const [bodyInput, setBodyInput] = useState('');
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

  const loadMessages = useCallback(async () => {
    if (connected.length === 0) return;
    setIsLoading(true);
    setLoadError(null);
    try {
      const res = await apiClient.listGmailMessages({
        connectionId: selectedConnId || undefined,
        unreadOnly,
        q: searchQuery || undefined,
        maxResults: 15,
      });
      setMessages(res.messages);
    } catch (error) {
      setLoadError(error instanceof ApiError ? error.message : 'Unable to fetch Gmail messages.');
    } finally {
      setIsLoading(false);
    }
  }, [connected.length, searchQuery, selectedConnId, unreadOnly]);

  useEffect(() => {
    void loadMessages();
  }, [loadMessages]);

  const handleSelectMessage = async (msgId: string) => {
    setIsSubmitting(true);
    try {
      const res = await apiClient.getGmailMessage(msgId, selectedConnId || undefined);
      setSelectedDetail(res.message);
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Unable to open message.';
      showToast({ title: 'Message Load Failed', message: msg, variant: 'critical' });
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleCreateDraft = async () => {
    const recipients = toInput
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    if (recipients.length === 0 || !subjectInput.trim() || !bodyInput.trim()) return;

    setIsSubmitting(true);
    try {
      const res = await apiClient.createGmailDraft({
        to: recipients,
        subject: subjectInput.trim(),
        body_text: bodyInput.trim(),
        connection_id: selectedConnId || undefined,
      });
      showToast({
        title: 'Gmail Draft Created',
        message: `Draft ID: ${res.draft_id}`,
        variant: 'default',
      });
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to create Gmail draft.';
      showToast({ title: 'Draft Failed', message: msg, variant: 'critical' });
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleSendGatedEmail = async (e: React.FormEvent) => {
    e.preventDefault();
    const recipients = toInput
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    if (recipients.length === 0 || !subjectInput.trim() || !bodyInput.trim()) return;

    const parameters: Record<string, unknown> = {
      to: recipients,
      subject: subjectInput.trim(),
      body_text: bodyInput.trim(),
      ...(selectedConnId ? { connection_id: selectedConnId } : {}),
    };

    setIsSubmitting(true);
    try {
      const res = await apiClient.executeTool('gmail_send_message', {
        parameters,
        dry_run: false,
      });
      if (res.status === 'awaiting_approval' && res.approval_id) {
        const approval = await apiClient.getApproval(res.approval_id);
        setPendingApproval({ approval, parameters });
      } else {
        showToast({ title: 'Email Sent', message: res.message, variant: 'default' });
        setSubjectInput('');
        setBodyInput('');
      }
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Send email blocked by policy.';
      showToast({ title: 'Send Blocked', message: msg, variant: 'critical' });
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleApproveSend = async (approvalId: string) => {
    if (!pendingApproval || isApprovalSubmitting) return;
    setIsApprovalSubmitting(true);
    try {
      await apiClient.approveRequest(approvalId);
      const { parameters } = pendingApproval;
      setPendingApproval(null);
      const res = await apiClient.executeTool('gmail_send_message', {
        parameters,
        dry_run: false,
        approval_id: approvalId,
      });
      showToast({ title: 'Email Sent', message: res.message, variant: 'default' });
      setSubjectInput('');
      setBodyInput('');
      await loadMessages();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed sending approved email.';
      showToast({ title: 'Send Failed', message: msg, variant: 'critical' });
    } finally {
      setIsApprovalSubmitting(false);
    }
  };

  const handleRejectSend = async (approvalId: string, reason?: string) => {
    if (isApprovalSubmitting) return;
    setIsApprovalSubmitting(true);
    try {
      await apiClient.rejectRequest(approvalId, reason);
      setPendingApproval(null);
      showToast({ title: 'Email Send Rejected', message: 'Draft was not transmitted.', variant: 'critical' });
    } finally {
      setIsApprovalSubmitting(false);
    }
  };

  if (connected.length === 0) {
    return (
      <section className="int-console">
        <EmptyState
          title="Connect a Gmail Account"
          description="Connect an authorized Google OAuth 2.0 account above to search inbox threads, inspect email metadata, save drafts, and approve email replies."
        />
      </section>
    );
  }

  return (
    <section className="int-console">
      <div className="int-console__header">
        <div>
          <h2>Gmail Workspace</h2>
          <p className="int-console__meta">
            External emails are treated strictly as untrusted data. Sending email requires explicit
            single-use approval.
          </p>
        </div>

        <div className="int-console__controls">
          <select
            aria-label="Gmail connection account"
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

          <label className="int-console__meta">
            <input
              type="checkbox"
              checked={unreadOnly}
              onChange={(e) => setUnreadOnly(e.target.checked)}
            />
            <span>Unread only</span>
          </label>

          <button
            type="button"
            className="ui-btn"
            disabled={isLoading}
            onClick={() => void loadMessages()}
          >
            {isLoading ? 'Syncing...' : 'Refresh Inbox'}
          </button>
        </div>
      </div>

      <SearchBar
        value={searchQuery}
        onChange={setSearchQuery}
        placeholder="Search Gmail messages (from:, subject:, is:unread)..."
        ariaLabel="Search Gmail messages"
      />

      {loadError && (
        <ErrorState
          title="Gmail Request Error"
          message={loadError}
          retryLabel="Retry Gmail"
          onRetry={() => void loadMessages()}
        />
      )}

      <div className="int-console__split">
        <div className="int-console__list">
          {messages.length === 0 ? (
            <EmptyState
              title="No Emails Found"
              description="No messages matched the selected filter or query."
            />
          ) : (
            messages.map((msg) => (
              <button
                key={msg.id}
                type="button"
                className={`int-console__card ${
                  selectedDetail?.id === msg.id ? 'int-console__card--active' : ''
                }`}
                onClick={() => void handleSelectMessage(msg.id)}
              >
                <strong>{msg.subject || '(No Subject)'}</strong>
                <span className="int-console__meta mono">
                  {msg.sender} · {msg.unread ? 'UNREAD' : 'READ'}
                </span>
                <span className="int-console__meta">{msg.snippet}</span>
              </button>
            ))
          )}
        </div>

        <div className="int-console__detail">
          {!selectedDetail ? (
            <EmptyState
              title="Select a Message"
              description="Pick any email on the left to inspect sanitized message body and attachment metadata."
            />
          ) : (
            <>
              <div className="int-console__banner mono">
                UNTRUSTED EXTERNAL CONTENT — Read-only sanitized preview
              </div>
              <strong>{selectedDetail.subject}</strong>
              <span className="int-console__meta mono">From: {selectedDetail.sender}</span>
              <span className="int-console__meta mono">
                To: {selectedDetail.recipients.join(', ')}
              </span>
              <pre className="int-console__pre mono">
                {selectedDetail.body_text || selectedDetail.snippet}
              </pre>
              {selectedDetail.attachments.length > 0 && (
                <div className="int-console__meta mono">
                  Attachments:{' '}
                  {selectedDetail.attachments
                    .map((a) => `${a.filename} (${a.mime_type})`)
                    .join(', ')}
                </div>
              )}
            </>
          )}
        </div>
      </div>

      <form className="int-console__form" onSubmit={(e) => void handleSendGatedEmail(e)}>
        <h3>Compose Draft or Approval-Gated Email</h3>
        <div className="int-console__grid">
          <input
            required
            className="int-console__input"
            placeholder="Recipients (comma-separated emails)"
            value={toInput}
            onChange={(e) => setToInput(e.target.value)}
          />
          <input
            required
            className="int-console__input"
            placeholder="Subject"
            value={subjectInput}
            onChange={(e) => setSubjectInput(e.target.value)}
          />
        </div>
        <textarea
          required
          rows={4}
          className="int-console__textarea"
          placeholder="Message body..."
          value={bodyInput}
          onChange={(e) => setBodyInput(e.target.value)}
        />
        <div className="int-console__controls">
          <button
            type="button"
            className="ui-btn"
            disabled={isSubmitting || !toInput.trim() || !subjectInput.trim() || !bodyInput.trim()}
            onClick={() => void handleCreateDraft()}
          >
            Save Draft
          </button>
          <button
            type="submit"
            className="ui-btn ui-btn--primary"
            disabled={isSubmitting || !toInput.trim() || !subjectInput.trim() || !bodyInput.trim()}
          >
            Send Email (Requires Approval)
          </button>
        </div>
      </form>

      <ApprovalDialog
        approval={pendingApproval?.approval ?? null}
        isSubmitting={isApprovalSubmitting}
        onApprove={(id) => void handleApproveSend(id)}
        onReject={(id, reason) => void handleRejectSend(id, reason)}
        onClose={() => setPendingApproval(null)}
      />
    </section>
  );
}
