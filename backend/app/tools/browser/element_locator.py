"""Controlled Playwright element locator resolving accessible/validated selectors safely."""

import re
from typing import Any

from app.core.constants import BrowserErrorCode
from app.tools.browser.exceptions import BrowserAutomationError
from app.tools.browser.schemas import BrowserLocatorSpec

_UNSAFE_SELECTOR_RE = re.compile(r"(javascript:|<\s*script|expression\()", re.IGNORECASE)


class BrowserElementLocatorService:
    """Resolve strict visible (and optionally enabled) elements without arbitrary JS eval."""

    def __init__(self, *, timeout_ms: float = 10000.0) -> None:
        self._timeout_ms = timeout_ms

    def validate_locator(self, spec: BrowserLocatorSpec) -> BrowserLocatorSpec:
        val = spec.value.strip()
        if not val or len(val) > 256:
            raise BrowserAutomationError(
                BrowserErrorCode.INTERACTION_FAILED,
                "Selector value must be between 1 and 256 characters.",
            )
        if _UNSAFE_SELECTOR_RE.search(val):
            raise BrowserAutomationError(
                BrowserErrorCode.INTERACTION_FAILED,
                "Potentially unsafe script content in selector is forbidden.",
            )
        return spec

    def build_playwright_locator(self, page: Any, spec: BrowserLocatorSpec) -> Any:
        validated = self.validate_locator(spec)
        if validated.strategy == "role":
            kwargs: dict[str, Any] = {"exact": validated.exact}
            if validated.name:
                kwargs["name"] = validated.name
            return page.get_by_role(validated.value, **kwargs)
        if validated.strategy == "label":
            return page.get_by_label(validated.value, exact=validated.exact)
        if validated.strategy == "placeholder":
            return page.get_by_placeholder(validated.value, exact=validated.exact)
        if validated.strategy == "text":
            return page.get_by_text(validated.value, exact=validated.exact)
        if validated.strategy == "testid":
            return page.get_by_test_id(validated.value)
        return page.locator(validated.value)

    async def resolve_single_element(
        self,
        page: Any,
        spec: BrowserLocatorSpec,
        *,
        require_visible: bool = True,
        require_enabled: bool = False,
    ) -> Any:
        locator = self.build_playwright_locator(page, spec)
        try:
            count = await locator.count()
        except Exception as exc:
            raise BrowserAutomationError(
                BrowserErrorCode.ELEMENT_NOT_FOUND,
                f"Failed to query locator ({spec.strategy}={spec.value}): {exc}",
            ) from exc

        if count == 0:
            raise BrowserAutomationError(
                BrowserErrorCode.ELEMENT_NOT_FOUND,
                f"No page element matched ({spec.strategy}='{spec.value}').",
                details={"strategy": spec.strategy, "value": spec.value},
            )
        if count > 1:
            raise BrowserAutomationError(
                BrowserErrorCode.ELEMENT_AMBIGUOUS,
                f"Locator ({spec.strategy}='{spec.value}') matched {count} elements; refine selector.",
                details={"strategy": spec.strategy, "value": spec.value, "match_count": count},
            )

        target = locator.first
        if require_visible:
            visible = await target.is_visible()
            if not visible:
                raise BrowserAutomationError(
                    BrowserErrorCode.ELEMENT_NOT_VISIBLE,
                    f"Matched element ({spec.strategy}='{spec.value}') is hidden.",
                )
        if require_enabled:
            enabled = await target.is_enabled()
            if not enabled:
                raise BrowserAutomationError(
                    BrowserErrorCode.ELEMENT_DISABLED,
                    f"Matched element ({spec.strategy}='{spec.value}') is disabled.",
                )
        return target
