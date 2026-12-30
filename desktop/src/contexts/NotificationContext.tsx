import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react';

import { NotificationContext } from '@/contexts/notification-context';
import { apiClient } from '@/services/api/api-client';
import { electronService } from '@/services/electron/electron-service';
import { websocketClient } from '@/services/websocket/websocket-client';
import type { AppNotificationItem, RealtimeEventMessage } from '@/types/api';

const MAX_NOTIFICATIONS = 80;
const DEDUPE_WINDOW_MS = 4000;

function mapRealtimeEventToNotification(
  event: RealtimeEventMessage,
): Omit<AppNotificationItem, 'id' | 'read' | 'timestamp'> | null {
  const payload = event.payload ?? {};
  switch (event.event_type) {
    case 'approval.requested':
      return {
        eventType: event.event_type,
        category: 'approval',
        title: 'Approval Required',
        message: `${String(payload.action_type ?? 'Protected tool')} waiting for decision.`,
        severity: 'default',
        route: 'approvals',
      };
    case 'execution.completed':
      return {
        eventType: event.event_type,
        category: 'automation',
        title: 'Automation Completed',
        message: `Execution finished (${String(payload.completed_steps ?? '?')} step(s)).`,
        severity: 'default',
        route: 'history',
      };
    case 'execution.failed':
    case 'execution.blocked':
      return {
        eventType: event.event_type,
        category: 'automation',
        title: event.event_type === 'execution.blocked' ? 'Execution Blocked' : 'Automation Failed',
        message: String(payload.error_message ?? 'Check execution details & logs.'),
        severity: 'critical',
        route: 'history',
      };
    case 'schedule.execution_completed':
      return {
        eventType: event.event_type,
        category: 'schedule',
        title: 'Scheduled Workflow Completed',
        message: `Schedule "${String(payload.schedule_name ?? 'Job')}" completed.`,
        severity: 'default',
        route: 'scheduler',
      };
    case 'schedule.execution_failed':
    case 'schedule.approval_required':
      return {
        eventType: event.event_type,
        category: 'schedule',
        title:
          event.event_type === 'schedule.approval_required'
            ? 'Schedule Awaiting Approval'
            : 'Schedule Run Failed',
        message: `Schedule "${String(payload.schedule_name ?? 'Job')}" requires attention.`,
        severity: event.event_type === 'schedule.execution_failed' ? 'critical' : 'default',
        route: 'scheduler',
      };
    case 'integration.connected':
    case 'integration.disconnected':
    case 'integration.connection_failed':
    case 'integration.token_expired':
      return {
        eventType: event.event_type,
        category: 'integration',
        title: `Integration: ${String(payload.provider ?? 'service')}`,
        message:
          event.event_type === 'integration.connected'
            ? `Connected ${String(payload.account_identifier ?? 'account')}.`
            : event.event_type === 'integration.disconnected'
              ? `Disconnected ${String(payload.account_identifier ?? 'account')}.`
              : String(payload.reason ?? 'Integration authentication requires attention.'),
        severity:
          event.event_type === 'integration.connection_failed' ||
          event.event_type === 'integration.token_expired'
            ? 'critical'
            : 'default',
        route: 'integrations',
      };
    case 'memory.extracted':
    case 'memory.deleted':
      return {
        eventType: event.event_type,
        category: 'memory',
        title: event.event_type === 'memory.extracted' ? 'Memory Candidate Extracted' : 'Memory Removed',
        message:
          event.event_type === 'memory.extracted'
            ? `Extracted ${String(payload.extracted_count ?? 1)} candidate(s) awaiting review.`
            : 'Memory item removed cleanly from index.',
        severity: 'default',
        route: 'memory',
      };
    case 'workflow.recommendation_created':
    case 'workflow.pattern_detected':
      return {
        eventType: event.event_type,
        category: 'workflow',
        title:
          event.event_type === 'workflow.recommendation_created'
            ? 'New Workflow Recommendation'
            : 'Recurring Pattern Detected',
        message: String(payload.title ?? `Observed across ${String(payload.execution_count ?? 'multiple')} runs.`),
        severity: 'default',
        route: 'workflow-intelligence',
      };
    case 'ai.provider_connection_failed':
    case 'ai.provider_quota_exhausted':
    case 'ai.orchestration_failed':
      return {
        eventType: event.event_type,
        category: 'system',
        title: 'AI Runtime Notice',
        message: `Stage ${String(payload.stage ?? payload.provider_id ?? 'ai')}: ${String(payload.error_code ?? payload.status ?? 'unavailable')}.`,
        severity: 'critical',
        route: 'settings',
      };
    default:
      return null;
  }
}

export function NotificationProvider({ children }: { children: ReactNode }) {
  const [notifications, setNotifications] = useState<AppNotificationItem[]>([]);
  const [desktopAlertsEnabled, setDesktopAlertsEnabledState] = useState(true);
  const recentDedupeRef = useRef<Map<string, number>>(new Map());

  useEffect(() => {
    void apiClient
      .listSettings(50, 0)
      .then((res) => {
        const match = res.items.find((s) => s.key === 'notifications.desktop');
        if (match && match.value !== null) {
          setDesktopAlertsEnabledState(match.value.toLowerCase() !== 'false');
        }
      })
      .catch(() => {});
  }, []);

  const setDesktopAlertsEnabled = useCallback((enabled: boolean) => {
    setDesktopAlertsEnabledState(enabled);
    void apiClient
      .putSetting('notifications.desktop', {
        value: enabled ? 'true' : 'false',
        value_type: 'boolean',
        description: 'Deliver native Electron OS notifications for high-priority events.',
      })
      .catch(() => {});
  }, []);

  const pushNotification = useCallback(
    (item: Omit<AppNotificationItem, 'id' | 'read' | 'timestamp'>) => {
      const nowMs = Date.now();
      const dedupeKey = `${item.eventType}::${item.title}::${item.message}`;
      const lastSeen = recentDedupeRef.current.get(dedupeKey);
      if (lastSeen && nowMs - lastSeen < DEDUPE_WINDOW_MS) {
        return;
      }
      recentDedupeRef.current.set(dedupeKey, nowMs);
      if (recentDedupeRef.current.size > 150) {
        for (const [k, ts] of recentDedupeRef.current.entries()) {
          if (nowMs - ts > DEDUPE_WINDOW_MS * 3) {
            recentDedupeRef.current.delete(k);
          }
        }
      }

      const id = `${nowMs}-${Math.random().toString(16).slice(2, 8)}`;
      const entry: AppNotificationItem = {
        ...item,
        id,
        read: false,
        timestamp: new Date(nowMs).toISOString(),
      };
      setNotifications((prev) => [entry, ...prev].slice(0, MAX_NOTIFICATIONS));

      if (desktopAlertsEnabled && (item.severity === 'critical' || item.category === 'approval')) {
        void electronService
          .showNotification({
            title: item.title,
            body: item.message,
          })
          .catch(() => {});
      }
    },
    [desktopAlertsEnabled],
  );

  useEffect(() => {
    const unsubscribe = websocketClient.subscribe((event) => {
      const mapped = mapRealtimeEventToNotification(event);
      if (mapped) {
        pushNotification(mapped);
      }
    });
    return unsubscribe;
  }, [pushNotification]);

  const markAsRead = useCallback((id: string) => {
    setNotifications((prev) => prev.map((n) => (n.id === id ? { ...n, read: true } : n)));
  }, []);

  const markAllAsRead = useCallback(() => {
    setNotifications((prev) => prev.map((n) => (n.read ? n : { ...n, read: true })));
  }, []);

  const clearNotifications = useCallback(() => {
    setNotifications([]);
  }, []);

  const unreadCount = notifications.reduce((acc, item) => acc + (item.read ? 0 : 1), 0);

  return (
    <NotificationContext.Provider
      value={{
        notifications,
        unreadCount,
        desktopAlertsEnabled,
        setDesktopAlertsEnabled,
        markAsRead,
        markAllAsRead,
        clearNotifications,
        pushNotification,
      }}
    >
      {children}
    </NotificationContext.Provider>
  );
}
