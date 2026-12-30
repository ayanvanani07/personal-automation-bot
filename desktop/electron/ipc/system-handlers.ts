import { ipcMain } from 'electron';

import { showDesktopNotification } from '../main/notification-manager';
import { IPC_CHANNELS } from '../preload/ipc-channels';
import type { DesktopNotificationRequest, PlatformInfo } from '../types/electron';
import { assertTrustedIpcSender } from './security';

function sanitizeNotificationText(value: string, maxLength: number): string {
  return value
    .split('')
    .filter((ch) => {
      const code = ch.charCodeAt(0);
      return code >= 32 && code !== 127;
    })
    .join('')
    .trim()
    .slice(0, maxLength);
}

export function registerSystemHandlers(): void {
  ipcMain.handle(IPC_CHANNELS.SYSTEM_GET_PLATFORM, (event): PlatformInfo => {
    assertTrustedIpcSender(event);
    return {
      platform: process.platform,
      arch: process.arch,
      electronVersion: process.versions.electron ?? 'unknown',
      chromeVersion: process.versions.chrome ?? 'unknown',
      nodeVersion: process.versions.node ?? 'unknown',
    };
  });

  ipcMain.handle(IPC_CHANNELS.SYSTEM_NOTIFY, (event, rawPayload: unknown): boolean => {
    assertTrustedIpcSender(event);
    if (!rawPayload || typeof rawPayload !== 'object') {
      throw new Error('Notification payload must be an object.');
    }
    const candidate = rawPayload as Partial<DesktopNotificationRequest>;
    if (typeof candidate.title !== 'string' || typeof candidate.body !== 'string') {
      throw new Error('Notification payload must include string title and body.');
    }
    const cleanTitle = sanitizeNotificationText(candidate.title, 200);
    const cleanBody = sanitizeNotificationText(candidate.body, 1000);
    if (!cleanTitle) {
      throw new Error('Notification title must not be empty.');
    }
    return showDesktopNotification({
      title: cleanTitle,
      body: cleanBody,
    });
  });
}
