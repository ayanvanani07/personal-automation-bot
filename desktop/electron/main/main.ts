import { app } from 'electron';

import { registerIpcHandlers } from '../ipc/ipc-handlers';
import { initializeAppLifecycle } from './app-lifecycle';
import { BackendManager } from './backend-manager';
import { setupApplicationMenu } from './menu-manager';
import { createMainWindow } from './window';

const backendManager = new BackendManager();

if (initializeAppLifecycle(backendManager)) {
  void app.whenReady().then(async () => {
    registerIpcHandlers(backendManager);
    setupApplicationMenu();
    await backendManager.prepareEndpoint();
    void backendManager.initialize();
    await createMainWindow();
  });
}
