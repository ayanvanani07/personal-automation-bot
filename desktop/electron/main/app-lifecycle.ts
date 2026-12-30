import { app } from 'electron';

import type { BackendManager } from './backend-manager';
import { createMainWindow, getMainWindow } from './window';

export function initializeAppLifecycle(backendManager: BackendManager): boolean {
  const hasSingleInstanceLock = app.requestSingleInstanceLock();
  if (!hasSingleInstanceLock) {
    app.quit();
    return false;
  }

  app.on('second-instance', () => {
    const existingWindow = getMainWindow();
    if (existingWindow) {
      if (existingWindow.isMinimized()) {
        existingWindow.restore();
      }
      existingWindow.focus();
    }
  });

  app.on('activate', () => {
    if (getMainWindow() === null) {
      void createMainWindow();
    }
  });

  app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') {
      backendManager.stop();
      app.quit();
    }
  });

  app.on('before-quit', () => {
    backendManager.stop();
  });

  app.on('will-quit', () => {
    backendManager.stop();
  });

  return true;
}
