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
  CalendarEventEntry,
  CalendarListEntry,
  IntegrationConnectionItem,
} from '@/types/api';

import './IntegrationConsoles.css';

interface CalendarConsoleProps {
  connections: IntegrationConnectionItem[];
}

export function CalendarConsole({ connections }: CalendarConsoleProps) {
  const { showToast } = useToast();
  const connected = connections.filter((c) => c.connection_status === 'connected');
  const [selectedConnId, setSelectedConnId] = useState<string>(connected[0]?.id ?? '');
  const [calendars, setCalendars] = useState<CalendarListEntry[]>([]);
  const [selectedCalendarId, setSelectedCalendarId] = useState<string>('primary');
  const [events, setEvents] = useState<CalendarEventEntry[]>([]);
  const [searchQuery, setSearchQuery] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [summaryInput, setSummaryInput] = useState('');
  const [startTimeInput, setStartTimeInput] = useState('');
  const [endTimeInput, setEndTimeInput] = useState('');
  const [locationInput, setLocationInput] = useState('');
  const [descriptionInput, setDescriptionInput] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);

  const [pendingApproval, setPendingApproval] = useState<{
    approval: ApprovalItem;
    toolName: 'calendar_create_event' | 'calendar_delete_event';
    parameters: Record<string, unknown>;
  } | null>(null);
  const [isApprovalSubmitting, setIsApprovalSubmitting] = useState(false);

  useEffect(() => {
    if (!selectedConnId && connected[0]?.id) {
      setSelectedConnId(connected[0].id);
    }
  }, [connected, selectedConnId]);

  const loadCalendarData = useCallback(async () => {
    if (connected.length === 0) return;
    setIsLoading(true);
    setLoadError(null);
    try {
      const [calsRes, evRes] = await Promise.all([
        apiClient.listCalendarCalendars(selectedConnId || undefined),
        apiClient.listCalendarEvents({
          connectionId: selectedConnId || undefined,
          calendarId: selectedCalendarId || 'primary',
          q: searchQuery || undefined,
          maxResults: 20,
        }),
      ]);
      setCalendars(calsRes.calendars);
      setEvents(evRes.events);
    } catch (error) {
      setLoadError(
        error instanceof ApiError ? error.message : 'Unable to fetch Google Calendar data.',
      );
    } finally {
      setIsLoading(false);
    }
  }, [connected.length, searchQuery, selectedCalendarId, selectedConnId]);

  useEffect(() => {
    void loadCalendarData();
  }, [loadCalendarData]);

  const triggerGatedCalendarTool = async (
    toolName: 'calendar_create_event' | 'calendar_delete_event',
    parameters: Record<string, unknown>,
  ) => {
    setIsSubmitting(true);
    try {
      const res = await apiClient.executeTool(toolName, {
        parameters,
        dry_run: false,
      });
      if (res.status === 'awaiting_approval' && res.approval_id) {
        const approval = await apiClient.getApproval(res.approval_id);
        setPendingApproval({ approval, toolName, parameters });
      } else {
        showToast({ title: 'Calendar Updated', message: res.message, variant: 'default' });
        await loadCalendarData();
      }
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Calendar action blocked.';
      showToast({ title: 'Calendar Action Failed', message: msg, variant: 'critical' });
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleCreateEvent = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!summaryInput.trim() || !startTimeInput.trim() || !endTimeInput.trim()) return;
    await triggerGatedCalendarTool('calendar_create_event', {
      calendar_id: selectedCalendarId || 'primary',
      summary: summaryInput.trim(),
      start_time: startTimeInput.trim(),
      end_time: endTimeInput.trim(),
      ...(locationInput.trim() ? { location: locationInput.trim() } : {}),
      ...(descriptionInput.trim() ? { description: descriptionInput.trim() } : {}),
      ...(selectedConnId ? { connection_id: selectedConnId } : {}),
    });
  };

  const handleApproveAction = async (approvalId: string) => {
    if (!pendingApproval || isApprovalSubmitting) return;
    setIsApprovalSubmitting(true);
    try {
      await apiClient.approveRequest(approvalId);
      const { toolName, parameters } = pendingApproval;
      setPendingApproval(null);
      const res = await apiClient.executeTool(toolName, {
        parameters,
        dry_run: false,
        approval_id: approvalId,
      });
      showToast({ title: 'Calendar Action Completed', message: res.message, variant: 'default' });
      if (toolName === 'calendar_create_event') {
        setSummaryInput('');
        setLocationInput('');
        setDescriptionInput('');
      }
      await loadCalendarData();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Calendar execution failed.';
      showToast({ title: 'Calendar Error', message: msg, variant: 'critical' });
    } finally {
      setIsApprovalSubmitting(false);
    }
  };

  const handleRejectAction = async (approvalId: string, reason?: string) => {
    if (isApprovalSubmitting) return;
    setIsApprovalSubmitting(true);
    try {
      await apiClient.rejectRequest(approvalId, reason);
      setPendingApproval(null);
    } finally {
      setIsApprovalSubmitting(false);
    }
  };

  if (connected.length === 0) {
    return (
      <section className="int-console">
        <EmptyState
          title="Connect Google Calendar"
          description="Connect a Google Calendar OAuth account above to view calendars, inspect upcoming events, and approve event creation or cancellation."
        />
      </section>
    );
  }

  return (
    <section className="int-console">
      <div className="int-console__header">
        <div>
          <h2>Google Calendar Workspace</h2>
          <p className="int-console__meta">
            Creating or deleting calendar events always requires explicit human confirmation.
          </p>
        </div>

        <div className="int-console__controls">
          <select
            aria-label="Calendar connection"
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

          <select
            aria-label="Select calendar"
            className="int-console__select"
            value={selectedCalendarId}
            onChange={(e) => setSelectedCalendarId(e.target.value)}
          >
            <option value="primary">Primary Calendar</option>
            {calendars.map((c) => (
              <option key={c.id} value={c.id}>
                {c.summary}
              </option>
            ))}
          </select>

          <button
            type="button"
            className="ui-btn"
            disabled={isLoading}
            onClick={() => void loadCalendarData()}
          >
            {isLoading ? 'Syncing...' : 'Refresh Events'}
          </button>
        </div>
      </div>

      <SearchBar
        value={searchQuery}
        onChange={setSearchQuery}
        placeholder="Search calendar events..."
        ariaLabel="Search calendar events"
      />

      {loadError && (
        <ErrorState
          title="Calendar Load Error"
          message={loadError}
          retryLabel="Retry Calendar"
          onRetry={() => void loadCalendarData()}
        />
      )}

      {events.length === 0 ? (
        <EmptyState
          title="No Upcoming Events"
          description="No events returned for the selected calendar and query."
        />
      ) : (
        <div className="int-console__list">
          {events.map((ev) => (
            <article key={ev.id} className="int-console__card">
              <div className="int-console__header">
                <strong>{ev.summary}</strong>
                <button
                  type="button"
                  className="ui-btn"
                  disabled={isSubmitting}
                  onClick={() =>
                    void triggerGatedCalendarTool('calendar_delete_event', {
                      calendar_id: selectedCalendarId || 'primary',
                      event_id: ev.id,
                      ...(selectedConnId ? { connection_id: selectedConnId } : {}),
                    })
                  }
                >
                  Delete (Approval)
                </button>
              </div>
              <span className="int-console__meta mono">
                {ev.start ?? '-'} to {ev.end ?? '-'} {ev.time_zone ? `(${ev.time_zone})` : ''}
              </span>
              {ev.location && <span className="int-console__meta">Location: {ev.location}</span>}
              {ev.attendees.length > 0 && (
                <span className="int-console__meta mono">
                  Attendees: {ev.attendees.join(', ')}
                </span>
              )}
            </article>
          ))}
        </div>
      )}

      <form className="int-console__form" onSubmit={(e) => void handleCreateEvent(e)}>
        <h3>Schedule New Calendar Event (Approval-Gated)</h3>
        <div className="int-console__grid">
          <input
            required
            className="int-console__input"
            placeholder="Event Summary"
            value={summaryInput}
            onChange={(e) => setSummaryInput(e.target.value)}
          />
          <input
            required
            className="int-console__input mono"
            placeholder="Start ISO (e.g. 2026-12-31T14:00:00Z)"
            value={startTimeInput}
            onChange={(e) => setStartTimeInput(e.target.value)}
          />
          <input
            required
            className="int-console__input mono"
            placeholder="End ISO (e.g. 2026-12-31T15:00:00Z)"
            value={endTimeInput}
            onChange={(e) => setEndTimeInput(e.target.value)}
          />
          <input
            className="int-console__input"
            placeholder="Location (optional)"
            value={locationInput}
            onChange={(e) => setLocationInput(e.target.value)}
          />
        </div>
        <textarea
          rows={2}
          className="int-console__textarea"
          placeholder="Description (optional)"
          value={descriptionInput}
          onChange={(e) => setDescriptionInput(e.target.value)}
        />
        <div className="int-console__controls">
          <button type="submit" className="ui-btn ui-btn--primary" disabled={isSubmitting}>
            Create Event (Requires Approval)
          </button>
        </div>
      </form>

      <ApprovalDialog
        approval={pendingApproval?.approval ?? null}
        isSubmitting={isApprovalSubmitting}
        onApprove={(id) => void handleApproveAction(id)}
        onReject={(id, reason) => void handleRejectAction(id, reason)}
        onClose={() => setPendingApproval(null)}
      />
    </section>
  );
}
