"""Controlled Playwright download manager with extension, collision, and size enforcement."""

from pathlib import Path
from typing import Any

from app.core.constants import BrowserErrorCode
from app.events.event_types import EventType
from app.tools.browser.browser_events import BrowserEventPublisher
from app.tools.browser.browser_security import (
    BrowserSecurityService,
    sanitize_url_for_display,
)
from app.tools.browser.browser_session import BrowserSession
from app.tools.browser.browser_storage import BrowserStorageService
from app.tools.browser.element_locator import BrowserElementLocatorService
from app.tools.browser.exceptions import BrowserAutomationError
from app.tools.browser.schemas import BrowserLocatorSpec


class DownloadManagerService:
    """Handle user-approved Playwright downloads strictly within storage/browser/downloads."""

    def __init__(
        self,
        *,
        storage: BrowserStorageService,
        security: BrowserSecurityService,
        locator_service: BrowserElementLocatorService,
        events: BrowserEventPublisher | None = None,
        timeout_ms: float = 25000.0,
    ) -> None:
        self._storage = storage
        self._security = security
        self._locator = locator_service
        self._events = events or BrowserEventPublisher()
        self._timeout_ms = timeout_ms

    async def download_from_page(
        self,
        session: BrowserSession,
        *,
        locator: BrowserLocatorSpec | None = None,
        url: str | None = None,
        page_id: str | None = None,
        api_prefix: str = "/api/v1",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        managed = session.get_page(page_id)
        if locator is None and not url:
            raise BrowserAutomationError(
                BrowserErrorCode.DOWNLOAD_BLOCKED,
                "Download requires either a target element 'locator' or validated 'url'.",
            )

        safe_url: str | None = None
        if url:
            safe_url = self._security.validate_navigation_url(url)

        if dry_run:
            return {
                "downloaded": False,
                "dry_run": True,
                "url": sanitize_url_for_display(safe_url) if safe_url else None,
                "target": locator.value if locator else None,
            }

        self._events.emit(
            EventType.BROWSER_DOWNLOAD_STARTED,
            {
                "session_id": str(session.session_id),
                "page_id": managed.page_id,
                "url": safe_url or managed.url,
            },
        )

        saved_path: Path | None = None
        try:
            async with managed.page.expect_download(timeout=self._timeout_ms) as download_info:
                if locator is not None:
                    el = await self._locator.resolve_single_element(
                        managed.page,
                        locator,
                        require_visible=True,
                        require_enabled=True,
                    )
                    await el.click(timeout=self._timeout_ms)
                else:
                    # Trigger download cleanly without invoking arbitrary JS eval by opening validated URL link/nav
                    try:
                        await managed.page.goto(safe_url, timeout=self._timeout_ms)
                    except Exception as nav_exc:
                        # Playwright raises 'Download is starting' on goto() for attachment URLs!
                        if "download is starting" not in str(nav_exc).lower():
                            raise

            download = await download_info.value
            failure_reason = await download.failure()
            if failure_reason:
                raise BrowserAutomationError(
                    BrowserErrorCode.DOWNLOAD_BLOCKED,
                    f"Download failed at browser layer: {failure_reason}",
                )

            suggested = str(download.suggested_filename or "download.bin")
            try:
                dest_path = self._storage.allocate_download_path(suggested)
            except BrowserAutomationError:
                await download.cancel()
                await download.delete()
                raise

            saved_path = dest_path
            await download.save_as(str(dest_path))
            size_bytes = dest_path.stat().st_size if dest_path.is_file() else 0

            if size_bytes > self._storage.max_download_bytes:
                dest_path.unlink(missing_ok=True)
                await download.delete()
                raise BrowserAutomationError(
                    BrowserErrorCode.DOWNLOAD_TOO_LARGE,
                    f"Downloaded file ({size_bytes} bytes) exceeds limit of {self._storage.max_download_bytes} bytes and was removed.",
                    details={"size_bytes": size_bytes, "limit": self._storage.max_download_bytes},
                )

            artifact_url = f"{api_prefix}/browser/artifacts/downloads/{dest_path.name}"
            session.touch()
            self._events.emit(
                EventType.BROWSER_DOWNLOAD_COMPLETED,
                {
                    "session_id": str(session.session_id),
                    "filename": dest_path.name,
                    "size_bytes": size_bytes,
                    "artifact_url": artifact_url,
                },
            )
            return {
                "downloaded": True,
                "session_id": str(session.session_id),
                "page_id": managed.page_id,
                "filename": dest_path.name,
                "extension": dest_path.suffix.lower(),
                "size_bytes": size_bytes,
                "artifact_url": artifact_url,
            }
        except BrowserAutomationError as exc:
            if saved_path is not None:
                saved_path.unlink(missing_ok=True)
            self._events.emit(
                EventType.BROWSER_DOWNLOAD_FAILED,
                {
                    "session_id": str(session.session_id),
                    "error_code": exc.browser_error_code.value,
                    "error": exc.message,
                },
            )
            raise
        except Exception as exc:
            if saved_path is not None:
                saved_path.unlink(missing_ok=True)
            err = BrowserAutomationError(
                BrowserErrorCode.DOWNLOAD_BLOCKED,
                f"Controlled download failed: {exc}",
            )
            self._events.emit(
                EventType.BROWSER_DOWNLOAD_FAILED,
                {
                    "session_id": str(session.session_id),
                    "error_code": BrowserErrorCode.DOWNLOAD_BLOCKED.value,
                    "error": err.message,
                },
            )
            raise err from exc
