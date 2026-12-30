import { ipcMain } from 'electron';

import { showDesktopNotification } from '../main/notification-manager';
import { IPC_CHANNELS } from '../preload/ipc-channels';
import type { DesktopNotificationRequest, PlatformInfo } from '../types/electron';
import { assertTrustedIpcSender } from './security';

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
    return showDesktopNotification({
      title: candidate.title,
      body: candidate.body,
    });
  });
}
