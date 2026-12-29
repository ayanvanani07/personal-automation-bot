import type { AppInfo, BackendStatus, PlatformInfo } from '../../../electron/types/electron';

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

  async getPlatformInfo(): Promise<PlatformInfo | null> {
    if (!window.electronAPI) {
      return null;
    }
    return window.electronAPI.getPlatformInfo();
  },
};
