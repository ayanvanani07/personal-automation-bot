import { API_CONFIG } from '@/services/api/api-config';
import type { RealtimeEventMessage } from '@/types/api';

export type RealtimeEventListener = (event: RealtimeEventMessage) => void;

class WebSocketClient {
  private socket: WebSocket | null = null;
  private listeners = new Set<RealtimeEventListener>();
  private reconnectTimer: number | null = null;
  private pingTimer: number | null = null;
  private shouldReconnect = false;

  public connect(): void {
    if (this.socket && this.socket.readyState <= WebSocket.OPEN) {
      return;
    }

    this.shouldReconnect = true;
    try {
      const ws = new WebSocket(API_CONFIG.wsBaseUrl);
      this.socket = ws;

      ws.addEventListener('open', () => {
        this.startHeartbeat();
      });

      ws.addEventListener('message', (event) => {
        try {
          const parsed = JSON.parse(String(event.data)) as RealtimeEventMessage;
          if (parsed && parsed.event_type) {
            for (const listener of this.listeners) {
              listener(parsed);
            }
          }
        } catch {
          // Ignore malformed non-JSON messages
        }
      });

      ws.addEventListener('close', () => {
        this.stopHeartbeat();
        this.socket = null;
        if (this.shouldReconnect) {
          this.scheduleReconnect();
        }
      });

      ws.addEventListener('error', () => {
        ws.close();
      });
    } catch {
      this.scheduleReconnect();
    }
  }

  public disconnect(): void {
    this.shouldReconnect = false;
    this.stopHeartbeat();
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.socket) {
      this.socket.close();
      this.socket = null;
    }
  }

  public subscribe(listener: RealtimeEventListener): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  private startHeartbeat(): void {
    this.stopHeartbeat();
    this.pingTimer = window.setInterval(() => {
      if (this.socket && this.socket.readyState === WebSocket.OPEN) {
        this.socket.send('ping');
      }
    }, 25000);
  }

  private stopHeartbeat(): void {
    if (this.pingTimer !== null) {
      window.clearInterval(this.pingTimer);
      this.pingTimer = null;
    }
  }

  private scheduleReconnect(): void {
    if (this.reconnectTimer !== null) {
      return;
    }
    this.reconnectTimer = window.setTimeout(() => {
      this.reconnectTimer = null;
      if (this.shouldReconnect) {
        this.connect();
      }
    }, 3000);
  }
}

export const websocketClient = new WebSocketClient();
