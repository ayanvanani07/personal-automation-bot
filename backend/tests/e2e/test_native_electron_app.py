"""Native Electron desktop E2E tests verifying packaged app, PyInstaller backend, and shutdown."""

from __future__ import annotations

import os
import socket
import subprocess
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx2
import psutil
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
UNPACKED_APP_DIR = REPO_ROOT / "desktop" / "release" / "win-unpacked"
PACKAGED_EXE = UNPACKED_APP_DIR / "Personal Automation Bot.exe"
PACKAGED_BACKEND_EXE = UNPACKED_APP_DIR / "resources" / "backend" / "pab-backend.exe"


def _free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class _OccupiedPortStub(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"service":"ForeignService","status":"ok"}')

    def log_message(self, format: str, *args: Any) -> None:
        return


def _wait_for_cdp_endpoint(port: int, timeout_seconds: float = 20.0) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            resp = httpx2.get(f"http://127.0.0.1:{port}/json/version", timeout=1.5)
            if resp.status_code == 200:
                return
        except httpx2.HTTPError:
            pass
        time.sleep(0.25)
    raise AssertionError(f"Electron remote debugging port {port} did not become ready.")


def _find_pab_backend_children(parent_pid: int) -> list[psutil.Process]:
    results: list[psutil.Process] = []
    try:
        parent = psutil.Process(parent_pid)
        for child in parent.children(recursive=True):
            try:
                if "pab-backend" in child.name().lower():
                    results.append(child)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        pass
    for proc in psutil.process_iter(["pid", "ppid", "name"]):
        try:
            if (
                proc.info.get("ppid") == parent_pid
                and proc.info.get("name")
                and "pab-backend" in proc.info["name"].lower()
                and all(p.pid != proc.pid for p in results)
            ):
                results.append(proc)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return results


@pytest.mark.e2e
def test_native_packaged_electron_end_to_end_with_port_conflict_and_restart(
    tmp_path: Path,
) -> None:
    """Verify packaged Electron boots packaged backend, handles port conflict, persists DB, and exits cleanly."""
    if not PACKAGED_EXE.is_file() or not PACKAGED_BACKEND_EXE.is_file():
        pytest.skip(
            "Packaged Electron win-unpacked binary not found; run `.\\scripts\\build.ps1 -Package`."
        )

    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright

    # 1. Confirm packaged distribution does NOT leak development secrets or test DBs
    leaked = [
        p
        for p in UNPACKED_APP_DIR.rglob("*")
        if p.is_file() and (p.name == ".env" or p.suffix in {".db", ".vault"})
    ]
    assert leaked == [], f"Unexpected secret/DB artifacts inside packaged app: {leaked}"

    # 2. Occupy preferred port with an unrelated service to verify dynamic port fallback
    stub_port = _free_loopback_port()
    stub_server = ThreadingHTTPServer(("127.0.0.1", stub_port), _OccupiedPortStub)
    import threading

    stub_thread = threading.Thread(target=stub_server.serve_forever, daemon=True)
    stub_thread.start()

    isolated_appdata = (tmp_path / "roaming_appdata").resolve()
    isolated_local_appdata = (tmp_path / "local_appdata").resolve()
    isolated_appdata.mkdir(parents=True, exist_ok=True)
    isolated_local_appdata.mkdir(parents=True, exist_ok=True)
    electron_profile = (tmp_path / "electron_profile").resolve()
    electron_profile.mkdir(parents=True, exist_ok=True)
    # Electron binds userData to --user-data-dir when supplied (or APPDATA\Personal Automation Bot in normal desktop runs).
    isolated_storage = electron_profile / "storage"
    cdp_port = _free_loopback_port()

    child_env = os.environ.copy()
    child_env.pop("ELECTRON_RUN_AS_NODE", None)
    child_env.pop("STORAGE_DIR", None)
    child_env["APPDATA"] = str(isolated_appdata)
    child_env["LOCALAPPDATA"] = str(isolated_local_appdata)
    child_env["BACKEND_BASE_URL"] = f"http://127.0.0.1:{stub_port}"
    child_env["ELECTRON_AUTO_START_BACKEND"] = "true"

    proc: subprocess.Popen[bytes] | None = None
    backend_pids_seen: list[int] = []

    try:
        # Launch #1: packaged Electron app starts packaged PyInstaller backend on isolated storage
        proc = subprocess.Popen(
            [
                str(PACKAGED_EXE),
                "--no-sandbox",
                f"--remote-debugging-port={cdp_port}",
                f"--user-data-dir={electron_profile}",
            ],
            cwd=str(UNPACKED_APP_DIR),
            env=child_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        _wait_for_cdp_endpoint(cdp_port, timeout_seconds=25.0)

        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{cdp_port}")
            page = None
            deadline = time.monotonic() + 20.0
            while time.monotonic() < deadline and page is None:
                for ctx in browser.contexts:
                    if ctx.pages:
                        page = ctx.pages[0]
                        break
                if page is None:
                    time.sleep(0.2)
            assert page is not None, "Native Electron BrowserWindow did not open."

            page.wait_for_load_state("domcontentloaded", timeout=15000)

            # Verify strict renderer sandbox / contextIsolation security inside live Electron
            security_flags = page.evaluate(
                """async () => {
                    const info = window.electronAPI ? await window.electronAPI.getAppInfo() : null;
                    return {
                        hasRequire: typeof window.require !== 'undefined',
                        hasProcess: typeof window.process !== 'undefined',
                        hasElectronApi: typeof window.electronAPI === 'object' && window.electronAPI !== null,
                        appInfo: info,
                        bodyBg: getComputedStyle(document.body).backgroundColor,
                    };
                }"""
            )
            assert security_flags["hasRequire"] is False
            assert security_flags["hasProcess"] is False
            assert security_flags["hasElectronApi"] is True
            assert security_flags["appInfo"]["isPackaged"] is True
            assert security_flags["appInfo"]["version"] == "0.14.0-rc.1"
            assert security_flags["bodyBg"] == "rgb(17, 17, 17)"

            # Wait until Electron's BackendManager brings packaged pab-backend.exe healthy on dynamic port
            backend_status: dict[str, Any] = {}
            connect_deadline = time.monotonic() + 30.0
            while time.monotonic() < connect_deadline:
                backend_status = page.evaluate(
                    "async () => await window.electronAPI.getBackendStatus()"
                )
                if backend_status.get("state") == "connected":
                    break
                time.sleep(0.5)

            assert backend_status.get("state") == "connected", (
                f"Electron backend failed to connect cleanly: {backend_status}"
            )
            assert backend_status.get("managedByElectron") is True
            assert backend_status.get("port") != stub_port

            backend_procs = _find_pab_backend_children(proc.pid)
            backend_pids_seen = [bp.pid for bp in backend_procs]
            assert len(backend_pids_seen) >= 1

            # Verify React dashboard connected cleanly over negotiated dynamic port
            page.locator("header").get_by_text("Backend Connected", exact=True).wait_for(timeout=15000)

            # Create a conversation through the real UI Assistant flow so DB persistence is tested
            page.get_by_role("button", name="Assistant", exact=True).click()
            page.get_by_role("button", name="New Chat").click()

            # Navigate to Settings -> Application diagnostics & trigger a verified SQLite backup
            page.get_by_role("button", name="Settings", exact=True).click()
            page.get_by_role("tab", name="Application").click()
            page.get_by_text("Packaged Electron App").wait_for(timeout=10000)
            page.get_by_text("INTEGRITY OK").wait_for(timeout=10000)

            page.get_by_role("button", name="Create Backup").click()
            page.get_by_text("Backup created").wait_for(timeout=15000)

            # Verify diagnostic JSON export endpoint succeeds cleanly inside live Electron backend
            diag_check = page.evaluate(
                """async () => {
                    const st = await window.electronAPI.getBackendStatus();
                    const resp = await fetch(`${st.baseUrl}/api/v1/system/diagnostics/export`);
                    return { status: resp.status, body: await resp.json() };
                }"""
            )
            assert diag_check["status"] == 200
            assert diag_check["body"]["packaged"] is True
            assert diag_check["body"]["environment"] == "production"
            assert diag_check["body"]["database"]["integrity_ok"] is True

            # Simulate unexpected backend termination mid-session -> verify UI error banner + Restart Backend recovery
            for bpid in backend_pids_seen:
                try:
                    psutil.Process(bpid).kill()
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass

            page.get_by_role("button", name="Restart Backend").wait_for(timeout=18000)
            page.get_by_role("button", name="Restart Backend").click()
            page.locator("header").get_by_text("Backend Connected", exact=True).wait_for(timeout=30000)

            recovered_procs = _find_pab_backend_children(proc.pid)
            backend_pids_seen = [bp.pid for bp in recovered_procs]
            assert len(backend_pids_seen) == 1

            # Close Electron app cleanly and verify backend child exits with zero orphans
            browser.close()

        # Request clean window/process quit via OS WM_CLOSE / terminate fallback
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        proc = None

        # Verify backend child processes exited
        for bpid in backend_pids_seen:
            deadline_exit = time.monotonic() + 8.0
            while time.monotonic() < deadline_exit and psutil.pid_exists(bpid):
                time.sleep(0.25)
            if psutil.pid_exists(bpid):
                psutil.Process(bpid).kill()
                pytest.fail(f"Managed backend process PID {bpid} stayed orphaned after Electron exit.")

        # Verify database & manual backup persist separately from app installation directory
        db_file = isolated_storage / "database" / "personal_automation_bot.db"
        assert db_file.is_file()
        backup_files = list((isolated_storage / "backups").glob("pab-backup-manual-*.db"))
        assert len(backup_files) >= 1

        # Launch #2: Restart against same STORAGE_DIR and confirm persisted backup & DB state survive
        cdp_port_2 = _free_loopback_port()
        proc2 = subprocess.Popen(
            [
                str(PACKAGED_EXE),
                "--no-sandbox",
                f"--remote-debugging-port={cdp_port_2}",
                f"--user-data-dir={electron_profile}",
            ],
            cwd=str(UNPACKED_APP_DIR),
            env=child_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        proc = proc2
        _wait_for_cdp_endpoint(cdp_port_2, timeout_seconds=25.0)

        with sync_playwright() as p:
            browser2 = p.chromium.connect_over_cdp(f"http://127.0.0.1:{cdp_port_2}")
            page2 = None
            deadline2 = time.monotonic() + 20.0
            while time.monotonic() < deadline2 and page2 is None:
                for ctx in browser2.contexts:
                    if ctx.pages:
                        page2 = ctx.pages[0]
                        break
                if page2 is None:
                    time.sleep(0.2)
            assert page2 is not None
            page2.wait_for_load_state("domcontentloaded", timeout=15000)
            page2.locator("header").get_by_text("Backend Connected", exact=True).wait_for(timeout=25000)
            page2.get_by_role("button", name="Settings", exact=True).click()
            page2.get_by_role("tab", name="Application").click()
            page2.get_by_text(backup_files[0].name).wait_for(timeout=10000)
            browser2.close()
    finally:
        stub_server.shutdown()
        stub_server.server_close()
        if proc is not None and proc.poll() is None:
            for bp in _find_pab_backend_children(proc.pid):
                try:
                    bp.kill()
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        for bpid in backend_pids_seen:
            if psutil.pid_exists(bpid):
                try:
                    psutil.Process(bpid).kill()
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
