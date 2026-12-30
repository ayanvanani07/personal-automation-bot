import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { app, type IpcMainInvokeEvent } from 'electron';

const ALLOWED_DEV_ORIGINS = new Set(['http://127.0.0.1:5173', 'http://localhost:5173']);

function isPackagedIndexFileUrl(rawUrl: string): boolean {
  try {
    const parsed = new URL(rawUrl);
    if (parsed.protocol !== 'file:') {
      return false;
    }
    const expectedPath = path.resolve(__dirname, '../dist/index.html');
    const expectedUrl = pathToFileURL(expectedPath);
    return decodeURIComponent(parsed.pathname).toLowerCase() === decodeURIComponent(expectedUrl.pathname).toLowerCase();
  } catch {
    return false;
  }
}

function getNormalizedOrigin(rawUrl: string): string | null {
  try {
    return new URL(rawUrl).origin.toLowerCase();
  } catch {
    return null;
  }
}

export function assertTrustedIpcSender(event: IpcMainInvokeEvent): void {
  const frameUrl = event.senderFrame?.url ?? '';

  if (app.isPackaged) {
    if (isPackagedIndexFileUrl(frameUrl)) {
      return;
    }
    throw new Error(`Rejected untrusted IPC sender origin: '${frameUrl || 'unknown'}'`);
  }

  if (frameUrl.startsWith('file://') && isPackagedIndexFileUrl(frameUrl)) {
    return;
  }

  const origin = getNormalizedOrigin(frameUrl);
  if (origin) {
    const devUrl = process.env.VITE_DEV_SERVER_URL;
    const devOrigin = devUrl ? getNormalizedOrigin(devUrl) : null;
    if ((devOrigin && origin === devOrigin) || ALLOWED_DEV_ORIGINS.has(origin)) {
      return;
    }
  }

  throw new Error(`Rejected untrusted IPC sender origin: '${frameUrl || 'unknown'}'`);
}
