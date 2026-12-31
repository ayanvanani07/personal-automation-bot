"""In-process asyncio SOCKS5 connection-time SSRF & DNS-rebinding firewall for Chromium."""

import asyncio
import logging
import socket
import struct

from app.tools.browser.browser_security import BrowserSecurityService
from app.tools.browser.exceptions import BrowserAutomationError

logger = logging.getLogger(__name__)


async def _relay_streams(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while chunk := await reader.read(65536):
            writer.write(chunk)
            await writer.drain()
    except (OSError, asyncio.CancelledError):
        pass
    finally:
        try:
            writer.close()
        except OSError:
            pass


class ConnectionFirewallProxy:
    """Enforce single-resolution DNS-to-IP pinning at the exact TCP connect() boundary."""

    def __init__(self, *, security: BrowserSecurityService) -> None:
        self._security = security
        self._server: asyncio.Server | None = None
        self._port: int | None = None
        self._last_error: BrowserAutomationError | None = None
        self._relay_tasks: set[asyncio.Task[None]] = set()
        self._saw_redirect: bool = False
        self._allow_local_override: bool = True
        self._pinned_host_ips: dict[str, frozenset[str]] = {}

    @property
    def port(self) -> int:
        if self._port is None:
            raise RuntimeError("ConnectionFirewallProxy has not been started.")
        return self._port

    @property
    def proxy_url(self) -> str:
        return f"socks5://127.0.0.1:{self.port}"

    @property
    def last_error(self) -> BrowserAutomationError | None:
        return self._last_error

    @property
    def pinned_host_ips(self) -> dict[str, frozenset[str]]:
        return self._pinned_host_ips

    def set_allow_local_override(self, allowed: bool) -> None:
        self._allow_local_override = bool(allowed)

    def mark_redirect_seen(self) -> None:
        self._saw_redirect = True

    def clear_last_error(self, *, allow_local_override: bool = True) -> None:
        self._last_error = None
        self._saw_redirect = False
        self._allow_local_override = bool(allow_local_override)
        self._pinned_host_ips.clear()

    async def start(self) -> None:
        if self._server is not None:
            return
        self._server = await asyncio.start_server(self._handle_client, "127.0.0.1", 0)
        sock = self._server.sockets[0]
        self._port = int(sock.getsockname()[1])

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        remote_writer: asyncio.StreamWriter | None = None
        try:
            header = await reader.readexactly(2)
            version, n_methods = header[0], header[1]
            if version != 5 or n_methods < 1:
                writer.close()
                return
            await reader.readexactly(n_methods)
            writer.write(b"\x05\x00")
            await writer.drain()

            req = await reader.readexactly(4)
            ver, cmd, _rsv, atyp = req
            if ver != 5 or cmd != 1:
                # Reject non-CONNECT commands (e.g. BIND, UDP ASSOCIATE) to prevent DNS/UDP leaks
                writer.write(b"\x05\x07\x00\x01\x00\x00\x00\x00\x00\x00")
                await writer.drain()
                writer.close()
                return

            if atyp == 1:
                host = socket.inet_ntoa(await reader.readexactly(4))
            elif atyp == 3:
                name_len = (await reader.readexactly(1))[0]
                host = (await reader.readexactly(name_len)).decode("utf-8", errors="strict")
            elif atyp == 4:
                host = socket.inet_ntop(socket.AF_INET6, await reader.readexactly(16))
            else:
                writer.write(b"\x05\x08\x00\x01\x00\x00\x00\x00\x00\x00")
                await writer.drain()
                writer.close()
                return

            port = struct.unpack("!H", await reader.readexactly(2))[0]

            try:
                validated_ip = await asyncio.to_thread(
                    self._security.resolve_and_validate_connect_target,
                    host,
                    port,
                    is_redirect=self._saw_redirect,
                    allow_local_override=self._allow_local_override,
                    pinned_host_ips=self._pinned_host_ips,
                )
            except BrowserAutomationError as exc:
                self._last_error = exc
                writer.write(b"\x05\x02\x00\x01\x00\x00\x00\x00\x00\x00")
                await writer.drain()
                writer.close()
                return

            if self._allow_local_override and not self._security.is_local_host_allowed(host):
                # Connecting externally disables local-host opt-in to block public->private bounce-back
                self._allow_local_override = False

            # Dial exact resolved IP literal directly so OS/Chromium cannot re-resolve stale DNS.
            remote_reader, remote_writer = await asyncio.open_connection(validated_ip, port)
            writer.write(b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00")
            await writer.drain()

            t1 = asyncio.create_task(_relay_streams(reader, remote_writer))
            t2 = asyncio.create_task(_relay_streams(remote_reader, writer))
            self._relay_tasks.update((t1, t2))
            try:
                await asyncio.gather(t1, t2)
            finally:
                self._relay_tasks.discard(t1)
                self._relay_tasks.discard(t2)
        except (asyncio.IncompleteReadError, OSError, UnicodeDecodeError, ValueError, asyncio.CancelledError) as exc:
            logger.debug("SOCKS5 connection closed/refused: %s", type(exc).__name__)
        finally:
            if remote_writer is not None:
                try:
                    remote_writer.close()
                except OSError:
                    pass
            try:
                writer.close()
            except OSError:
                pass

    async def close(self) -> None:
        for task in list(self._relay_tasks):
            task.cancel()
        if self._relay_tasks:
            await asyncio.gather(*self._relay_tasks, return_exceptions=True)
        self._relay_tasks.clear()
        if self._server is not None:
            self._server.close()
            try:
                await self._server.wait_closed()
            except OSError:
                pass
            self._server = None
            self._port = None
