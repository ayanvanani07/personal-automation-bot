import { ipcMain } from 'electron';

import { IPC_CHANNELS } from '../preload/ipc-channels';
import type { PlatformInfo } from '../types/electron';

export function registerSystemHandlers(): void {
  ipcMain.handle(IPC_CHANNELS.SYSTEM_GET_PLATFORM, (): PlatformInfo => {
    return {
      platform: process.platform,
      arch: process.arch,
      electronVersion: process.versions.electron ?? 'unknown',
      chromeVersion: process.versions.chrome ?? 'unknown',
      nodeVersion: process.versions.node ?? 'unknown',
    };
  });
}
