import type {
  AppInfo,
  BackendStatus,
  DesktopNotificationRequest,
  ElectronMenuCommand,
  PlatformInfo,
} from '../../../electron/types/electron';

export const electronService = {
  isElectron(): boolean {
    return typeof window !== 'undefined' && window.electronAPI !== undefined;
  },

  async getAppInfo(): Promise<AppInfo | null> {
    if (!window.electronAPI) {
      return null;
    }
    return window.electronAPI.getAppInfo();
  },

  async getBackendStatus(): Promise<BackendStatus | null> {
    if (!window.electronAPI) {
      return null;
    }
    return window.electronAPI.getBackendStatus();
  },

  async checkBackendHealth(): Promise<BackendStatus | null> {
    if (!window.electronAPI) {
      return null;
    }
    return window.electronAPI.checkBackendHealth();
  },

  async restartBackend(): Promise<BackendStatus | null> {
    if (!window.electronAPI) {
      return null;
    }
    return window.electronAPI.restartBackend();
  },

  async getPlatformInfo(): Promise<PlatformInfo | null> {
    if (!window.electronAPI) {
      return null;
    }
    return window.electronAPI.getPlatformInfo();
  },

  async showNotification(payload: DesktopNotificationRequest): Promise<boolean> {
    if (!window.electronAPI) {
      return false;
    }
    return window.electronAPI.showNotification(payload);
  },

  onMenuCommand(listener: (command: ElectronMenuCommand) => void): () => void {
    if (!window.electronAPI) {
      return () => {};
    }
    return window.electronAPI.onMenuCommand(listener);
  },
};
