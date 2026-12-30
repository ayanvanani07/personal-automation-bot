export const IPC_CHANNELS = {
  APP_GET_INFO: 'app:get-info',
  BACKEND_GET_STATUS: 'backend:get-status',
  BACKEND_CHECK_HEALTH: 'backend:check-health',
  BACKEND_RESTART: 'backend:restart',
  SYSTEM_GET_PLATFORM: 'system:get-platform',
  SYSTEM_NOTIFY: 'system:notify',
  APP_MENU_COMMAND: 'app:menu-command',
} as const;

export type IpcChannel = (typeof IPC_CHANNELS)[keyof typeof IPC_CHANNELS];
