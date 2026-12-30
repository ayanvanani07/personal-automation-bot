export interface AppInfo {
  name: string;
  version: string;
  isPackaged: boolean;
}

export type BackendConnectionState = 'connected' | 'connecting' | 'disconnected' | 'error';

export interface BackendStatus {
  state: BackendConnectionState;
  baseUrl: string;
  wsBaseUrl: string;
  port: number;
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

export interface DesktopNotificationRequest {
  title: string;
  body: string;
}

export type ElectronMenuCommand =
  | 'command:palette'
  | 'command:notifications'
  | 'nav:dashboard'
  | 'nav:assistant'
  | 'nav:automations'
  | 'nav:browser'
  | 'nav:scheduler'
  | 'nav:integrations'
  | 'nav:memory'
  | 'nav:workflow-intelligence'
  | 'nav:approvals'
  | 'nav:tools'
  | 'nav:history'
  | 'nav:settings';

export interface ElectronAPI {
  getAppInfo: () => Promise<AppInfo>;
  getBackendStatus: () => Promise<BackendStatus>;
  checkBackendHealth: () => Promise<BackendStatus>;
  restartBackend: () => Promise<BackendStatus>;
  getPlatformInfo: () => Promise<PlatformInfo>;
  showNotification: (payload: DesktopNotificationRequest) => Promise<boolean>;
  onMenuCommand: (listener: (command: ElectronMenuCommand) => void) => () => void;
}

declare global {
  interface Window {
    electronAPI?: ElectronAPI;
  }
}
