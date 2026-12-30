import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { BrowserWindow, session, shell } from 'electron';
import { app } from 'electron';

let mainWindow: BrowserWindow | null = null;
let permissionsHardened = false;

function isSafeExternalUrl(targetUrl: string): boolean {
  try {
    const parsed = new URL(targetUrl);
    return parsed.protocol === 'https:' || parsed.protocol === 'http:';
  } catch {
    return false;
  }
}

function resolveWindowIconPath(): string | undefined {
  const candidates = [
    path.join(__dirname, '../dist/icon.png'),
    path.join(__dirname, '../public/icon.png'),
    path.join(__dirname, '../dist/icon.ico'),
    path.join(__dirname, '../public/icon.ico'),
  ];
  return candidates.find((candidate) => fs.existsSync(candidate));
}

function hardenDefaultSessionPermissions(): void {
  if (permissionsHardened) {
    return;
  }
  permissionsHardened = true;
  session.defaultSession.setPermissionRequestHandler((_webContents, _permission, callback) => {
    callback(false);
  });
  session.defaultSession.setPermissionCheckHandler(() => false);
}

export function getMainWindow(): BrowserWindow | null {
  return mainWindow;
}

export async function createMainWindow(): Promise<BrowserWindow> {
  hardenDefaultSessionPermissions();

  const preloadPath = path.join(__dirname, 'preload.cjs');
  const devServerUrl = !app.isPackaged ? process.env.VITE_DEV_SERVER_URL : undefined;
  const iconPath = resolveWindowIconPath();

  const window = new BrowserWindow({
    width: 1280,
    height: 820,
    minWidth: 960,
    minHeight: 640,
    show: false,
    title: 'Personal Automation Bot',
    backgroundColor: '#111111',
    ...(iconPath ? { icon: iconPath } : {}),
    webPreferences: {
      preload: preloadPath,
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
      allowRunningInsecureContent: false,
      webviewTag: false,
      devTools: !app.isPackaged,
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

  window.webContents.on('will-attach-webview', (event) => {
    event.preventDefault();
  });

  window.webContents.on('will-navigate', (event, targetUrl) => {
    const packagedIndexUrl = pathToFileURL(path.resolve(__dirname, '../dist/index.html'));
    const isPackagedFile = (() => {
      try {
        const parsed = new URL(targetUrl);
        return (
          parsed.protocol === 'file:' &&
          decodeURIComponent(parsed.pathname).toLowerCase() ===
            decodeURIComponent(packagedIndexUrl.pathname).toLowerCase()
        );
      } catch {
        return false;
      }
    })();

    if (app.isPackaged) {
      if (!isPackagedFile) {
        event.preventDefault();
      }
      return;
    }

    if (isPackagedFile) {
      return;
    }

    try {
      const targetOrigin = new URL(targetUrl).origin.toLowerCase();
      const allowedOrigins = new Set<string>(['http://127.0.0.1:5173', 'http://localhost:5173']);
      if (devServerUrl) {
        try {
          allowedOrigins.add(new URL(devServerUrl).origin.toLowerCase());
        } catch {
          // Ignore invalid dev server URL
        }
      }
      if (!allowedOrigins.has(targetOrigin)) {
        event.preventDefault();
      }
    } catch {
      event.preventDefault();
    }
  });

  if (app.isPackaged) {
    window.webContents.on('before-input-event', (event, input) => {
      const key = input.key.toLowerCase();
      const devtoolsShortcut =
        key === 'f12' || ((input.control || input.meta) && input.shift && key === 'i');
      if (devtoolsShortcut) {
        event.preventDefault();
      }
    });
  }

  mainWindow = window;

  if (devServerUrl) {
    await window.loadURL(devServerUrl);
  } else {
    const indexHtmlPath = path.join(__dirname, '../dist/index.html');
    await window.loadFile(indexHtmlPath);
  }

  return window;
}
