import type { BackendManager } from '../main/backend-manager';
import { registerAppHandlers } from './app-handlers';
import { registerSystemHandlers } from './system-handlers';

export function registerIpcHandlers(backendManager: BackendManager): void {
  registerAppHandlers(backendManager);
  registerSystemHandlers();
}
