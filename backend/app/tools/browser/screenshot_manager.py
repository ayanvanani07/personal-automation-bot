"""Controlled viewport and full-page screenshot manager confined to storage/browser/screenshots."""

from typing import Any

from app.core.constants import BrowserErrorCode
from app.events.event_types import EventType
from app.tools.browser.browser_events import BrowserEventPublisher
from app.tools.browser.browser_security import sanitize_url_for_display
from app.tools.browser.browser_session import BrowserSession
from app.tools.browser.browser_storage import BrowserStorageService
from app.tools.browser.exceptions import BrowserAutomationError


class ScreenshotManagerService:
    """Capture bounded PNG/JPEG screenshots strictly inside the managed screenshots folder."""

    def __init__(
        self,
        *,
        storage: BrowserStorageService,
        events: BrowserEventPublisher | None = None,
        timeout_ms: float = 15000.0,
    ) -> None:
        self._storage = storage
        self._events = events or BrowserEventPublisher()
        self._timeout_ms = timeout_ms

    async def capture(
        self,
        session: BrowserSession,
        *,
        page_id: str | None = None,
        full_page: bool = False,
        image_format: str = "png",
        prefix: str = "capture",
        api_prefix: str = "/api/v1",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        managed = session.get_page(page_id)
        out_path = self._storage.allocate_screenshot_path(
            image_format=image_format,
            prefix=prefix,
        )
        fmt = out_path.suffix.lstrip(".").lower()

        if dry_run:
            return {
                "captured": False,
                "dry_run": True,
                "filename": out_path.name,
                "format": fmt,
                "full_page": full_page,
            }

        try:
            kwargs: dict[str, Any] = {
                "path": str(out_path),
                "type": fmt,
                "full_page": bool(full_page),
                "timeout": self._timeout_ms,
            }
            if fmt == "jpeg":
                kwargs["quality"] = 85
            await managed.page.screenshot(**kwargs)
            size_bytes = out_path.stat().st_size if out_path.is_file() else 0
        except Exception as exc:
            out_path.unlink(missing_ok=True)
            raise BrowserAutomationError(
                BrowserErrorCode.SCREENSHOT_FAILED,
                f"Screenshot capture failed: {exc}",
            ) from exc

        artifact_url = f"{api_prefix}/browser/artifacts/screenshots/{out_path.name}"
        session.touch()
        self._events.emit(
            EventType.BROWSER_SCREENSHOT_CREATED,
            {
                "session_id": str(session.session_id),
                "page_id": managed.page_id,
                "filename": out_path.name,
                "size_bytes": size_bytes,
                "artifact_url": artifact_url,
            },
        )
        return {
            "captured": True,
            "session_id": str(session.session_id),
            "page_id": managed.page_id,
            "url": sanitize_url_for_display(str(managed.page.url or managed.url)),
            "filename": out_path.name,
            "format": fmt,
            "full_page": bool(full_page),
            "size_bytes": size_bytes,
            "artifact_url": artifact_url,
        }
