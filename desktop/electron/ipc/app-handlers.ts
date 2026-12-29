import { app, ipcMain } from 'electron';

import type { BackendManager } from '../main/backend-manager';
import { IPC_CHANNELS } from '../preload/ipc-channels';
import type { AppInfo } from '../types/electron';

export function registerAppHandlers(backendManager: BackendManager): void {
  ipcMain.handle(IPC_CHANNELS.APP_GET_INFO, (): AppInfo => {
    return {
      name: app.getName(),
      version: app.getVersion(),
      isPackaged: app.isPackaged,
    };
  });

  ipcMain.handle(IPC_CHANNELS.BACKEND_GET_STATUS, () => {
    return backendManager.getStatus();
  });

  ipcMain.handle(IPC_CHANNELS.BACKEND_CHECK_HEALTH, async () => {
    return backendManager.checkHealth();
  });
}
