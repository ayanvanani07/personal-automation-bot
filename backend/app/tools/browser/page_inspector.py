"""Bounded, privacy-safe, prompt-injection-neutralized webpage inspection service."""

import logging
from typing import Any

from app.ai.orchestration.context_builder import neutralize_untrusted_text
from app.tools.browser.browser_security import (
    is_sensitive_action_target,
    is_sensitive_form_field,
    sanitize_url_for_display,
)
from app.tools.browser.browser_session import BrowserSession
from app.tools.browser.schemas import BrowserPageContentResponse

logger = logging.getLogger(__name__)
DEFAULT_MAX_TEXT_CHARS = 3000
DEFAULT_MAX_ELEMENTS = 40


def _clean_text(raw: object, *, max_chars: int = 300) -> str:
    collapsed = " ".join(str(raw or "").split())
    return neutralize_untrusted_text(collapsed, max_chars=max_chars)


class PageInspectorService:
    """Extract strictly visible, bounded, non-secret webpage summaries marked as untrusted data."""

    def __init__(self, *, timeout_ms: float = 15000.0) -> None:
        self._timeout_ms = timeout_ms

    async def get_page_info(
        self,
        session: BrowserSession,
        *,
        page_id: str | None = None,
    ) -> dict[str, Any]:
        managed = session.get_page(page_id)
        url = str(managed.page.url or managed.url)
        title = _clean_text(await managed.page.title(), max_chars=300)
        meta_description = ""
        language = ""
        try:
            html_loc = managed.page.locator("html").first
            if await html_loc.count() > 0:
                language = _clean_text(await html_loc.get_attribute("lang") or "", max_chars=32)
            desc_loc = managed.page.locator("meta[name='description']").first
            if await desc_loc.count() > 0:
                meta_description = _clean_text(
                    await desc_loc.get_attribute("content") or "",
                    max_chars=400,
                )
        except Exception as exc:  # noqa: BLE001 - optional metadata extraction
            logger.debug("Skipping optional page metadata lookup: %s", type(exc).__name__)

        managed.url = url
        managed.title = title or sanitize_url_for_display(url)
        session.touch()
        return {
            "session_id": str(session.session_id),
            "page_id": managed.page_id,
            "url": sanitize_url_for_display(url),
            "title": managed.title,
            "language": language or None,
            "meta_description": meta_description or None,
            "is_loading": managed.is_loading,
            "untrusted_source": True,
            "prompt_injection_boundary": "untrusted_web_content",
        }

    async def get_visible_text(
        self,
        session: BrowserSession,
        *,
        page_id: str | None = None,
        max_chars: int = DEFAULT_MAX_TEXT_CHARS,
    ) -> dict[str, Any]:
        managed = session.get_page(page_id)
        bounded = max(100, min(int(max_chars), 4000))
        body_locator = managed.page.locator("body")
        raw_text = ""
        if await body_locator.count() > 0:
            raw_text = await body_locator.first.inner_text(timeout=self._timeout_ms)
        collapsed = " ".join(str(raw_text or "").split())
        truncated = len(collapsed) > bounded
        safe_text = neutralize_untrusted_text(collapsed, max_chars=bounded)
        session.touch()
        return {
            "session_id": str(session.session_id),
            "page_id": managed.page_id,
            "url": sanitize_url_for_display(str(managed.page.url or managed.url)),
            "untrusted_source": True,
            "prompt_injection_boundary": "untrusted_web_content",
            "char_count": len(safe_text),
            "truncated": truncated,
            "visible_text": safe_text,
        }

    async def get_headings(
        self,
        session: BrowserSession,
        *,
        page_id: str | None = None,
        limit: int = DEFAULT_MAX_ELEMENTS,
    ) -> list[dict[str, str]]:
        managed = session.get_page(page_id)
        cap = max(1, min(int(limit), 50))
        headings: list[dict[str, str]] = []
        for level in ("h1", "h2", "h3", "h4"):
            loc = managed.page.locator(level)
            count = min(await loc.count(), cap)
            for idx in range(count):
                el = loc.nth(idx)
                try:
                    if not await el.is_visible():
                        continue
                    txt = _clean_text(await el.inner_text(timeout=2000), max_chars=240)
                except Exception as exc:  # noqa: BLE001 - skip stale/inaccessible DOM heading
                    logger.debug("Skipping inaccessible heading element: %s", type(exc).__name__)
                    continue
                if txt:
                    headings.append({"level": level, "text": txt})
                if len(headings) >= cap:
                    break
            if len(headings) >= cap:
                break
        session.touch()
        return headings

    async def get_links(
        self,
        session: BrowserSession,
        *,
        page_id: str | None = None,
        limit: int = DEFAULT_MAX_ELEMENTS,
    ) -> list[dict[str, str]]:
        managed = session.get_page(page_id)
        cap = max(1, min(int(limit), 50))
        loc = managed.page.locator("a[href]")
        count = min(await loc.count(), cap * 2)
        links: list[dict[str, str]] = []
        for idx in range(count):
            el = loc.nth(idx)
            try:
                if not await el.is_visible():
                    continue
                href = str(await el.get_attribute("href") or "").strip()
                if not href or href.lower().startswith(("javascript:", "data:", "file:")):
                    continue
                label = _clean_text(await el.inner_text(timeout=2000), max_chars=160)
                safe_href = (
                    sanitize_url_for_display(href)
                    if href.startswith(("http://", "https://"))
                    else neutralize_untrusted_text(href, max_chars=300)
                )
                links.append({"text": label or safe_href, "href": safe_href})
            except Exception as exc:  # noqa: BLE001 - skip stale/inaccessible DOM element
                logger.debug("Skipping inaccessible inspected element: %s", type(exc).__name__)
                continue
            if len(links) >= cap:
                break
        session.touch()
        return links

    async def get_buttons(
        self,
        session: BrowserSession,
        *,
        page_id: str | None = None,
        limit: int = DEFAULT_MAX_ELEMENTS,
    ) -> list[dict[str, Any]]:
        managed = session.get_page(page_id)
        cap = max(1, min(int(limit), 50))
        loc = managed.page.locator("button, [role='button'], input[type='submit'], input[type='button']")
        count = min(await loc.count(), cap * 2)
        buttons: list[dict[str, Any]] = []
        for idx in range(count):
            el = loc.nth(idx)
            try:
                if not await el.is_visible():
                    continue
                btn_type = (await el.get_attribute("type") or "").strip().lower()
                text = await el.inner_text(timeout=2000)
                if not text.strip():
                    text = str(await el.get_attribute("value") or await el.get_attribute("aria-label") or "")
                cleaned_label = _clean_text(text, max_chars=160)
                if not cleaned_label:
                    continue
                disabled = not await el.is_enabled()
                requires_app = is_sensitive_action_target(
                    cleaned_label,
                    btn_type,
                    explicit_submit=(btn_type == "submit"),
                )
                buttons.append(
                    {
                        "label": cleaned_label,
                        "type": btn_type or "button",
                        "disabled": disabled,
                        "requires_approval_to_click": requires_app,
                    }
                )
            except Exception as exc:  # noqa: BLE001 - skip stale/inaccessible DOM element
                logger.debug("Skipping inaccessible inspected element: %s", type(exc).__name__)
                continue
            if len(buttons) >= cap:
                break
        session.touch()
        return buttons

    async def get_forms(
        self,
        session: BrowserSession,
        *,
        page_id: str | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Return structural form fields ONLY; strictly omits password, hidden, and payment values."""
        managed = session.get_page(page_id)
        cap = max(1, min(int(limit), 15))
        forms_loc = managed.page.locator("form")
        form_count = min(await forms_loc.count(), cap)
        forms: list[dict[str, Any]] = []

        for f_idx in range(form_count):
            form_el = forms_loc.nth(f_idx)
            try:
                action = str(await form_el.get_attribute("action") or "").strip()
                method = str(await form_el.get_attribute("method") or "get").strip().lower()
                form_id = _clean_text(await form_el.get_attribute("id") or f"form_{f_idx + 1}", max_chars=80)
                fields_loc = form_el.locator("input, select, textarea")
                f_count = min(await fields_loc.count(), 25)
                fields: list[dict[str, Any]] = []
                for idx in range(f_count):
                    inp = fields_loc.nth(idx)
                    inp_type = str(await inp.get_attribute("type") or "text").strip().lower()
                    # Never inspect or expose hidden tokens or password values
                    if inp_type == "hidden":
                        continue
                    name = _clean_text(await inp.get_attribute("name") or "", max_chars=80)
                    placeholder = _clean_text(await inp.get_attribute("placeholder") or "", max_chars=100)
                    aria_label = _clean_text(await inp.get_attribute("aria-label") or "", max_chars=100)
                    autocomplete = str(await inp.get_attribute("autocomplete") or "").strip().lower()
                    sensitive = (
                        inp_type == "password"
                        or is_sensitive_form_field(name, placeholder, aria_label, autocomplete)
                    )
                    fields.append(
                        {
                            "name": name or None,
                            "type": inp_type,
                            "placeholder": placeholder or None,
                            "label": aria_label or None,
                            "sensitive_blocked": sensitive,
                        }
                    )
                forms.append(
                    {
                        "form_id": form_id,
                        "method": method,
                        "action": sanitize_url_for_display(action)
                        if action.startswith(("http://", "https://"))
                        else neutralize_untrusted_text(action, max_chars=200),
                        "requires_approval_to_submit": True,
                        "fields": fields,
                    }
                )
            except Exception as exc:  # noqa: BLE001 - skip stale/inaccessible DOM element
                logger.debug("Skipping inaccessible inspected element: %s", type(exc).__name__)
                continue

        session.touch()
        return forms

    async def get_full_safe_snapshot(
        self,
        session: BrowserSession,
        *,
        page_id: str | None = None,
    ) -> BrowserPageContentResponse:
        info = await self.get_page_info(session, page_id=page_id)
        text_data = await self.get_visible_text(session, page_id=info["page_id"], max_chars=2000)
        headings = await self.get_headings(session, page_id=info["page_id"], limit=20)
        links = await self.get_links(session, page_id=info["page_id"], limit=20)
        buttons = await self.get_buttons(session, page_id=info["page_id"], limit=20)
        forms = await self.get_forms(session, page_id=info["page_id"], limit=5)

        return BrowserPageContentResponse(
            session_id=session.session_id,
            page_id=str(info["page_id"]),
            url=str(info["url"]),
            title=str(info["title"]),
            is_loading=bool(info["is_loading"]),
            visible_text=str(text_data["visible_text"]),
            headings=headings,
            links=links,
            buttons=buttons,
            forms=forms,
            truncated=bool(text_data["truncated"]),
        )
