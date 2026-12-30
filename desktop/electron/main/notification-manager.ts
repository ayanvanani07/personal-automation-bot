import { Notification } from 'electron';

import { getMainWindow } from './window';

export interface DesktopNotificationPayload {
  title: string;
  body: string;
}

export function showDesktopNotification(payload: DesktopNotificationPayload): boolean {
  if (!Notification.isSupported()) {
    return false;
  }

  const title = payload.title.trim().slice(0, 120) || 'Personal Automation Bot';
  const body = payload.body.trim().slice(0, 300);

  const notification = new Notification({
    title,
    body,
    silent: false,
  });

  notification.on('click', () => {
    const win = getMainWindow();
    if (win) {
      if (win.isMinimized()) {
        win.restore();
      }
      win.focus();
    }
  });

  notification.show();
  return true;
}
