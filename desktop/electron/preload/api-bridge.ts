import { ipcRenderer, type IpcRendererEvent } from 'electron';

import type {
  AppInfo,
  BackendStatus,
  DesktopNotificationRequest,
  ElectronAPI,
  ElectronMenuCommand,
  PlatformInfo,
} from '../types/electron';
import { IPC_CHANNELS } from './ipc-channels';

const ALLOWED_MENU_COMMANDS = new Set<string>([
  'command:palette',
  'command:notifications',
  'nav:dashboard',
  'nav:assistant',
  'nav:automations',
  'nav:browser',
  'nav:scheduler',
  'nav:integrations',
  'nav:memory',
  'nav:workflow-intelligence',
  'nav:approvals',
  'nav:tools',
  'nav:history',
  'nav:settings',
]);

export const apiBridge: ElectronAPI = {
  getAppInfo: (): Promise<AppInfo> => ipcRenderer.invoke(IPC_CHANNELS.APP_GET_INFO),
  getBackendStatus: (): Promise<BackendStatus> =>
    ipcRenderer.invoke(IPC_CHANNELS.BACKEND_GET_STATUS),
  checkBackendHealth: (): Promise<BackendStatus> =>
    ipcRenderer.invoke(IPC_CHANNELS.BACKEND_CHECK_HEALTH),
  restartBackend: (): Promise<BackendStatus> =>
    ipcRenderer.invoke(IPC_CHANNELS.BACKEND_RESTART),
  getPlatformInfo: (): Promise<PlatformInfo> =>
    ipcRenderer.invoke(IPC_CHANNELS.SYSTEM_GET_PLATFORM),
  showNotification: (payload: DesktopNotificationRequest): Promise<boolean> =>
    ipcRenderer.invoke(IPC_CHANNELS.SYSTEM_NOTIFY, payload),
  onMenuCommand: (listener: (command: ElectronMenuCommand) => void): (() => void) => {
    const handler = (_event: IpcRendererEvent, command: unknown) => {
      if (typeof command === 'string' && ALLOWED_MENU_COMMANDS.has(command)) {
        listener(command as ElectronMenuCommand);
      }
    };
    ipcRenderer.on(IPC_CHANNELS.APP_MENU_COMMAND, handler);
    return () => {
      ipcRenderer.removeListener(IPC_CHANNELS.APP_MENU_COMMAND, handler);
    };
  },
};
