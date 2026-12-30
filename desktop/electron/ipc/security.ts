import { app, type IpcMainInvokeEvent } from 'electron';

const ALLOWED_DEV_PREFIXES = ['http://127.0.0.1:5173', 'http://localhost:5173'];

export function assertTrustedIpcSender(event: IpcMainInvokeEvent): void {
  const frameUrl = event.senderFrame?.url ?? '';

  if (frameUrl.startsWith('file://')) {
    return;
  }

  if (!app.isPackaged) {
    const devUrl = process.env.VITE_DEV_SERVER_URL;
    if (devUrl && frameUrl.startsWith(devUrl)) {
      return;
    }
    if (ALLOWED_DEV_PREFIXES.some((prefix) => frameUrl.startsWith(prefix))) {
      return;
    }
  }

  throw new Error(`Rejected untrusted IPC sender origin: '${frameUrl || 'unknown'}'`);
}
