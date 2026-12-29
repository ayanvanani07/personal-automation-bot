import { contextBridge } from 'electron';

import { apiBridge } from './api-bridge';

if (process.contextIsolated) {
  contextBridge.exposeInMainWorld('electronAPI', apiBridge);
} else {
  throw new Error('Context isolation must be enabled for preload bridge exposure.');
}
