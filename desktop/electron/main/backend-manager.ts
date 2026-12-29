import { ChildProcess, spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { app } from 'electron';

import type { BackendStatus } from '../types/electron';

const DEFAULT_BACKEND_HOST = '127.0.0.1';
const DEFAULT_BACKEND_PORT = 8000;

export class BackendManager {
  private readonly baseUrl: string;
  private process: ChildProcess | null = null;
  private status: BackendStatus;

  constructor(baseUrl?: string) {
    this.baseUrl =
      baseUrl ??
      process.env.BACKEND_BASE_URL ??
      `http://${DEFAULT_BACKEND_HOST}:${DEFAULT_BACKEND_PORT}`;
    this.status = {
      state: 'disconnected',
      baseUrl: this.baseUrl,
      managedByElectron: false,
      message: 'Backend check has not run yet.',
      lastCheckedAt: null,
    };
  }

  public getStatus(): BackendStatus {
    return { ...this.status };
  }

  public async checkHealth(): Promise<BackendStatus> {
    const checkedAt = new Date().toISOString();
    try {
      const response = await fetch(`${this.baseUrl}/api/v1/health`, {
        method: 'GET',
        signal: AbortSignal.timeout(2500),
      });

      if (response.ok) {
        this.status = {
          state: 'connected',
          baseUrl: this.baseUrl,
          managedByElectron: this.process !== null,
          message: 'FastAPI backend is healthy.',
          lastCheckedAt: checkedAt,
        };
      } else {
        this.status = {
          state: 'error',
          baseUrl: this.baseUrl,
          managedByElectron: this.process !== null,
          message: `Backend health endpoint returned HTTP ${response.status}.`,
          lastCheckedAt: checkedAt,
        };
      }
    } catch (error) {
      const detail = error instanceof Error ? error.message : 'Connection refused';
      this.status = {
        state: 'disconnected',
        baseUrl: this.baseUrl,
        managedByElectron: this.process !== null,
        message: `Backend unreachable: ${detail}`,
        lastCheckedAt: checkedAt,
      };
    }
    return this.getStatus();
  }

  public async initialize(): Promise<BackendStatus> {
    const current = await this.checkHealth();
    if (current.state === 'connected') {
      return current;
    }

    if (process.env.ELECTRON_AUTO_START_BACKEND === 'false' || app.isPackaged) {
      return current;
    }

    const repoRoot = path.resolve(__dirname, '..', '..');
    const backendDir = path.join(repoRoot, 'backend');
    const venvPython =
      process.platform === 'win32'
        ? path.join(backendDir, '.venv', 'Scripts', 'python.exe')
        : path.join(backendDir, '.venv', 'bin', 'python');

    if (!fs.existsSync(venvPython)) {
      this.status = {
        state: 'disconnected',
        baseUrl: this.baseUrl,
        managedByElectron: false,
        message: 'Backend is not running and backend/.venv was not found.',
        lastCheckedAt: new Date().toISOString(),
      };
      return this.getStatus();
    }

    this.status = {
      state: 'connecting',
      baseUrl: this.baseUrl,
      managedByElectron: true,
      message: 'Starting local FastAPI backend...',
      lastCheckedAt: new Date().toISOString(),
    };

    const child = spawn(
      venvPython,
      ['-m', 'uvicorn', 'app.main:app', '--host', DEFAULT_BACKEND_HOST, '--port', String(DEFAULT_BACKEND_PORT)],
      {
        cwd: backendDir,
        // Avoid un-drained OS pipes stalling uvicorn writes on Windows; logs persist to storage/logs/app.log.
        stdio: 'ignore',
        windowsHide: true,
      },
    );

    this.process = child;
    child.once('exit', (code) => {
      this.process = null;
      if (this.status.state !== 'disconnected') {
        this.status = {
          state: 'disconnected',
          baseUrl: this.baseUrl,
          managedByElectron: false,
          message: `Managed backend exited with code ${code ?? 'unknown'}.`,
          lastCheckedAt: new Date().toISOString(),
        };
      }
    });

    for (let attempt = 0; attempt < 20; attempt += 1) {
      await new Promise((resolve) => setTimeout(resolve, 400));
      const health = await this.checkHealth();
      if (health.state === 'connected') {
        return health;
      }
      if (this.process === null) {
        break;
      }
    }

    return this.getStatus();
  }

  public stop(): void {
    if (!this.process || this.process.pid === undefined) {
      return;
    }
    const pid = this.process.pid;
    this.process = null;

    if (process.platform === 'win32') {
      spawn('taskkill', ['/pid', String(pid), '/T', '/F'], {
        stdio: 'ignore',
        windowsHide: true,
      });
    } else {
      process.kill(pid, 'SIGTERM');
    }
  }
}
