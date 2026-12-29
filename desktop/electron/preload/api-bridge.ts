import { ipcRenderer } from 'electron';

import type { AppInfo, BackendStatus, ElectronAPI, PlatformInfo } from '../types/electron';
import { IPC_CHANNELS } from './ipc-channels';

export const apiBridge: ElectronAPI = {
  getAppInfo: (): Promise<AppInfo> => ipcRenderer.invoke(IPC_CHANNELS.APP_GET_INFO),
  getBackendStatus: (): Promise<BackendStatus> =>
    ipcRenderer.invoke(IPC_CHANNELS.BACKEND_GET_STATUS),
  checkBackendHealth: (): Promise<BackendStatus> =>
    ipcRenderer.invoke(IPC_CHANNELS.BACKEND_CHECK_HEALTH),
  getPlatformInfo: (): Promise<PlatformInfo> =>
    ipcRenderer.invoke(IPC_CHANNELS.SYSTEM_GET_PLATFORM),
};
