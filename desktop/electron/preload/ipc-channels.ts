export const IPC_CHANNELS = {
  APP_GET_INFO: 'app:get-info',
  BACKEND_GET_STATUS: 'backend:get-status',
  BACKEND_CHECK_HEALTH: 'backend:check-health',
  SYSTEM_GET_PLATFORM: 'system:get-platform',
} as const;

export type IpcChannel = (typeof IPC_CHANNELS)[keyof typeof IPC_CHANNELS];
