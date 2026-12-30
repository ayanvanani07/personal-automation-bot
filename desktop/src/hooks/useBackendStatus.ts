import { useCallback, useEffect, useState } from 'react';

import { apiClient } from '@/services/api/api-client';
import { configureRuntimeBackendBaseUrl } from '@/services/api/api-config';
import { ApiError } from '@/services/api/api-errors';
import { electronService } from '@/services/electron/electron-service';
import type { HealthResponse, SystemStatusResponse } from '@/types/api';

import type { AppInfo, BackendStatus, PlatformInfo } from '../../electron/types/electron';

export type ConnectionIndicatorState = 'connected' | 'connecting' | 'disconnected' | 'error';

export interface BackendDiagnostics {
  connectionState: ConnectionIndicatorState;
  health: HealthResponse | null;
  systemStatus: SystemStatusResponse | null;
  appInfo: AppInfo | null;
  platformInfo: PlatformInfo | null;
  electronBackendStatus: BackendStatus | null;
  isElectronRuntime: boolean;
  errorMessage: string | null;
  isRefreshing: boolean;
  lastUpdatedAt: string | null;
  refresh: () => Promise<void>;
  restartBackend: () => Promise<void>;
}

const POLL_INTERVAL_MS = 15000;
const CONNECTING_POLL_INTERVAL_MS = 1000;

export function useBackendStatus(): BackendDiagnostics {
  const isElectronRuntime = electronService.isElectron();

  const [connectionState, setConnectionState] = useState<ConnectionIndicatorState>('connecting');
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [systemStatus, setSystemStatus] = useState<SystemStatusResponse | null>(null);
  const [appInfo, setAppInfo] = useState<AppInfo | null>(null);
  const [platformInfo, setPlatformInfo] = useState<PlatformInfo | null>(null);
  const [electronBackendStatus, setElectronBackendStatus] = useState<BackendStatus | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [isRefreshing, setIsRefreshing] = useState<boolean>(false);
  const [lastUpdatedAt, setLastUpdatedAt] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setIsRefreshing(true);

    const [ipcApp, ipcPlatform, ipcBackend] = await Promise.all([
      electronService.getAppInfo().catch(() => null),
      electronService.getPlatformInfo().catch(() => null),
      electronService.checkBackendHealth().catch(() => null),
    ]);

    setAppInfo(ipcApp);
    setPlatformInfo(ipcPlatform);
    setElectronBackendStatus(ipcBackend);
    if (ipcBackend?.baseUrl) {
      configureRuntimeBackendBaseUrl(ipcBackend.baseUrl);
    }

    try {
      const [healthPayload, systemPayload] = await Promise.all([
        apiClient.getHealth(),
        apiClient.getSystemStatus(),
      ]);

      setHealth(healthPayload);
      setSystemStatus(systemPayload);
      setConnectionState(healthPayload.status === 'ok' ? 'connected' : 'error');
      setErrorMessage(
        healthPayload.status === 'ok' ? null : 'Backend reported degraded database state.',
      );
      setLastUpdatedAt(new Date().toLocaleTimeString());
    } catch (error) {
      const apiErr = error instanceof ApiError ? error : null;
      setHealth(null);
      setSystemStatus(null);
      if (ipcBackend?.state === 'connecting') {
        setConnectionState('connecting');
        setErrorMessage(ipcBackend.message);
      } else {
        setConnectionState(ipcBackend?.state === 'error' ? 'error' : apiErr?.isNetworkError ? 'disconnected' : 'error');
        setErrorMessage(
          ipcBackend?.state === 'error'
            ? ipcBackend.message
            : (apiErr?.message ?? 'Unable to reach FastAPI backend.'),
        );
      }
      setLastUpdatedAt(new Date().toLocaleTimeString());
    } finally {
      setIsRefreshing(false);
    }
  }, []);

  const restartBackend = useCallback(async () => {
    if (!isElectronRuntime) {
      await refresh();
      return;
    }
    setIsRefreshing(true);
    setConnectionState('connecting');
    try {
      const nextStatus = await electronService.restartBackend();
      if (nextStatus?.baseUrl) {
        configureRuntimeBackendBaseUrl(nextStatus.baseUrl);
      }
      setElectronBackendStatus(nextStatus);
    } finally {
      await refresh();
    }
  }, [isElectronRuntime, refresh]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    const interval =
      connectionState === 'connecting' ? CONNECTING_POLL_INTERVAL_MS : POLL_INTERVAL_MS;
    const timer = window.setInterval(() => {
      void refresh();
    }, interval);

    return () => {
      window.clearInterval(timer);
    };
  }, [refresh, connectionState]);

  return {
    connectionState,
    health,
    systemStatus,
    appInfo,
    platformInfo,
    electronBackendStatus,
    isElectronRuntime,
    errorMessage,
    isRefreshing,
    lastUpdatedAt,
    refresh,
    restartBackend,
  };
}
