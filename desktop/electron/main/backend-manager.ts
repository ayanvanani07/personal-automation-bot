import { type ChildProcess, spawn } from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';
import { app } from 'electron';

import type { BackendStatus } from '../types/electron';

const DEFAULT_BACKEND_HOST = '127.0.0.1';
const DEFAULT_BACKEND_PORT = 8000;
const HEALTH_POLL_INTERVAL_MS = 500;
const HEALTH_MAX_ATTEMPTS = 50; // 25s allowance for cold packaged boot + SQLite migration
const LOG_BUFFER_LIMIT = 40;

function redactBackendLogLine(line: string): string {
  return line
    .replace(
      /\b(api[_-]?key|token|secret|password|authorization|client_secret)\s*([:=])\s*([^\s,;]+)/gi,
      '$1$2[REDACTED]',
    )
    .replace(/\b(sk-|gh[pousr]_|AIza)[A-Za-z0-9_-]{8,}/g, '[REDACTED_TOKEN]');
}

async function isPortAvailable(host: string, port: number): Promise<boolean> {
  return new Promise((resolve) => {
    const server = net.createServer();
    server.unref();
    server.once('error', () => {
      resolve(false);
    });
    server.once('listening', () => {
      server.close(() => resolve(true));
    });
    server.listen(port, host);
  });
}

async function findAvailablePort(host: string): Promise<number> {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.once('error', reject);
    server.listen(0, host, () => {
      const addr = server.address();
      if (addr && typeof addr === 'object') {
        const chosenPort = addr.port;
        server.close(() => resolve(chosenPort));
      } else {
        server.close(() => reject(new Error('Failed to allocate ephemeral TCP port.')));
      }
    });
  });
}

interface SpawnTarget {
  command: string;
  args: string[];
  cwd: string;
  modeLabel: string;
}

export class BackendManager {
  private readonly host: string;
  private port: number;
  private baseUrl: string;
  private wsBaseUrl: string;
  private process: ChildProcess | null = null;
  private status: BackendStatus;
  private endpointPrepared = false;
  private isStopping = false;
  private initPromise: Promise<BackendStatus> | null = null;
  private recentOutput: string[] = [];

  constructor(baseUrl?: string) {
    const rawUrl =
      baseUrl ??
      process.env.BACKEND_BASE_URL ??
      `http://${DEFAULT_BACKEND_HOST}:${DEFAULT_BACKEND_PORT}`;
    const parsed = new URL(rawUrl);
    this.host = parsed.hostname || DEFAULT_BACKEND_HOST;
    this.port = parsed.port ? Number(parsed.port) : DEFAULT_BACKEND_PORT;
    this.baseUrl = `${parsed.protocol}//${this.host}:${this.port}`;
    this.wsBaseUrl = `ws://${this.host}:${this.port}/ws`;
    this.status = {
      state: 'disconnected',
      baseUrl: this.baseUrl,
      wsBaseUrl: this.wsBaseUrl,
      port: this.port,
      managedByElectron: false,
      message: 'Backend check has not run yet.',
      lastCheckedAt: null,
    };
  }

  public getStatus(): BackendStatus {
    return { ...this.status };
  }

  private updateEndpointPort(newPort: number): void {
    this.port = newPort;
    this.baseUrl = `http://${this.host}:${newPort}`;
    this.wsBaseUrl = `ws://${this.host}:${newPort}/ws`;
    this.status = {
      ...this.status,
      baseUrl: this.baseUrl,
      wsBaseUrl: this.wsBaseUrl,
      port: newPort,
    };
  }

  private appendOutputLine(rawChunk: Buffer | string): void {
    const lines = String(rawChunk)
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean);
    for (const line of lines) {
      this.recentOutput.push(redactBackendLogLine(line));
      if (this.recentOutput.length > LOG_BUFFER_LIMIT) {
        this.recentOutput.shift();
      }
    }
  }

  private writeElectronShellLog(storageDir: string, message: string): void {
    try {
      const logDir = path.join(storageDir, 'logs');
      fs.mkdirSync(logDir, { recursive: true });
      const logFile = path.join(logDir, 'electron-shell.log');
      const line = `${new Date().toISOString()} [BackendManager] ${redactBackendLogLine(message)}\n`;
      fs.appendFileSync(logFile, line, { encoding: 'utf8' });
    } catch {
      // Never block lifecycle if shell log directory is unavailable.
    }
  }

  private resolveStorageDir(repoRoot: string): string {
    if (process.env.STORAGE_DIR && process.env.STORAGE_DIR.trim()) {
      return path.resolve(process.env.STORAGE_DIR.trim());
    }
    if (app.isPackaged) {
      return path.join(app.getPath('userData'), 'storage');
    }
    return path.join(repoRoot, 'storage');
  }

  private resolveSpawnTarget(): SpawnTarget | { errorMessage: string } {
    const repoRoot = path.resolve(__dirname, '..', '..');
    const backendArgs = ['--host', this.host, '--port', String(this.port)];

    const exeOverride = process.env.ELECTRON_BACKEND_EXE?.trim();
    if (exeOverride) {
      const resolvedOverride = path.resolve(exeOverride);
      if (!fs.existsSync(resolvedOverride)) {
        return {
          errorMessage: `Configured ELECTRON_BACKEND_EXE does not exist: ${resolvedOverride}`,
        };
      }
      return {
        command: resolvedOverride,
        args: backendArgs,
        cwd: path.dirname(resolvedOverride),
        modeLabel: 'packaged-override',
      };
    }

    if (app.isPackaged) {
      const exeName = process.platform === 'win32' ? 'pab-backend.exe' : 'pab-backend';
      const packagedExe = path.join(process.resourcesPath, 'backend', exeName);
      if (!fs.existsSync(packagedExe)) {
        return {
          errorMessage:
            'Packaged Python backend executable could not be located inside application resources. Please reinstall Personal Automation Bot.',
        };
      }
      return {
        command: packagedExe,
        args: backendArgs,
        cwd: path.dirname(packagedExe),
        modeLabel: 'packaged',
      };
    }

    const backendDir = path.join(repoRoot, 'backend');
    const venvPython =
      process.platform === 'win32'
        ? path.join(backendDir, '.venv', 'Scripts', 'python.exe')
        : path.join(backendDir, '.venv', 'bin', 'python');
    if (!fs.existsSync(venvPython)) {
      return {
        errorMessage:
          'Development Python virtual environment not found (backend/.venv). Run scripts/setup.ps1.',
      };
    }
    return {
      command: venvPython,
      args: ['-m', 'uvicorn', 'app.main:app', ...backendArgs],
      cwd: backendDir,
      modeLabel: 'development',
    };
  }

  public async checkHealth(): Promise<BackendStatus> {
    const checkedAt = new Date().toISOString();
    try {
      const response = await fetch(`${this.baseUrl}/api/v1/health`, {
        method: 'GET',
        signal: AbortSignal.timeout(2500),
      });

      if (response.ok) {
        const body = (await response.json()) as { service?: string; status?: string };
        if (body.service === 'Personal Automation Bot' && body.status === 'ok') {
          this.status = {
            state: 'connected',
            baseUrl: this.baseUrl,
            wsBaseUrl: this.wsBaseUrl,
            port: this.port,
            managedByElectron: this.process !== null,
            message: 'FastAPI backend is healthy.',
            lastCheckedAt: checkedAt,
          };
          return this.getStatus();
        }
        this.status = {
          state: 'error',
          baseUrl: this.baseUrl,
          wsBaseUrl: this.wsBaseUrl,
          port: this.port,
          managedByElectron: this.process !== null,
          message: `Port ${this.port} is responding for another service (${body.service ?? 'unknown'}).`,
          lastCheckedAt: checkedAt,
        };
        return this.getStatus();
      }

      this.status = {
        state: 'error',
        baseUrl: this.baseUrl,
        wsBaseUrl: this.wsBaseUrl,
        port: this.port,
        managedByElectron: this.process !== null,
        message: `Backend health check returned HTTP ${response.status}.`,
        lastCheckedAt: checkedAt,
      };
    } catch {
      if (this.initPromise !== null && this.process !== null && !this.isStopping) {
        this.status = {
          state: 'connecting',
          baseUrl: this.baseUrl,
          wsBaseUrl: this.wsBaseUrl,
          port: this.port,
          managedByElectron: true,
          message: this.status.message || `Starting FastAPI backend on ${this.baseUrl}...`,
          lastCheckedAt: checkedAt,
        };
      } else {
        this.status = {
          state: 'disconnected',
          baseUrl: this.baseUrl,
          wsBaseUrl: this.wsBaseUrl,
          port: this.port,
          managedByElectron: this.process !== null,
          message: 'Local FastAPI backend is not reachable.',
          lastCheckedAt: checkedAt,
        };
      }
    }
    return this.getStatus();
  }

  public async prepareEndpoint(): Promise<BackendStatus> {
    if (this.endpointPrepared) {
      return this.getStatus();
    }

    const current = await this.checkHealth();
    if (current.state === 'connected') {
      this.endpointPrepared = true;
      return current;
    }

    if (process.env.ELECTRON_AUTO_START_BACKEND === 'false') {
      this.endpointPrepared = true;
      return current;
    }

    const available = await isPortAvailable(this.host, this.port);
    if (!available) {
      const freePort = await findAvailablePort(this.host);
      this.updateEndpointPort(freePort);
    }
    this.endpointPrepared = true;
    return this.getStatus();
  }

  public async initialize(): Promise<BackendStatus> {
    if (this.initPromise) {
      return this.initPromise;
    }
    this.initPromise = this.runInitialize();
    try {
      return await this.initPromise;
    } finally {
      this.initPromise = null;
    }
  }

  private async runInitialize(): Promise<BackendStatus> {
    this.isStopping = false;
    await this.prepareEndpoint();
    if (this.status.state === 'connected') {
      return this.getStatus();
    }

    if (process.env.ELECTRON_AUTO_START_BACKEND === 'false') {
      return this.getStatus();
    }

    const repoRoot = path.resolve(__dirname, '..', '..');
    const storageDir = this.resolveStorageDir(repoRoot);
    const resolved = this.resolveSpawnTarget();

    if ('errorMessage' in resolved) {
      this.writeElectronShellLog(storageDir, resolved.errorMessage);
      this.status = {
        state: 'error',
        baseUrl: this.baseUrl,
        wsBaseUrl: this.wsBaseUrl,
        port: this.port,
        managedByElectron: false,
        message: resolved.errorMessage,
        lastCheckedAt: new Date().toISOString(),
      };
      return this.getStatus();
    }

    this.recentOutput = [];
    this.status = {
      state: 'connecting',
      baseUrl: this.baseUrl,
      wsBaseUrl: this.wsBaseUrl,
      port: this.port,
      managedByElectron: true,
      message: `Starting FastAPI backend on ${this.baseUrl} (${resolved.modeLabel})...`,
      lastCheckedAt: new Date().toISOString(),
    };
    this.writeElectronShellLog(
      storageDir,
      `Launching backend (${resolved.modeLabel}) on ${this.baseUrl} with storage=${storageDir}`,
    );

    const childEnv: NodeJS.ProcessEnv = {
      ...process.env,
      STORAGE_DIR: storageDir,
      API_HOST: this.host,
      API_PORT: String(this.port),
      APP_ENV: app.isPackaged ? 'production' : (process.env.APP_ENV ?? 'development'),
      DEBUG: app.isPackaged ? 'false' : (process.env.DEBUG ?? 'true'),
    };
    delete childEnv.ELECTRON_RUN_AS_NODE;

    const child = spawn(resolved.command, resolved.args, {
      cwd: resolved.cwd,
      env: childEnv,
      stdio: ['ignore', 'pipe', 'pipe'],
      windowsHide: true,
    });

    this.process = child;
    child.stdout?.on('data', (chunk: Buffer) => this.appendOutputLine(chunk));
    child.stderr?.on('data', (chunk: Buffer) => this.appendOutputLine(chunk));

    let exitObservedMessage: string | null = null;
    child.once('error', (err) => {
      this.process = null;
      exitObservedMessage = `Failed to launch backend process: ${err.message}`;
      this.writeElectronShellLog(storageDir, exitObservedMessage);
    });

    child.once('exit', (code) => {
      this.process = null;
      if (!this.isStopping) {
        const structuredLine = [...this.recentOutput]
          .reverse()
          .find((line) => line.includes('PAB_STARTUP_ERROR:'));
        if (structuredLine) {
          exitObservedMessage = structuredLine.split('PAB_STARTUP_ERROR:')[1]?.trim() || structuredLine;
        } else {
          const usefulLine = [...this.recentOutput]
            .reverse()
            .find((line) => !line.includes('Application startup failed. Exiting.'));
          const tailHint = usefulLine ? ` (${usefulLine})` : '';
          exitObservedMessage = `Managed backend exited with code ${code ?? 'unknown'}${tailHint}`;
        }
        this.writeElectronShellLog(storageDir, exitObservedMessage);
        this.status = {
          state: 'error',
          baseUrl: this.baseUrl,
          wsBaseUrl: this.wsBaseUrl,
          port: this.port,
          managedByElectron: false,
          message: exitObservedMessage,
          lastCheckedAt: new Date().toISOString(),
        };
      }
    });

    for (let attempt = 0; attempt < HEALTH_MAX_ATTEMPTS; attempt += 1) {
      await new Promise((resolve) => setTimeout(resolve, HEALTH_POLL_INTERVAL_MS));
      if (this.process === null) {
        if (exitObservedMessage) {
          return this.getStatus();
        }
        break;
      }
      const health = await this.checkHealth();
      if (health.state === 'connected') {
        this.writeElectronShellLog(storageDir, `Backend healthy on ${this.baseUrl}.`);
        return health;
      }
    }

    if (this.status.state !== 'connected') {
      const timeoutMsg =
        exitObservedMessage ??
        'Backend startup timed out waiting for /api/v1/health readiness. Review storage logs and try again.';
      this.writeElectronShellLog(storageDir, timeoutMsg);
      this.status = {
        state: 'error',
        baseUrl: this.baseUrl,
        wsBaseUrl: this.wsBaseUrl,
        port: this.port,
        managedByElectron: this.process !== null,
        message: timeoutMsg,
        lastCheckedAt: new Date().toISOString(),
      };
    }

    return this.getStatus();
  }

  public async restart(): Promise<BackendStatus> {
    this.stop();
    await new Promise((resolve) => setTimeout(resolve, 350));
    this.endpointPrepared = false;
    return this.initialize();
  }

  public stop(): void {
    this.isStopping = true;
    const child = this.process;
    if (!child || child.pid === undefined) {
      return;
    }
    const pid = child.pid;
    this.process = null;

    if (process.platform === 'win32') {
      spawn('taskkill', ['/pid', String(pid), '/T', '/F'], {
        stdio: 'ignore',
        windowsHide: true,
      });
    } else {
      try {
        process.kill(pid, 'SIGTERM');
      } catch {
        // Process already exited.
      }
    }

    this.status = {
      state: 'disconnected',
      baseUrl: this.baseUrl,
      wsBaseUrl: this.wsBaseUrl,
      port: this.port,
      managedByElectron: false,
      message: 'Managed backend stopped.',
      lastCheckedAt: new Date().toISOString(),
    };
  }
}
