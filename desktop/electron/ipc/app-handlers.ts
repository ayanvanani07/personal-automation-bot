import { app, ipcMain } from 'electron';

import type { BackendManager } from '../main/backend-manager';
import { IPC_CHANNELS } from '../preload/ipc-channels';
import type { AppInfo } from '../types/electron';
import { assertTrustedIpcSender } from './security';

export function registerAppHandlers(backendManager: BackendManager): void {
  ipcMain.handle(IPC_CHANNELS.APP_GET_INFO, (event): AppInfo => {
    assertTrustedIpcSender(event);
    return {
      name: app.getName(),
      version: app.getVersion(),
      isPackaged: app.isPackaged,
    };
  });

  ipcMain.handle(IPC_CHANNELS.BACKEND_GET_STATUS, (event) => {
    assertTrustedIpcSender(event);
    return backendManager.getStatus();
  });

  ipcMain.handle(IPC_CHANNELS.BACKEND_CHECK_HEALTH, async (event) => {
    assertTrustedIpcSender(event);
    return backendManager.checkHealth();
  });

  ipcMain.handle(IPC_CHANNELS.BACKEND_RESTART, async (event) => {
    assertTrustedIpcSender(event);
    return backendManager.restart();
  });
}
