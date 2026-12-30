import path from 'node:path';
import { BrowserWindow, shell } from 'electron';

let mainWindow: BrowserWindow | null = null;

function isSafeExternalUrl(targetUrl: string): boolean {
  try {
    const parsed = new URL(targetUrl);
    return parsed.protocol === 'https:' || parsed.protocol === 'http:';
  } catch {
    return false;
  }
}

export function getMainWindow(): BrowserWindow | null {
  return mainWindow;
}

export async function createMainWindow(): Promise<BrowserWindow> {
  const preloadPath = path.join(__dirname, 'preload.cjs');
  const devServerUrl = process.env.VITE_DEV_SERVER_URL;

  const window = new BrowserWindow({
    width: 1280,
    height: 820,
    minWidth: 960,
    minHeight: 640,
    show: false,
    title: 'Personal Automation Bot',
    backgroundColor: '#111111',
    webPreferences: {
      preload: preloadPath,
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
    },
  });

  window.once('ready-to-show', () => {
    window.show();
  });

  window.on('closed', () => {
    if (mainWindow === window) {
      mainWindow = null;
    }
  });

  window.webContents.setWindowOpenHandler(({ url }) => {
    if (isSafeExternalUrl(url)) {
      void shell.openExternal(url);
    }
    return { action: 'deny' };
  });

  window.webContents.on('will-navigate', (event, targetUrl) => {
    const allowedPrefixes = [
      ...(devServerUrl ? [devServerUrl] : []),
      'http://127.0.0.1:5173',
      'http://localhost:5173',
      'file://',
    ];
    if (!allowedPrefixes.some((prefix) => targetUrl.startsWith(prefix))) {
      event.preventDefault();
    }
  });

  mainWindow = window;

  if (devServerUrl) {
    await window.loadURL(devServerUrl);
  } else {
    const indexHtmlPath = path.join(__dirname, '../dist/index.html');
    await window.loadFile(indexHtmlPath);
  }

  return window;
}
