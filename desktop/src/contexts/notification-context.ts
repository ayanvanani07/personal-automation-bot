import { createContext } from 'react';

import type { AppNotificationItem } from '@/types/api';

export interface NotificationContextValue {
  notifications: AppNotificationItem[];
  unreadCount: number;
  desktopAlertsEnabled: boolean;
  setDesktopAlertsEnabled: (enabled: boolean) => void;
  markAsRead: (id: string) => void;
  markAllAsRead: () => void;
  clearNotifications: () => void;
  pushNotification: (
    item: Omit<AppNotificationItem, 'id' | 'read' | 'timestamp'>,
  ) => void;
}

export const NotificationContext = createContext<NotificationContextValue | null>(null);
