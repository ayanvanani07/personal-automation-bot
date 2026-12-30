import { useEffect, useRef, useState } from 'react';

import { CloseIcon } from '@/components/UI/Icons';
import { useDialogA11y } from '@/hooks/useDialogA11y';
import { useToast } from '@/hooks/useToast';
import { apiClient } from '@/services/api/api-client';
import { ApiError } from '@/services/api/api-errors';
import type {
  DSTResolutionPolicy,
  ScheduleApprovalPolicy,
  ScheduleItem,
  ScheduleMisfirePolicy,
  ScheduleTriggerType,
  ScheduleValidateResponse,
} from '@/types/api';

import './EditScheduleModal.css';

interface EditScheduleModalProps {
  schedule: ScheduleItem | null;
  onClose: () => void;
  onSaved: (updated: ScheduleItem) => void;
}

export function EditScheduleModal({ schedule, onClose, onSaved }: EditScheduleModalProps) {
  const { showToast } = useToast();
  const [description, setDescription] = useState('');
  const [triggerType, setTriggerType] = useState<ScheduleTriggerType>('interval');
  const [runAtIso, setRunAtIso] = useState('');
  const [intervalMinutes, setIntervalMinutes] = useState(30);
  const [cronExpression, setCronExpression] = useState('0 9 * * 1-5');
  const [timezone, setTimezone] = useState('UTC');
  const [dstPolicy, setDstPolicy] = useState<DSTResolutionPolicy>('EARLIER');
  const [misfirePolicy, setMisfirePolicy] = useState<ScheduleMisfirePolicy>('SKIP');
  const [approvalPolicy, setApprovalPolicy] =
    useState<ScheduleApprovalPolicy>('WAIT_FOR_APPROVAL');
  const [maxRetries, setMaxRetries] = useState(0);
  const [preview, setPreview] = useState<ScheduleValidateResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const panelRef = useRef<HTMLDivElement | null>(null);
  useDialogA11y(schedule !== null, panelRef, onClose, !isSaving);

  useEffect(() => {
    if (!schedule) return;
    setDescription(schedule.description ?? '');
    setTriggerType(schedule.trigger_type);
    setTimezone(schedule.timezone);
    setDstPolicy(schedule.dst_policy);
    setMisfirePolicy(schedule.misfire_policy);
    setApprovalPolicy(schedule.approval_policy);
    setMaxRetries(schedule.max_retries);
    setPreview(null);
    setErrorMsg(null);

    const cfg = schedule.trigger_configuration ?? {};
    setRunAtIso(typeof cfg.run_at === 'string' ? cfg.run_at : '');
    const mins =
      typeof cfg.minutes === 'number'
        ? cfg.minutes
        : typeof cfg.hours === 'number'
          ? cfg.hours * 60
          : typeof cfg.days === 'number'
            ? cfg.days * 1440
            : 30;
    setIntervalMinutes(Math.max(1, mins));
    setCronExpression(
      typeof cfg.cron_expression === 'string'
        ? cfg.cron_expression
        : typeof cfg.cron === 'string'
          ? cfg.cron
          : '0 9 * * 1-5',
    );
  }, [schedule]);

  if (!schedule) {
    return null;
  }

  const buildTriggerConfig = (): Record<string, unknown> => {
    if (triggerType === 'date') {
      return { run_at: runAtIso.trim() };
    }
    if (triggerType === 'interval') {
      return { minutes: Math.max(1, intervalMinutes) };
    }
    return { cron_expression: cronExpression.trim() };
  };

  const handleValidate = async () => {
    setErrorMsg(null);
    try {
      const res = await apiClient.validateSchedule({
        trigger_type: triggerType,
        trigger_configuration: buildTriggerConfig(),
        timezone: timezone.trim() || 'UTC',
        dst_policy: dstPolicy,
        preview_count: 5,
      });
      setPreview(res);
    } catch (error) {
      setErrorMsg(error instanceof ApiError ? error.message : 'Trigger configuration invalid.');
    }
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setErrorMsg(null);
    setIsSaving(true);
    try {
      const updated = await apiClient.updateSchedule(schedule.id, {
        description: description.trim() || null,
        trigger_type: triggerType,
        trigger_configuration: buildTriggerConfig(),
        timezone: timezone.trim() || 'UTC',
        dst_policy: dstPolicy,
        misfire_policy: misfirePolicy,
        approval_policy: approvalPolicy,
        max_retries: Math.max(0, Math.min(5, maxRetries)),
      });
      showToast({
        title: 'Schedule Updated',
        message: `"${updated.name}" updated cleanly.`,
        variant: 'default',
      });
      onSaved(updated);
      onClose();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to save schedule changes.';
      setErrorMsg(msg);
      showToast({ title: 'Update Failed', message: msg, variant: 'critical' });
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <div
      className="edit-schedule-modal__backdrop motion-backdrop"
      role="presentation"
      onClick={() => {
        if (!isSaving) {
          onClose();
        }
      }}
    >
      <div
        ref={panelRef}
        tabIndex={-1}
        className="edit-schedule-modal__panel motion-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="edit-schedule-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="edit-schedule-modal__header">
          <h2 id="edit-schedule-title">Edit Schedule: {schedule.name}</h2>
          <button
            type="button"
            className="edit-schedule-modal__btn"
            aria-label="Close edit schedule dialog"
            onClick={onClose}
          >
            <CloseIcon />
          </button>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="edit-schedule-modal__field">
          <div className="edit-schedule-modal__grid">
            <div className="edit-schedule-modal__field">
              <label htmlFor="edit-sched-desc">Description</label>
              <input
                id="edit-sched-desc"
                className="edit-schedule-modal__input"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </div>

            <div className="edit-schedule-modal__field">
              <label htmlFor="edit-sched-type">Trigger Type</label>
              <select
                id="edit-sched-type"
                className="edit-schedule-modal__select"
                value={triggerType}
                onChange={(e) => setTriggerType(e.target.value as ScheduleTriggerType)}
              >
                <option value="date">One-Time (Date)</option>
                <option value="interval">Interval</option>
                <option value="cron">Cron</option>
              </select>
            </div>

            {triggerType === 'date' && (
              <div className="edit-schedule-modal__field">
                <label htmlFor="edit-sched-runat">Run At (ISO UTC or Offset)</label>
                <input
                  id="edit-sched-runat"
                  required
                  className="edit-schedule-modal__input mono"
                  placeholder="2026-12-31T09:00:00Z"
                  value={runAtIso}
                  onChange={(e) => setRunAtIso(e.target.value)}
                />
              </div>
            )}

            {triggerType === 'interval' && (
              <div className="edit-schedule-modal__field">
                <label htmlFor="edit-sched-minutes">Every (minutes)</label>
                <input
                  id="edit-sched-minutes"
                  type="number"
                  min={1}
                  className="edit-schedule-modal__input mono"
                  value={intervalMinutes}
                  onChange={(e) => setIntervalMinutes(Number(e.target.value) || 15)}
                />
              </div>
            )}

            {triggerType === 'cron' && (
              <div className="edit-schedule-modal__field">
                <label htmlFor="edit-sched-cron">Cron Expression (5 fields)</label>
                <input
                  id="edit-sched-cron"
                  required
                  className="edit-schedule-modal__input mono"
                  value={cronExpression}
                  onChange={(e) => setCronExpression(e.target.value)}
                />
              </div>
            )}

            <div className="edit-schedule-modal__field">
              <label htmlFor="edit-sched-tz">Timezone (IANA)</label>
              <input
                id="edit-sched-tz"
                className="edit-schedule-modal__input mono"
                value={timezone}
                onChange={(e) => setTimezone(e.target.value)}
              />
            </div>

            <div className="edit-schedule-modal__field">
              <label htmlFor="edit-sched-misfire">Misfire Policy</label>
              <select
                id="edit-sched-misfire"
                className="edit-schedule-modal__select"
                value={misfirePolicy}
                onChange={(e) => setMisfirePolicy(e.target.value as ScheduleMisfirePolicy)}
              >
                <option value="SKIP">SKIP</option>
                <option value="RUN_ONCE_AFTER_RESTART">RUN_ONCE_AFTER_RESTART</option>
                <option value="RUN_IF_WITHIN_GRACE_PERIOD">RUN_IF_WITHIN_GRACE_PERIOD</option>
              </select>
            </div>

            <div className="edit-schedule-modal__field">
              <label htmlFor="edit-sched-dst">DST Resolution Policy</label>
              <select
                id="edit-sched-dst"
                className="edit-schedule-modal__select"
                value={dstPolicy}
                onChange={(e) => setDstPolicy(e.target.value as DSTResolutionPolicy)}
              >
                <option value="EARLIER">EARLIER</option>
                <option value="LATER">LATER</option>
                <option value="SKIP">SKIP</option>
                <option value="RAISE">RAISE</option>
              </select>
            </div>

            <div className="edit-schedule-modal__field">
              <label htmlFor="edit-sched-approval">Approval Policy</label>
              <select
                id="edit-sched-approval"
                className="edit-schedule-modal__select"
                value={approvalPolicy}
                onChange={(e) => setApprovalPolicy(e.target.value as ScheduleApprovalPolicy)}
              >
                <option value="WAIT_FOR_APPROVAL">WAIT_FOR_APPROVAL</option>
                <option value="SKIP_IF_APPROVAL_REQUIRED">SKIP_IF_APPROVAL_REQUIRED</option>
              </select>
            </div>

            <div className="edit-schedule-modal__field">
              <label htmlFor="edit-sched-retries">Max Safe Retries (0-5)</label>
              <input
                id="edit-sched-retries"
                type="number"
                min={0}
                max={5}
                className="edit-schedule-modal__input mono"
                value={maxRetries}
                onChange={(e) => setMaxRetries(Number(e.target.value))}
              />
            </div>
          </div>

          {errorMsg && <div className="edit-schedule-modal__error">{errorMsg}</div>}

          {preview && (
            <div className="edit-schedule-modal__preview mono">
              <span>Valid ({preview.trigger_type}). Upcoming runs:</span>
              {preview.upcoming_runs.map((r) => (
                <span key={r.utc_time}>
                  Local: {r.local_time} · UTC: {r.utc_time}
                </span>
              ))}
            </div>
          )}

          <div className="edit-schedule-modal__actions">
            <button
              type="button"
              className="edit-schedule-modal__btn"
              disabled={isSaving}
              onClick={() => void handleValidate()}
            >
              Validate Preview
            </button>
            <button
              type="submit"
              className="edit-schedule-modal__btn edit-schedule-modal__btn--primary"
              disabled={isSaving}
            >
              {isSaving ? 'Saving...' : 'Save Schedule'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
