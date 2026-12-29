export interface AppInfo {
  name: string;
  version: string;
  isPackaged: boolean;
}

export type BackendConnectionState = 'connected' | 'connecting' | 'disconnected' | 'error';

export interface BackendStatus {
  state: BackendConnectionState;
  baseUrl: string;
  managedByElectron: boolean;
  message: string;
  lastCheckedAt: string | null;
}

export interface PlatformInfo {
  platform: string;
  arch: string;
  electronVersion: string;
  chromeVersion: string;
  nodeVersion: string;
}

export interface ElectronAPI {
  getAppInfo: () => Promise<AppInfo>;
  getBackendStatus: () => Promise<BackendStatus>;
  checkBackendHealth: () => Promise<BackendStatus>;
  getPlatformInfo: () => Promise<PlatformInfo>;
}

declare global {
  interface Window {
    electronAPI?: ElectronAPI;
  }
}
