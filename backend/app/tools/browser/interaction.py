"""Validated Playwright interaction service enforcing form-submit approvals & privacy."""

from typing import Any

from app.core.constants import BrowserErrorCode
from app.events.event_types import EventType
from app.tools.browser.browser_events import BrowserEventPublisher
from app.tools.browser.browser_security import (
    BrowserSecurityService,
    is_sensitive_action_target,
    is_sensitive_form_field,
    sanitize_url_for_display,
)
from app.tools.browser.browser_session import BrowserSession
from app.tools.browser.element_locator import BrowserElementLocatorService
from app.tools.browser.exceptions import BrowserAutomationError
from app.tools.browser.schemas import BrowserLocatorSpec

ALLOWED_BROWSER_KEYS: frozenset[str] = frozenset(
    {
        "Enter",
        "Tab",
        "Escape",
        "Space",
        "Backspace",
        "ArrowDown",
        "ArrowUp",
        "ArrowLeft",
        "ArrowRight",
        "PageDown",
        "PageUp",
        "Home",
        "End",
    }
)


class BrowserInteractionService:
    """Perform safe click, fill, select, check/uncheck, key press, and scroll operations."""

    def __init__(
        self,
        *,
        locator_service: BrowserElementLocatorService,
        security: BrowserSecurityService,
        events: BrowserEventPublisher | None = None,
        timeout_ms: float = 15000.0,
    ) -> None:
        self._locator = locator_service
        self._security = security
        self._events = events or BrowserEventPublisher()
        self._timeout_ms = timeout_ms

    async def click(
        self,
        session: BrowserSession,
        *,
        locator: BrowserLocatorSpec,
        page_id: str | None = None,
        has_approval: bool = False,
        explicit_submit: bool = False,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        managed = session.get_page(page_id)
        if managed.url and managed.url != "about:blank":
            self._security.validate_navigation_url(managed.url)
        session.isolated_context.clear_last_route_error()
        self._events.emit(
            EventType.BROWSER_INTERACTION_STARTED,
            {"session_id": str(session.session_id), "action": "click", "target": locator.value},
        )
        try:
            target = await self._locator.resolve_single_element(
                managed.page,
                locator,
                require_visible=True,
                require_enabled=True,
            )
            btn_type = str(await target.get_attribute("type") or "").strip().lower()
            aria = str(await target.get_attribute("aria-label") or "")
            inner_txt = ""
            try:
                inner_txt = str(await target.inner_text(timeout=1500) or "")
            except Exception:  # noqa: BLE001
                inner_txt = str(await target.get_attribute("value") or "")

            if not has_approval and is_sensitive_action_target(
                inner_txt,
                aria,
                locator.value,
                locator.name,
                explicit_submit=(explicit_submit or btn_type == "submit"),
            ):
                raise BrowserAutomationError(
                    BrowserErrorCode.APPROVAL_REQUIRED,
                    f"Clicking '{inner_txt.strip() or locator.value}' appears to submit or perform a sensitive action and requires approval.",
                )

            if dry_run:
                return {"action": "click", "dry_run": True, "target": locator.value}

            await target.click(timeout=self._timeout_ms)
            if session.isolated_context.last_route_error is not None:
                raise session.isolated_context.last_route_error

            managed.url = str(managed.page.url or managed.url)
            if managed.url != "about:blank":
                self._security.validate_navigation_url(managed.url, is_redirect=True)
            managed.title = (str(await managed.page.title() or "")).strip()[:300] or managed.url
            session.touch()

            self._events.emit(
                EventType.BROWSER_INTERACTION_COMPLETED,
                {
                    "session_id": str(session.session_id),
                    "action": "click",
                    "url": managed.url,
                },
            )
            return {
                "action": "click",
                "url": sanitize_url_for_display(managed.url),
                "title": managed.title,
            }
        except BrowserAutomationError as exc:
            self._events.emit(
                EventType.BROWSER_INTERACTION_FAILED,
                {"session_id": str(session.session_id), "action": "click", "error": exc.message},
            )
            raise
        except Exception as exc:
            err = BrowserAutomationError(
                BrowserErrorCode.INTERACTION_FAILED,
                f"Click interaction failed: {exc}",
            )
            self._events.emit(
                EventType.BROWSER_INTERACTION_FAILED,
                {"session_id": str(session.session_id), "action": "click", "error": err.message},
            )
            raise err from exc

    async def fill(
        self,
        session: BrowserSession,
        *,
        locator: BrowserLocatorSpec,
        value: str,
        page_id: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        managed = session.get_page(page_id)
        if len(value) > 2000 or "\x00" in value:
            raise BrowserAutomationError(
                BrowserErrorCode.INTERACTION_FAILED,
                "Form input exceeds 2000 characters or contains null bytes.",
            )
        target = await self._locator.resolve_single_element(
            managed.page,
            locator,
            require_visible=True,
            require_enabled=True,
        )
        inp_type = str(await target.get_attribute("type") or "").strip().lower()
        name = str(await target.get_attribute("name") or "")
        placeholder = str(await target.get_attribute("placeholder") or "")
        autocomplete = str(await target.get_attribute("autocomplete") or "")

        if inp_type == "password" or is_sensitive_form_field(
            name, placeholder, autocomplete, locator.value, locator.name
        ):
            raise BrowserAutomationError(
                BrowserErrorCode.APPROVAL_REQUIRED,
                "Automated filling of password, OTP, or payment credential fields is blocked.",
            )

        if dry_run:
            return {"action": "fill", "dry_run": True, "target": locator.value, "char_count": len(value)}

        await target.fill(value, timeout=self._timeout_ms)
        session.touch()
        self._events.emit(
            EventType.BROWSER_INTERACTION_COMPLETED,
            {"session_id": str(session.session_id), "action": "fill", "target": locator.value},
        )
        return {"action": "fill", "target": locator.value, "char_count": len(value)}

    async def select_option(
        self,
        session: BrowserSession,
        *,
        locator: BrowserLocatorSpec,
        value: str,
        page_id: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        managed = session.get_page(page_id)
        target = await self._locator.resolve_single_element(
            managed.page,
            locator,
            require_visible=True,
            require_enabled=True,
        )
        if dry_run:
            return {"action": "select_option", "dry_run": True, "value": value}
        selected = await target.select_option(value, timeout=self._timeout_ms)
        session.touch()
        self._events.emit(
            EventType.BROWSER_INTERACTION_COMPLETED,
            {"session_id": str(session.session_id), "action": "select_option", "target": locator.value},
        )
        return {"action": "select_option", "selected": selected}

    async def set_checked(
        self,
        session: BrowserSession,
        *,
        locator: BrowserLocatorSpec,
        checked: bool,
        page_id: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        managed = session.get_page(page_id)
        target = await self._locator.resolve_single_element(
            managed.page,
            locator,
            require_visible=True,
            require_enabled=True,
        )
        act = "check" if checked else "uncheck"
        if dry_run:
            return {"action": act, "dry_run": True, "target": locator.value}
        if checked:
            await target.check(timeout=self._timeout_ms)
        else:
            await target.uncheck(timeout=self._timeout_ms)
        session.touch()
        self._events.emit(
            EventType.BROWSER_INTERACTION_COMPLETED,
            {"session_id": str(session.session_id), "action": act, "target": locator.value},
        )
        return {"action": act, "checked": checked}

    async def press_key(
        self,
        session: BrowserSession,
        *,
        key: str,
        locator: BrowserLocatorSpec | None = None,
        page_id: str | None = None,
        has_approval: bool = False,
        submit: bool = False,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        if key not in ALLOWED_BROWSER_KEYS:
            raise BrowserAutomationError(
                BrowserErrorCode.INTERACTION_FAILED,
                f"Key '{key}' is not in permitted browser keys {sorted(ALLOWED_BROWSER_KEYS)}.",
            )
        if not has_approval and (
            submit
            or (
                locator is not None
                and is_sensitive_action_target(locator.value, locator.name, explicit_submit=submit)
            )
        ):
            raise BrowserAutomationError(
                BrowserErrorCode.APPROVAL_REQUIRED,
                "Pressing keys with form submission or sensitive action intent requires user approval.",
            )
        managed = session.get_page(page_id)
        if managed.url and managed.url != "about:blank":
            self._security.validate_navigation_url(managed.url)
        if locator is not None:
            target = await self._locator.resolve_single_element(
                managed.page,
                locator,
                require_visible=True,
                require_enabled=True,
            )
            if not dry_run:
                await target.press(key, timeout=self._timeout_ms)
        elif not dry_run:
            await managed.page.keyboard.press(key)
        session.touch()
        if not dry_run:
            self._events.emit(
                EventType.BROWSER_INTERACTION_COMPLETED,
                {"session_id": str(session.session_id), "action": "press_key", "key": key},
            )
        return {"action": "press_key", "key": key, "dry_run": dry_run}

    async def scroll(
        self,
        session: BrowserSession,
        *,
        direction: str = "down",
        amount: int = 400,
        page_id: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        managed = session.get_page(page_id)
        bounded = max(50, min(int(amount), 3000))
        dx, dy = 0, bounded
        if direction == "up":
            dy = -bounded
        elif direction == "right":
            dx, dy = bounded, 0
        elif direction == "left":
            dx, dy = -bounded, 0

        if not dry_run:
            await managed.page.mouse.wheel(dx, dy)
            self._events.emit(
                EventType.BROWSER_INTERACTION_COMPLETED,
                {"session_id": str(session.session_id), "action": "scroll", "direction": direction},
            )
        session.touch()
        return {"action": "scroll", "direction": direction, "pixels": bounded, "dry_run": dry_run}
