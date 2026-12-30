import { useEffect, useState } from 'react';

import type { ActiveRouteId } from '@/constants/app';
import { useNotifications } from '@/hooks/useNotifications';
import type { AppNotificationCategory } from '@/types/api';

import './NotificationCenter.css';

interface NotificationCenterProps {
  open: boolean;
  onClose: () => void;
  onNavigate: (routeId: ActiveRouteId) => void;
}

const CATEGORY_FILTERS: Array<{ label: string; value: AppNotificationCategory | 'all' }> = [
  { label: 'All', value: 'all' },
  { label: 'Approvals', value: 'approval' },
  { label: 'Automations', value: 'automation' },
  { label: 'Schedules', value: 'schedule' },
  { label: 'Integrations', value: 'integration' },
  { label: 'Memory', value: 'memory' },
  { label: 'Workflows', value: 'workflow' },
  { label: 'System', value: 'system' },
];

export function NotificationCenter({ open, onClose, onNavigate }: NotificationCenterProps) {
  const {
    notifications,
    unreadCount,
    markAsRead,
    markAllAsRead,
    clearNotifications,
  } = useNotifications();
  const [category, setCategory] = useState<AppNotificationCategory | 'all'>('all');

  useEffect(() => {
    if (!open) {
      return;
    }
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', handleKey);
    return () => window.removeEventListener('keydown', handleKey);
  }, [open, onClose]);

  if (!open) {
    return null;
  }

  const visible =
    category === 'all'
      ? notifications
      : notifications.filter((item) => item.category === category);

  return (
    <section
      className="notif-center"
      role="dialog"
      aria-label="Notification Center"
    >
      <header className="notif-center__header">
        <h2>Notifications ({unreadCount} unread)</h2>
        <div className="notif-center__actions">
          <button
            type="button"
            className="ui-btn"
            disabled={unreadCount === 0}
            onClick={markAllAsRead}
          >
            Mark All Read
          </button>
          <button
            type="button"
            className="ui-btn"
            disabled={notifications.length === 0}
            onClick={clearNotifications}
          >
            Clear
          </button>
          <button type="button" className="ui-btn" onClick={onClose} aria-label="Close notifications">
            ×
          </button>
        </div>
      </header>

      <div className="notif-center__filters" role="tablist" aria-label="Filter notifications">
        {CATEGORY_FILTERS.map((opt) => (
          <button
            key={opt.value}
            type="button"
            role="tab"
            aria-selected={category === opt.value}
            className={`notif-center__chip ${
              category === opt.value ? 'notif-center__chip--active' : ''
            }`}
            onClick={() => setCategory(opt.value)}
          >
            {opt.label}
          </button>
        ))}
      </div>

      <div className="notif-center__list">
        {visible.length === 0 ? (
          <p className="ui-empty__message">
            No notifications in this category yet. Real-time WebSocket activity alerts appear here
            automatically.
          </p>
        ) : (
          visible.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`notif-center__item ${
                !item.read ? 'notif-center__item--unread' : ''
              } ${item.severity === 'critical' ? 'notif-center__item--critical' : ''}`}
              onClick={() => {
                markAsRead(item.id);
                if (item.route) {
                  onNavigate(item.route);
                  onClose();
                }
              }}
            >
              <div className="notif-center__item-top">
                <span className="notif-center__title">{item.title}</span>
                <span className="mono">{item.category.toUpperCase()}</span>
              </div>
              <p className="notif-center__msg">{item.message}</p>
              <div className="notif-center__meta mono">
                <span>{new Date(item.timestamp).toLocaleTimeString()}</span>
                <span>{item.read ? 'Read' : 'Unread · Open'}</span>
              </div>
            </button>
          ))
        )}
      </div>
    </section>
  );
}
